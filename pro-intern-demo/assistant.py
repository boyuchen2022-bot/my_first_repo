"""自然语言待办助手。

处理流程：
1. 解析一句话的意图；
2. 查询类（推荐、统计、搜索）直接回答；
3. 修改类（新增、删除、切换完成）先生成「待确认动作」返回给前端弹窗，
   用户勾选并确认后才真正写库；
4. 每个任务的解析、SQL、执行方式都会写入执行记录，前端可展开查看。
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

import crud
import llm
from models import ExecutionLog
from schemas import TodoCreate, TodoUpdate
from sql_trace import sql_trace, steps_to_log

PRIORITY_TEXT = {"high": "高", "normal": "普通", "low": "低"}
VAGUE_TITLES = {
    "开会", "会议", "会", "开个会", "碰个头", "讨论", "聊聊",
    "处理事情", "干活", "搞点事情",
}
CONFIRM_WORDS = ("确认", "确定", "好的", "可以", "是的", "执行", "插入")
CANCEL_WORDS = ("取消", "算了", "不要", "不用", "先不", "别删", "不删")
INTENTS = {
    "recommend", "stats", "search", "create_todo", "update_todo",
    "delete_old_completed", "clear_completed", "delete_todo", "toggle_todo",
    "answer", "irrelevant", "unknown",
}
# 待确认 / 待补充的状态超过 15 分钟自动作废
STATE_TTL_SECONDS = 15 * 60

# 待确认动作只保存在内存里：单进程 Demo 足够，重启后失效即可
_sessions: dict[str, dict] = {}
_sessions_lock = threading.Lock()


# ---------- 对外入口 ----------


def handle_message(db: Session, session_id: str, message: str) -> dict:
    text = (message or "").strip()
    if not text:
        return {"type": "answer", "reply": "说点什么吧，例如「现在应该做什么？」"}

    state = _state(session_id)
    mode = state.get("mode", "idle")

    # 状态超时：避免用户刷新页面后，下一次任务被误当成上一轮的补充信息
    if mode in {"clarify", "confirm"} and (
        time.time() - state.get("created_at", 0) > STATE_TTL_SECONDS
    ):
        if mode == "confirm":
            _close_pending_log(db, state, "cancelled", "确认超时，操作已自动作废")
        _reset(state)
        mode = "idle"

    if mode == "clarify":
        if _is_cancel(text):
            _reset(state)
            return {"type": "answer", "reply": "好的，已取消，没有做任何修改。"}
        return _resume_clarify(db, session_id, state, text)

    if mode == "confirm":
        if _is_cancel(text):
            return cancel_action(db, session_id, state["action"]["action_id"])
        if _is_confirm(text):
            return _execute(db, session_id, state, None)
        # 用户没确认，直接发了新指令：旧的待确认记录作废
        _close_pending_log(db, state, "cancelled", "用户未确认，直接发起了新的请求")
        _reset(state)

    return _dispatch(db, session_id, text)


def confirm_action(
    db: Session, session_id: str, action_id: str, selected_ids: list[int] | None
) -> dict:
    state = _state(session_id)
    if state.get("mode") != "confirm":
        return {"type": "answer", "reply": "当前没有待确认的操作，可能已经处理过了。"}
    if state["action"]["action_id"] != action_id:
        return {"type": "answer", "reply": "这个确认框已经失效，请重新发起一次请求。"}
    return _execute(db, session_id, state, selected_ids)


def cancel_action(db: Session, session_id: str, action_id: str | None = None) -> dict:
    state = _state(session_id)
    mode = state.get("mode")
    if mode == "clarify":
        _reset(state)
        return {"type": "answer", "reply": "已取消，没有修改任何数据。"}
    if mode != "confirm":
        return {"type": "answer", "reply": "当前没有待确认的操作。"}
    if action_id and state["action"]["action_id"] != action_id:
        return {"type": "answer", "reply": "这个确认框已经失效。"}
    log = _close_pending_log(
        db, state, "cancelled", "用户在确认框里点了取消，没有修改任何数据"
    )
    _reset(state)
    return {
        "type": "answer",
        "reply": "已取消，没有修改任何数据。",
        "log_id": log.id if log else None,
    }


def list_logs(
    db: Session, *, session_id: str | None = None, limit: int = 30
) -> tuple[int, list[ExecutionLog]]:
    stmt = select(ExecutionLog)
    if session_id:
        stmt = stmt.where(ExecutionLog.session_id == session_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = list(db.scalars(stmt.order_by(ExecutionLog.id.desc()).limit(limit)))
    return total, items


# ---------- 意图分发 ----------


def _dispatch(db: Session, session_id: str, text: str) -> dict:
    plan, steps = _build_plan(db, text)
    return _dispatch_plan(db, session_id, text, plan, steps)


def _dispatch_plan(
    db: Session, session_id: str, text: str, plan: dict, steps: list[dict]
) -> dict:
    intent = plan["intent"]

    if intent == "recommend":
        return _recommend(db, session_id, text, plan, steps)
    if intent == "stats":
        return _stats(db, session_id, text, plan, steps)
    if intent == "search":
        return _search(db, session_id, text, plan, steps)
    if intent == "create_todo":
        return _create_todo(db, session_id, text, plan, steps)
    if intent == "update_todo":
        return _update_todo(db, session_id, text, plan, steps)
    if intent == "delete_old_completed":
        return _delete_old_completed(db, session_id, text, plan, steps)
    if intent == "clear_completed":
        return _clear_completed(db, session_id, text, plan, steps)
    if intent == "delete_todo":
        return _delete_todo(db, session_id, text, plan, steps)
    if intent == "toggle_todo":
        return _toggle_todo(db, session_id, text, plan, steps)
    if intent == "answer":
        return _answer(db, session_id, text, plan, steps)
    if intent == "irrelevant":
        return _irrelevant(db, session_id, text, plan, steps)

    return {
        "type": "answer",
        "reply": (
            "这个我暂时处理不了。我主要负责待办：\n"
            "· 查看建议、统计、按关键字查询待办\n"
            "· 新增、修改、删除待办，标记完成\n"
            "· 清理已完成或很久以前完成的待办\n"
            "涉及修改的操作都会先弹窗让你确认。"
        ),
    }


# ---------- 意图解析：优先大模型，失败回退本地规则 ----------


def _api_step() -> dict:
    return {
        "kind": "api",
        "title": "触发方式",
        "detail": "POST /api/chat（页面 fetch 调用，交给助手解析）",
    }


def _build_plan(
    db: Session, text: str, *, context: str | None = None
) -> tuple[dict, list[dict]]:
    if llm.configured():
        error = ""
        with sql_trace() as sql:
            snapshot = _todo_snapshot(db)
        snapshot_steps = steps_to_log(sql, title="读取待办快照（供模型理解）")
        try:
            data = llm.interpret(text, context=context, snapshot=snapshot)
        except Exception as exc:  # 网络、额度、返回格式异常都回退规则
            data = None
            error = f"{type(exc).__name__}: {exc}"
        if data:
            plan = _normalize_llm_plan(data, text)
            detail = f"模型 {data.get('_model')}\n" + json.dumps(
                {
                    key: value
                    for key, value in data.items()
                    if not key.startswith("_")
                },
                ensure_ascii=False,
            )
            return plan, [
                _api_step(),
                *snapshot_steps,
                {"kind": "llm", "title": "大模型解析", "detail": detail[:900]},
            ]
        note = (
            f"大模型调用失败，回退本地规则：{error}"
            if error
            else "大模型未返回结果，回退本地规则"
        )
    else:
        note = "未配置 ARK_API_KEY，使用本地规则解析"

    return _rule_plan(text), [
        _api_step(),
        {
            "kind": "parse",
            "title": "本地规则解析",
            "detail": f"{note}\n识别意图：{_detect_intent(text)}",
        },
    ]


def _todo_snapshot(db: Session, limit: int = 60) -> str:
    """给大模型看的待办快照，用于匹配目标与基于数据回答"""
    stats = crud.get_stats(db)
    _, items = crud.list_todos(db, page=1, size=limit)
    lines = [
        f"共 {stats['total']} 条：未完成 {stats['pending']}，已完成 {stats['completed']}；"
        f"高优先级 {stats['by_priority'].get('high', 0)}，"
        f"普通 {stats['by_priority'].get('normal', 0)}，"
        f"低优先级 {stats['by_priority'].get('low', 0)}。",
        "待办列表：",
    ]
    for todo in items:
        status = "已完成" if todo.completed else "未完成"
        line = (
            f"#{todo.id} [{status} / "
            f"{PRIORITY_TEXT.get(todo.priority, todo.priority)}优先级] {todo.title}"
        )
        if todo.description:
            line += f"（描述：{todo.description[:60]}）"
        line += f" 创建于 {todo.created_at:%Y-%m-%d} 更新于 {todo.updated_at:%Y-%m-%d}"
        lines.append(line)
    if not items:
        lines.append("（暂无待办）")
    elif stats["total"] > len(items):
        lines.append(f"……其余 {stats['total'] - len(items)} 条省略")
    return "\n".join(lines)


def _normalize_llm_plan(data: dict, text: str) -> dict:
    intent = str(data.get("intent") or "unknown").strip()
    if intent not in INTENTS:
        intent = "unknown"

    priority = str(data.get("priority") or "normal").strip()
    if priority not in PRIORITY_TEXT:
        priority = "normal"

    titles = [
        str(item).strip()[:100]
        for item in (data.get("titles") if isinstance(data.get("titles"), list) else [])
        if str(item).strip()
    ]
    title = str(data.get("title") or "").strip()[:100]
    if intent == "create_todo" and not titles:
        fallback = title or _parse_create(text)["title"]
        if fallback:
            titles = [fallback]

    updates: dict = {}
    raw_updates = data.get("updates")
    if isinstance(raw_updates, dict):
        if str(raw_updates.get("title") or "").strip():
            updates["title"] = str(raw_updates["title"]).strip()[:100]
        if str(raw_updates.get("description") or "").strip():
            updates["description"] = str(raw_updates["description"]).strip()[:2000]
        if raw_updates.get("priority") in PRIORITY_TEXT:
            updates["priority"] = raw_updates["priority"]

    filters: dict = {}
    raw_filters = data.get("filters")
    if isinstance(raw_filters, dict):
        completed = raw_filters.get("completed")
        if isinstance(completed, bool):
            filters["completed"] = completed
        elif completed in {"true", "false"}:
            filters["completed"] = completed == "true"
        if raw_filters.get("priority") in PRIORITY_TEXT:
            filters["priority"] = raw_filters["priority"]

    target_ids = []
    if isinstance(data.get("target_ids"), list):
        for value in data["target_ids"]:
            try:
                target_ids.append(int(value))
            except (TypeError, ValueError):
                continue

    try:
        days = max(1, min(3650, int(data.get("days") or 30)))
    except (TypeError, ValueError):
        days = 30

    return {
        "intent": intent,
        "keyword": str(data.get("keyword") or "").strip()[:50],
        "titles": titles,
        "title": titles[0] if titles else "",
        "target_ids": target_ids,
        "updates": updates,
        "filters": filters,
        "days": days,
        "priority": priority,
        "completed": bool(data.get("completed", True)),
        "reply": str(data.get("reply") or "").strip()[:2000],
        "needs_clarification": bool(data.get("needs_clarification", False)),
        "question": str(data.get("question") or "").strip()[:200],
        "base": "",
        "time": "",
        "origin": text,
    }


def _rule_plan(text: str) -> dict:
    intent = _detect_intent(text)
    slots = _parse_create(text) if intent == "create_todo" else {}
    updates = _parse_update(text) if intent == "update_todo" else {}
    return {
        "intent": intent,
        "keyword": (
            updates.get("keyword") or _extract_keyword(text)
            if intent in {"search", "delete_todo", "toggle_todo", "update_todo"}
            else ""
        ),
        "titles": [slots["title"]] if slots.get("title") else [],
        "title": slots.get("title", ""),
        "target_ids": [],
        "updates": updates.get("updates") or {},
        "filters": (
            _parse_filters(text)
            if intent in {"search", "delete_todo", "toggle_todo"}
            else {}
        ),
        "days": _parse_days(text),
        "priority": slots.get("priority", "normal"),
        "completed": not bool(re.search(r"(未完成|没完成|取消完成|恢复)", text)),
        "reply": "",
        "needs_clarification": bool(slots) and _is_vague(slots.get("base", "")),
        "question": "",
        "base": slots.get("base", ""),
        "time": slots.get("time", ""),
        "origin": text,
    }


def _clarify_question(plan: dict) -> str:
    if plan.get("question"):
        return plan["question"]
    base = plan.get("base") or ""
    if base in {"开会", "会议", "会", "开个会"}:
        return "好的，开什么会？告诉我会议主题就行，比如「产品评审会」「周会」「客户沟通」。"
    return f"好的，「{base or plan.get('title') or '这件事'}」具体要做什么？补充一下内容，我来帮你建这条待办。"


def _detect_intent(text: str) -> str:
    if re.search(
        r"(应该|接下来|现在|先).{0,6}(做什么|干什么)|做什么好|推荐|建议|先做哪"
        r"|接下来做|优先级排序|按优先级",
        text,
    ):
        return "recommend"
    if (
        re.search(r"(删除|删掉|清理|清除)", text)
        and re.search(r"(完成|做完|已办)", text)
        and re.search(
            r"(一个月|1个月|30天|30 天|之前|以前|旧|\d+\s*天前|\d+\s*天)", text
        )
    ):
        return "delete_old_completed"
    if (
        re.search(r"(清除|删除|清理)", text)
        and re.search(r"(所有|全部)", text)
        and re.search(r"完成", text)
        and not re.search(r"(高优先级|低优先级|普通优先级|高优|低优)", text)
    ):
        return "clear_completed"
    if re.search(r"(添加|新增|创建|加一个|加条|加一条|记一个|记一条|记一下)", text):
        return "create_todo"
    if re.search(r"(标记|勾选|设为|设置|改为|改成)", text) and re.search(
        r"(完成|未完成|没完成)", text
    ):
        return "toggle_todo"
    if re.search(r"(修改|更新|改成|改为|改一下|重命名|调整)", text) and not re.search(
        r"(添加|新增|创建)", text
    ):
        return "update_todo"
    if re.search(r"(删除|删掉|移除)", text):
        return "delete_todo"
    if re.search(r"(统计|多少条|几条|数量|概览|汇总)", text):
        return "stats"
    if re.search(r"(有哪些|列出|查询|搜索|查找|找一下|看看|看一下)", text):
        return "search"
    return "unknown"


# ---------- 只读：推荐 / 统计 / 搜索 ----------


def _recommend(
    db: Session, session_id: str, text: str, plan: dict, steps: list[dict]
) -> dict:
    steps = list(steps)
    with sql_trace() as sql:
        todos = crud.list_pending(db, limit=50)
    steps += steps_to_log(sql, title="查询未完成待办")
    steps.append(
        {
            "kind": "logic",
            "title": "推荐规则",
            "detail": "按优先级 高 → 普通 → 低 排序（同优先级按新建时间倒序），取前 3 条作为建议",
        }
    )

    if todos:
        lines = [
            f"{index}. {todo.title}（{PRIORITY_TEXT.get(todo.priority, todo.priority)}优先级）"
            for index, todo in enumerate(todos[:3], 1)
        ]
        reply = f"你现在有 {len(todos)} 条未完成待办，建议先处理：\n" + "\n".join(lines)
        if len(todos) > 3:
            reply += f"\n其余 {len(todos) - 3} 条可以稍后再安排。"
    else:
        reply = "现在没有未完成的待办，都处理完了。可以休息一下，或者告诉我要新增什么。"

    log = _start_log(
        db,
        session_id,
        text,
        "recommend",
        f"查看建议（{len(todos)} 条未完成）",
        "success",
        steps,
    )
    return {"type": "answer", "reply": reply, "log_id": log.id}


def _stats(
    db: Session, session_id: str, text: str, plan: dict, steps: list[dict]
) -> dict:
    steps = list(steps)
    with sql_trace() as sql:
        stats = crud.get_stats(db)
    steps += steps_to_log(sql, title="统计 SQL")
    steps.append(
        {
            "kind": "logic",
            "title": "汇总方式",
            "detail": "总数、已完成数、未完成数，以及按 priority 分组的数量",
        }
    )

    by_priority = stats["by_priority"]
    reply = (
        f"共 {stats['total']} 条待办：未完成 {stats['pending']} 条，"
        f"已完成 {stats['completed']} 条；高优先级 {by_priority.get('high', 0)} 条，"
        f"普通 {by_priority.get('normal', 0)} 条，低优先级 {by_priority.get('low', 0)} 条。"
    )
    log = _start_log(
        db, session_id, text, "stats", f"查看统计（共 {stats['total']} 条）", "success", steps
    )
    return {"type": "answer", "reply": reply, "log_id": log.id}


def _search(
    db: Session, session_id: str, text: str, plan: dict, steps: list[dict]
) -> dict:
    keyword = plan.get("keyword") or _extract_keyword(text)
    filters = plan.get("filters") or {}
    completed = filters.get("completed")
    priority = filters.get("priority")
    steps = list(steps)
    steps.append(
        {
            "kind": "logic",
            "title": "查询条件",
            "detail": (
                f"关键字：{keyword or '（空）'}；"
                f"完成状态：{_completed_text(completed)}；"
                f"优先级：{PRIORITY_TEXT.get(priority, '不限')}"
            ),
        }
    )
    with sql_trace() as sql:
        if keyword or completed is not None or priority:
            items = crud.find_todos_filtered(
                db,
                keyword=keyword or None,
                completed=completed,
                priority=priority,
                limit=20,
            )
            total = len(items)
        else:
            total, items = crud.list_todos(db, page=1, size=20)
    steps += steps_to_log(sql, title="查询 SQL")
    steps.append(
        {
            "kind": "logic",
            "title": "展示规则",
            "detail": "标题或描述模糊匹配关键字，可叠加完成状态 / 优先级筛选，最多展示 8 条",
        }
    )

    if not items:
        reply = (
            f"没有找到包含「{keyword}」的待办。"
            if keyword
            else "没有找到符合条件的待办。"
        )
    else:
        lines = [
            f"· #{todo.id} {todo.title}（{'已完成' if todo.completed else '未完成'} / "
            f"{PRIORITY_TEXT.get(todo.priority, todo.priority)}优先级）"
            for todo in items[:8]
        ]
        reply = f"找到 {total} 条：\n" + "\n".join(lines)
        if total > 8:
            reply += "\n（只展示了前 8 条）"

    log = _start_log(
        db, session_id, text, "search", f"查询待办（{total} 条结果）", "success", steps
    )
    return {"type": "answer", "reply": reply, "log_id": log.id}


# ---------- 修改：新增待办（含追问） ----------


def _create_todo(
    db: Session, session_id: str, text: str, plan: dict, steps: list[dict]
) -> dict:
    titles = plan.get("titles") or ([plan["title"]] if plan.get("title") else [])
    if plan.get("needs_clarification") or not titles:
        question = _clarify_question(plan)
        return _ask_clarify(
            session_id,
            "create_todo",
            question,
            origin=text,
            slots={
                "base": plan.get("base") or "",
                "time": plan.get("time") or "",
                "title": titles[0] if titles else "",
                "priority": plan.get("priority", "normal"),
            },
        )

    return _propose_create(
        db, session_id, text, titles, plan.get("priority", "normal"), steps
    )


def _merge_title(slots: dict, answer: str) -> str:
    base = slots.get("base") or ""
    time_word = slots.get("time") or ""
    name = _strip_particles(re.sub(r"[，,。.!！?？]+$", "", answer.strip()))

    if base in {"开会", "会议", "会", "开个会"}:
        if name.startswith("开"):
            title = f"{time_word}{name}"
        else:
            if not (name.endswith("会") or name.endswith("议")):
                name += "会"
            title = f"{time_word}开{name}"
    elif base:
        title = f"{time_word}{base}{name}"
    else:
        title = f"{time_word}{name}"
    return title.strip()[:100]


def _mark_resume_steps(steps: list[dict], note: str) -> list[dict]:
    return [
        {**step, "detail": step["detail"].replace("识别意图：unknown", note)}
        if step.get("kind") == "parse"
        else step
        for step in steps
    ]


def _plan_has_target(plan: dict) -> bool:
    if plan.get("target_ids") or plan.get("keyword") or plan.get("filters"):
        return True
    return plan.get("intent") in {
        "recommend", "stats", "delete_old_completed", "clear_completed",
        "answer", "irrelevant",
    }


def _resume_clarify(
    db: Session, session_id: str, state: dict, text: str
) -> dict:
    slots = state.get("slots") or {}
    intent = state.get("intent") or "create_todo"
    origin = slots.get("origin") or ""

    # 结合原始任务 + 用户补充，再次交给大模型解析（无 Key 时自动走规则）
    plan, steps = _build_plan(db, text, context=origin or None)

    if intent == "create_todo":
        if plan["intent"] != "create_todo" or not plan.get("titles"):
            plan["intent"] = "create_todo"
            plan["titles"] = [_merge_title(slots, text)]
            plan["needs_clarification"] = False
            plan["question"] = ""
            steps = _mark_resume_steps(steps, "追问补充后按 create_todo 处理")

        if plan.get("needs_clarification"):
            question = _clarify_question(plan)
            with _sessions_lock:
                state["slots"] = {
                    "origin": origin,
                    "base": plan.get("base") or slots.get("base", ""),
                    "time": plan.get("time") or slots.get("time", ""),
                    "title": (plan.get("titles") or [""])[0],
                    "priority": plan.get("priority", slots.get("priority", "normal")),
                }
                state["created_at"] = time.time()
            return {"type": "clarify", "reply": question}

        merged_text = f"{origin} → {text}" if origin else text
        priority = plan.get("priority") or slots.get("priority") or "normal"
        _reset(state)
        return _propose_create(
            db, session_id, merged_text, plan["titles"], priority, steps
        )

    # 其他意图的追问：优先用模型重新解析，失败时沿用原意图 + 本次补充
    if plan["intent"] in {"unknown", "irrelevant", "answer"} or not _plan_has_target(plan):
        keyword = _extract_keyword(text)
        plan["intent"] = intent
        if keyword:
            plan["keyword"] = keyword
        if intent == "update_todo" and not plan.get("updates"):
            tail = re.split(r"(改成|改为|设为|设置为|调整为|调成)", text, maxsplit=1)
            if len(tail) == 2 and tail[1].strip():
                plan["updates"] = {"title": _clean_name(tail[1])}
        if intent == "toggle_todo":
            plan["completed"] = not bool(
                re.search(r"(未完成|没完成|恢复|取消完成)", text)
            )
        if intent == "delete_old_completed":
            plan["days"] = _parse_days(text)
        if intent == "search" and not keyword:
            plan["keyword"] = _clean_name(text)
        steps = _mark_resume_steps(steps, f"追问补充后按 {intent} 处理")

    if plan.get("needs_clarification") and plan.get("question"):
        return _ask_clarify(session_id, intent, plan["question"], origin=origin, slots=slots)

    merged_text = f"{origin} → {text}" if origin else text
    _reset(state)
    return _dispatch_plan(db, session_id, merged_text, plan, steps)


def _propose_create(
    db: Session,
    session_id: str,
    text: str,
    titles: list[str],
    priority: str,
    steps: list[dict],
) -> dict:
    clean_titles: list[str] = []
    for item in titles:
        title = (item or "").strip()[:100]
        if title and title not in clean_titles:
            clean_titles.append(title)
    if not clean_titles:
        return {"type": "answer", "reply": "没听出要新增什么，可以说「添加一条 todo：写周报」。"}

    priority_text = PRIORITY_TEXT.get(priority, priority)
    multiple = len(clean_titles) > 1
    if multiple:
        title = f"新增 {len(clean_titles)} 条待办"
        hint = f"确认后会插入 {len(clean_titles)} 条待办，优先级：{priority_text}。"
        preview = "".join(f"\n· 「{item}」" for item in clean_titles)
        reply = f"我理解是要新增 {len(clean_titles)} 条待办：{preview}\n请确认是否插入。"
        summary = f"待确认：新增 {len(clean_titles)} 条待办"
    else:
        title = "新增待办"
        hint = f"确认后会插入「{clean_titles[0]}」，优先级：{priority_text}。"
        reply = f"我理解是要新增一条待办：「{clean_titles[0]}」（优先级：{priority_text}）。请确认是否插入。"
        summary = f"待确认：新增待办「{clean_titles[0]}」"

    action = {
        "action_id": uuid.uuid4().hex,
        "kind": "create_todo",
        "title": title,
        "hint": hint,
        "confirm_text": "确认插入",
        "items": [
            {"id": 0, "title": item, "meta": f"优先级：{priority_text}", "checked": True}
            for item in clean_titles
        ],
        "payload": {
            "items": [
                {"title": item, "priority": priority, "description": None}
                for item in clean_titles
            ]
        },
    }
    steps = list(steps)
    steps.append(
        {
            "kind": "logic",
            "title": "执行方式",
            "detail": "等待用户确认；确认后由助手直接调用 crud.create_todo 写入 SQLite（进程内写入，不经过 REST 接口）",
        }
    )
    log = _start_log(db, session_id, text, "create_todo", summary, "pending", steps)
    _hold_action(session_id, action, log.id)
    return {
        "type": "confirm",
        "reply": reply,
        "action": _public_action(action),
        "log_id": log.id,
    }


# ---------- 修改：删除旧完成 / 清除完成 / 删除 / 切换完成 ----------


def _delete_old_completed(
    db: Session, session_id: str, text: str, plan: dict, steps: list[dict]
) -> dict:
    days = int(plan.get("days") or 30)
    period = _period_text(days)
    cutoff = _utc_now() - timedelta(days=days)
    steps = list(steps)
    with sql_trace() as sql:
        todos = crud.list_old_completed(db, cutoff)
    steps += steps_to_log(sql, title="查询旧完成待办")
    steps.append(
        {
            "kind": "logic",
            "title": "筛选条件",
            "detail": f"completed = 1 且 updated_at < {cutoff:%Y-%m-%d %H:%M}（{period}前，UTC）",
        }
    )

    if not todos:
        log = _start_log(
            db, session_id, text, "delete_old_completed", f"没有{period}完成的待办", "success", steps
        )
        return {
            "type": "answer",
            "reply": f"没有找到{period}完成、且此后没有再改动的待办。",
            "log_id": log.id,
        }

    action = {
        "action_id": uuid.uuid4().hex,
        "kind": "delete_old_completed",
        "title": f"删除 {len(todos)} 条{period}完成的待办",
        "hint": "默认全选，取消勾选可以保留其中某条；点「取消」不会删除任何数据。",
        "confirm_text": "确认删除",
        "items": [
            {
                "id": todo.id,
                "title": todo.title,
                "meta": f"完成于 {todo.updated_at:%Y-%m-%d}",
                "checked": True,
            }
            for todo in todos
        ],
        "payload": {"ids": [todo.id for todo in todos]},
    }
    steps.append(
        {
            "kind": "logic",
            "title": "执行方式",
            "detail": "等待用户在弹窗中勾选并确认；确认后按选中的 id 逐条删除（SQLAlchemy DELETE）",
        }
    )
    log = _start_log(
        db,
        session_id,
        text,
        "delete_old_completed",
        f"待确认：删除 {len(todos)} 条旧待办",
        "pending",
        steps,
    )
    _hold_action(session_id, action, log.id)
    return {
        "type": "confirm",
        "reply": f"找到 {len(todos)} 条{period}完成的待办，请勾选要删除的（已默认全选），确认后我会删除。",
        "action": _public_action(action),
        "log_id": log.id,
    }


def _clear_completed(
    db: Session, session_id: str, text: str, plan: dict, steps: list[dict]
) -> dict:
    steps = list(steps)
    with sql_trace() as sql:
        todos = crud.list_completed(db)
    steps += steps_to_log(sql, title="查询已完成待办")
    steps.append(
        {"kind": "logic", "title": "筛选条件", "detail": "completed = 1，按最后更新时间升序"}
    )

    if not todos:
        log = _start_log(
            db, session_id, text, "clear_completed", "没有已完成的待办", "success", steps
        )
        return {"type": "answer", "reply": "当前没有已完成的待办。", "log_id": log.id}

    action = {
        "action_id": uuid.uuid4().hex,
        "kind": "clear_completed",
        "title": f"清除 {len(todos)} 条已完成待办",
        "hint": "默认全选，取消勾选可以保留其中某条；点「取消」不会删除任何数据。",
        "confirm_text": "确认清除",
        "items": [
            {
                "id": todo.id,
                "title": todo.title,
                "meta": f"完成于 {todo.updated_at:%Y-%m-%d}",
                "checked": True,
            }
            for todo in todos
        ],
        "payload": {"ids": [todo.id for todo in todos]},
    }
    log = _start_log(
        db,
        session_id,
        text,
        "clear_completed",
        f"待确认：清除 {len(todos)} 条已完成待办",
        "pending",
        steps,
    )
    _hold_action(session_id, action, log.id)
    return {
        "type": "confirm",
        "reply": f"找到 {len(todos)} 条已完成的待办，请勾选要清除的（已默认全选）。",
        "action": _public_action(action),
        "log_id": log.id,
    }


def _match_todos(
    db: Session,
    plan: dict,
    text: str,
    *,
    limit: int = 20,
    completed_default: bool | None = None,
) -> tuple[list, str]:
    """按模型给出的 target_ids / keyword / filters 定位待办"""
    ids = [int(item) for item in plan.get("target_ids") or []]
    keyword = plan.get("keyword") or _extract_keyword(text)
    filters = plan.get("filters") or {}

    if ids:
        return crud.list_todos_by_ids(db, ids), keyword

    completed = filters.get("completed", completed_default)
    priority = filters.get("priority")
    if keyword or completed is not None or priority:
        return (
            crud.find_todos_filtered(
                db,
                keyword=keyword or None,
                completed=completed,
                priority=priority,
                limit=limit,
            ),
            keyword,
        )
    return [], keyword


def _delete_todo(
    db: Session, session_id: str, text: str, plan: dict, steps: list[dict]
) -> dict:
    steps = list(steps)
    has_condition = bool(
        plan.get("target_ids") or plan.get("keyword") or plan.get("filters")
    )
    if not has_condition:
        return _ask_clarify(
            session_id,
            "delete_todo",
            "要删除哪一条？可以说标题关键字，或描述条件，例如「删除所有已完成的高优先级待办」。",
            origin=text,
        )

    with sql_trace() as sql:
        matches, keyword = _match_todos(db, plan, text)
    steps += steps_to_log(sql, title="匹配待办")
    steps.append(
        {
            "kind": "logic",
            "title": "匹配条件",
            "detail": f"关键字：{keyword or '（空）'}；{_describe_filters(plan.get('filters'))}；最多 20 条",
        }
    )

    if not matches:
        log = _start_log(db, session_id, text, "delete_todo", "没有匹配的待办", "success", steps)
        return {
            "type": "answer",
            "reply": "没有找到符合条件的待办。",
            "log_id": log.id,
        }

    action = {
        "action_id": uuid.uuid4().hex,
        "kind": "delete_todo",
        "title": (
            f"删除待办「{matches[0].title}」"
            if len(matches) == 1
            else f"删除 {len(matches)} 条匹配的待办"
        ),
        "hint": "默认全选，取消勾选可以保留其中某条；点「取消」不会删除任何数据。",
        "confirm_text": "确认删除",
        "items": [
            {
                "id": todo.id,
                "title": todo.title,
                "meta": "已完成" if todo.completed else "未完成",
                "checked": True,
            }
            for todo in matches
        ],
        "payload": {"ids": [todo.id for todo in matches]},
    }
    log = _start_log(
        db, session_id, text, "delete_todo", f"待确认：删除 {len(matches)} 条待办", "pending", steps
    )
    _hold_action(session_id, action, log.id)
    return {
        "type": "confirm",
        "reply": f"找到 {len(matches)} 条匹配的待办，确认后删除选中的条目。",
        "action": _public_action(action),
        "log_id": log.id,
    }


def _toggle_todo(
    db: Session, session_id: str, text: str, plan: dict, steps: list[dict]
) -> dict:
    target = bool(plan.get("completed", True))
    state_text = "已完成" if target else "未完成"

    plan = dict(plan)
    filters = dict(plan.get("filters") or {})
    # 目标状态与筛选状态冲突时，以目标状态为准
    if filters.get("completed") not in (None, not target):
        filters.pop("completed")
    plan["filters"] = filters

    steps = list(steps)
    has_condition = bool(
        plan.get("target_ids") or plan.get("keyword") or filters
    )
    if not has_condition:
        return _ask_clarify(
            session_id,
            "toggle_todo",
            f"想把哪一条标记为{state_text}？可以说标题关键字，或描述条件。",
            origin=text,
        )

    with sql_trace() as sql:
        matches, keyword = _match_todos(
            db, plan, text, completed_default=not target
        )
    steps += steps_to_log(sql, title="匹配待办")
    steps.append(
        {
            "kind": "logic",
            "title": "匹配条件",
            "detail": (
                f"关键字：{keyword or '（空）'}；"
                f"只匹配当前状态为「{'未完成' if target else '已完成'}」的待办；"
                f"目标状态：{state_text}"
            ),
        }
    )

    if not matches:
        log = _start_log(
            db, session_id, text, "toggle_todo", "没有可标记的待办", "success", steps
        )
        return {
            "type": "answer",
            "reply": f"没有找到需要标记为{state_text}的待办。",
            "log_id": log.id,
        }

    action = {
        "action_id": uuid.uuid4().hex,
        "kind": "toggle_todo",
        "title": f"标记 {len(matches)} 条待办为{state_text}",
        "hint": "默认全选，取消勾选可以跳过其中某条；点「取消」不会修改任何数据。",
        "confirm_text": "确认修改",
        "items": [
            {
                "id": todo.id,
                "title": todo.title,
                "meta": "当前：未完成" if not todo.completed else "当前：已完成",
                "checked": True,
            }
            for todo in matches
        ],
        "payload": {"completed": target},
    }
    log = _start_log(
        db,
        session_id,
        text,
        "toggle_todo",
        f"待确认：标记 {len(matches)} 条待办为{state_text}",
        "pending",
        steps,
    )
    _hold_action(session_id, action, log.id)
    return {
        "type": "confirm",
        "reply": f"找到 {len(matches)} 条匹配的待办，确认后标记为{state_text}。",
        "action": _public_action(action),
        "log_id": log.id,
    }


def _update_todo(
    db: Session, session_id: str, text: str, plan: dict, steps: list[dict]
) -> dict:
    updates = plan.get("updates") or {}
    if not updates:
        return _ask_clarify(
            session_id,
            "update_todo",
            "想改成什么？可以告诉我新的标题、描述或优先级。",
            origin=text,
        )

    steps = list(steps)
    has_condition = bool(
        plan.get("target_ids") or plan.get("keyword") or plan.get("filters")
    )
    if not has_condition:
        return _ask_clarify(
            session_id,
            "update_todo",
            "要修改哪一条待办？可以说标题关键字，或描述筛选条件。",
            origin=text,
        )

    with sql_trace() as sql:
        matches, keyword = _match_todos(db, plan, text)
    steps += steps_to_log(sql, title="匹配待办")
    steps.append(
        {
            "kind": "logic",
            "title": "匹配条件",
            "detail": f"关键字：{keyword or '（空）'}；{_describe_filters(plan.get('filters'))}；最多 20 条",
        }
    )

    if not matches:
        log = _start_log(db, session_id, text, "update_todo", "没有匹配的待办", "success", steps)
        return {
            "type": "answer",
            "reply": "没有找到符合条件的待办。",
            "log_id": log.id,
        }

    if "title" in updates and len(matches) > 1:
        titles = "\n".join(f"· #{todo.id} {todo.title}" for todo in matches[:8])
        return _ask_clarify(
            session_id,
            "update_todo",
            f"匹配到多条待办，改标题前请先缩小范围（可以说编号或更精确的标题）：\n{titles}",
            origin=text,
        )

    change_text = _describe_updates(updates)
    action = {
        "action_id": uuid.uuid4().hex,
        "kind": "update_todo",
        "title": (
            f"修改待办「{matches[0].title}」"
            if len(matches) == 1
            else f"修改 {len(matches)} 条待办"
        ),
        "hint": f"确认后会把选中的待办改为：{change_text}。",
        "confirm_text": "确认修改",
        "items": [
            {
                "id": todo.id,
                "title": todo.title,
                "meta": f"当前：{PRIORITY_TEXT.get(todo.priority, todo.priority)}优先级",
                "checked": True,
            }
            for todo in matches
        ],
        "payload": {"ids": [todo.id for todo in matches], "updates": updates},
    }
    steps.append(
        {
            "kind": "logic",
            "title": "修改内容",
            "detail": change_text,
        }
    )
    log = _start_log(
        db,
        session_id,
        text,
        "update_todo",
        f"待确认：修改 {len(matches)} 条待办",
        "pending",
        steps,
    )
    _hold_action(session_id, action, log.id)
    return {
        "type": "confirm",
        "reply": f"我理解要把 {len(matches)} 条待办改为：{change_text}。请确认。",
        "action": _public_action(action),
        "log_id": log.id,
    }


def _answer(
    db: Session, session_id: str, text: str, plan: dict, steps: list[dict]
) -> dict:
    reply = plan.get("reply") or (
        "这个问题我暂时回答不了。可以问我待办数量、某条待办的状态，"
        "或者让我新增、修改、删除待办。"
    )
    log = _start_log(
        db, session_id, text, "answer", f"回答问题（{len(text)} 字）", "success", steps
    )
    return {"type": "answer", "reply": reply, "log_id": log.id}


def _irrelevant(
    db: Session, session_id: str, text: str, plan: dict, steps: list[dict]
) -> dict:
    reply = plan.get("reply") or (
        "这个和待办管理无关，我就不处理了。我只负责查询、新增、修改、删除待办，"
        "以及按优先级推荐你今天该做什么。"
    )
    log = _start_log(
        db, session_id, text, "irrelevant", "未处理（与待办无关的输入）", "success", steps
    )
    return {"type": "answer", "reply": reply, "log_id": log.id}


def _describe_filters(filters: dict | None) -> str:
    filters = filters or {}
    parts = []
    completed = filters.get("completed")
    if completed is True:
        parts.append("只看已完成")
    elif completed is False:
        parts.append("只看未完成")
    priority = filters.get("priority")
    if priority:
        parts.append(f"{PRIORITY_TEXT.get(priority, priority)}优先级")
    return "；".join(parts) if parts else "不限完成状态和优先级"


def _describe_updates(updates: dict) -> str:
    parts = []
    if updates.get("title"):
        parts.append(f"标题改为「{updates['title']}」")
    if updates.get("description"):
        parts.append(f"描述改为「{updates['description']}」")
    if updates.get("priority"):
        parts.append(f"优先级改为{PRIORITY_TEXT.get(updates['priority'], updates['priority'])}")
    return "，".join(parts)


def _period_text(days: int) -> str:
    return "一个月" if days == 30 else f"{days} 天"


def _completed_text(completed: bool | None) -> str:
    if completed is True:
        return "已完成"
    if completed is False:
        return "未完成"
    return "不限"


# ---------- 确认后真正执行 ----------


def _execute(
    db: Session, session_id: str, state: dict, selected_ids: list[int] | None
) -> dict:
    action = state["action"]
    kind = action["kind"]
    log = _get_log(db, state.get("log_id"))

    preview_ids = [int(item["id"]) for item in action["items"] if item.get("id")]
    if selected_ids is None:
        ids = [
            int(item["id"])
            for item in action["items"]
            if item.get("checked", True) and item.get("id")
        ]
    else:
        # 只允许操作确认框里出现过的 id，避免越权删除
        allowed = set(preview_ids)
        ids = [int(i) for i in selected_ids if int(i) in allowed]

    extra = [
        {
            "kind": "api",
            "title": "触发方式",
            "detail": "POST /api/chat/confirm（前端确认弹窗提交）",
        },
        {"kind": "confirm", "title": "用户确认", "detail": f"确认执行：{action['title']}"},
    ]

    if (
        kind in {
            "delete_old_completed", "clear_completed", "delete_todo",
            "toggle_todo", "update_todo",
        }
        and not ids
    ):
        _finish_log(
            db,
            log,
            "cancelled",
            f"{action['title']}（未勾选任何条目，已取消）",
            extra + [{"kind": "cancel", "title": "未执行", "detail": "用户没有勾选任何待办，没有修改数据"}],
        )
        _reset(state)
        return {
            "type": "answer",
            "reply": "你没有勾选任何待办，已取消，没有修改数据。",
            "log_id": log.id if log else None,
        }

    status = "success"
    with sql_trace() as sql:
        if kind == "create_todo":
            created = [
                crud.create_todo(db, TodoCreate(**item))
                for item in action["payload"].get("items", [])
            ]
            if len(created) == 1:
                reply = f"已新增待办 #{created[0].id}：{created[0].title}"
                summary = f"新增待办「{created[0].title}」"
            else:
                lines = "\n".join(f"· #{todo.id} {todo.title}" for todo in created)
                reply = f"已新增 {len(created)} 条待办：\n{lines}"
                summary = f"新增 {len(created)} 条待办"
        elif kind in {"delete_old_completed", "clear_completed", "delete_todo"}:
            removed = crud.delete_todos_by_ids(db, ids)
            reply = (
                f"已删除 {removed} 条待办。"
                if removed
                else "这些待办已经不在了，没有删除任何数据。"
            )
            summary = f"删除 {removed} 条待办"
        elif kind == "toggle_todo":
            target = bool(action["payload"].get("completed", True))
            updated = 0
            for todo in crud.list_todos_by_ids(db, ids):
                crud.update_todo(db, todo, TodoUpdate(completed=target))
                updated += 1
            reply = f"已把 {updated} 条待办标记为{'已完成' if target else '未完成'}。"
            summary = f"标记 {updated} 条待办为{'已完成' if target else '未完成'}"
        elif kind == "update_todo":
            updates = {
                key: value
                for key, value in (action["payload"].get("updates") or {}).items()
                if value is not None
            }
            updated = 0
            for todo in crud.list_todos_by_ids(db, ids):
                crud.update_todo(db, todo, TodoUpdate(**updates))
                updated += 1
            reply = f"已修改 {updated} 条待办：{_describe_updates(updates)}。"
            summary = f"修改 {updated} 条待办"
        else:
            reply = "这个操作暂时不支持。"
            summary = "不支持的操作"
            status = "failed"

    extra.append(
        {
            "kind": "logic",
            "title": "执行方式",
            "detail": "助手直接调用 crud + SQLAlchemy 在进程内写库（不是调用 REST 接口）",
        }
    )
    _finish_log(db, log, status, summary, extra + steps_to_log(sql, title="实际执行的 SQL"))
    _reset(state)
    return {"type": "answer", "reply": reply, "log_id": log.id if log else None}


# ---------- 状态 / 日志辅助 ----------


def _state(session_id: str) -> dict:
    with _sessions_lock:
        return _sessions.setdefault(session_id, {"mode": "idle"})


def _reset(state: dict) -> None:
    with _sessions_lock:
        state.clear()
        state.update({"mode": "idle"})


def _hold_action(session_id: str, action: dict, log_id: int | None) -> None:
    state = _state(session_id)
    with _sessions_lock:
        state["mode"] = "confirm"
        state["action"] = action
        state["log_id"] = log_id
        state["created_at"] = time.time()


def _ask_clarify(
    session_id: str,
    intent: str,
    question: str,
    *,
    origin: str,
    slots: dict | None = None,
) -> dict:
    """任意意图信息不足时都可以追问，用户补充后重新解析"""
    with _sessions_lock:
        state = _sessions.setdefault(session_id, {})
        state.clear()
        state.update(
            {
                "mode": "clarify",
                "intent": intent,
                "slots": {"origin": origin, **(slots or {})},
                "created_at": time.time(),
            }
        )
    return {"type": "clarify", "reply": question}


def _public_action(action: dict) -> dict:
    return {key: value for key, value in action.items() if key != "payload"}


def _start_log(
    db: Session,
    session_id: str,
    user_message: str,
    intent: str,
    summary: str,
    status: str,
    steps: list[dict],
) -> ExecutionLog:
    log = ExecutionLog(
        session_id=session_id,
        user_message=user_message,
        intent=intent,
        summary=summary,
        status=status,
        steps=list(steps),
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return log


def _get_log(db: Session, log_id: int | None) -> ExecutionLog | None:
    if not log_id:
        return None
    return db.get(ExecutionLog, int(log_id))


def _finish_log(
    db: Session,
    log: ExecutionLog | None,
    status: str,
    summary: str,
    steps: list[dict],
) -> ExecutionLog | None:
    if log is None:
        return None
    log.status = status
    log.summary = summary
    log.steps = list(log.steps or []) + list(steps)
    db.commit()
    db.refresh(log)
    return log


def _close_pending_log(
    db: Session, state: dict, status: str, note: str
) -> ExecutionLog | None:
    log = _get_log(db, state.get("log_id"))
    if log is None:
        return None
    summary = log.summary
    if status == "cancelled" and "已取消" not in summary:
        summary = f"{summary}（已取消）"
    return _finish_log(
        db, log, status, summary, [{"kind": "cancel", "title": "操作取消", "detail": note}]
    )


# ---------- 文本解析辅助 ----------


def _is_confirm(text: str) -> bool:
    return len(text) <= 12 and any(word in text for word in CONFIRM_WORDS)


def _is_cancel(text: str) -> bool:
    return len(text) <= 12 and any(word in text for word in CANCEL_WORDS)


def _utc_now() -> datetime:
    """Todo.updated_at 由 SQLite CURRENT_TIMESTAMP 写入（UTC），比较时也用 UTC"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _strip_particles(text: str) -> str:
    return re.sub(r"[的了吗呢吧啊呀哈~～\s]+$", "", text.strip())


def _is_vague(base: str) -> bool:
    return base in VAGUE_TITLES or len(base) <= 1


def _parse_create(text: str) -> dict:
    s = text.strip()
    s = re.sub(r"^(帮我|请|麻烦你?|我想|我要)", "", s)
    s = re.sub(r"(添加|新增|创建|加一个|加一条|加条|记一个|记一条|记一下|加|记)", "", s, count=1)
    s = re.sub(r"(一个|一条|个|条)", "", s, count=1)
    s = re.sub(r"(todo|to-do|待办事项|待办|任务|事项)", "", s, flags=re.I)
    s = _strip_particles(s)
    s = re.sub(r"[「」『』“”\"'《》]", "", s)
    s = re.sub(r"[，,。.!！?？：:]+", " ", s).strip()

    priority = "normal"
    if re.search(r"(高优先级|高优|重要|紧急)", s):
        priority = "high"
        s = re.sub(r"(高优先级|高优|重要|紧急)", "", s).strip()
    elif re.search(r"(低优先级|低优|不急)", s):
        priority = "low"
        s = re.sub(r"(低优先级|低优|不急)", "", s).strip()

    time_word = ""
    time_match = re.search(r"(今天|明天|后天|本周|这周|下周|今晚|上午|下午|晚上)", s)
    if time_match:
        time_word = time_match.group(1)
    base = _strip_particles(
        re.sub(r"(今天|明天|后天|本周|这周|下周|今晚|上午|下午|晚上)", "", s)
    )

    return {
        "title": s.strip(),
        "base": base,
        "time": time_word,
        "priority": priority,
        "description": None,
    }


def _clean_name(text: str) -> str:
    value = text.strip()
    value = re.sub(r"[「」『』“”\"'《》]", "", value)
    value = _strip_particles(value)
    return value.strip(" ，,。.!！?？：:、的")


def _parse_update(text: str) -> dict:
    """本地规则兜底：解析「把 X 改成 Y」「把 X 的优先级改成高」"""
    s = text.strip()
    updates: dict = {}
    keyword = ""

    priority_change = re.search(
        r"(?:把|将)?\s*[「“\"']?(.+?)[」”\"']?\s*的?\s*优先级\s*"
        r"(?:改成|改为|设为|设置为|调整为|调成)\s*(高|低|普通|正常)",
        s,
    )
    if priority_change:
        keyword = _clean_name(priority_change.group(1))
        level = priority_change.group(2)
        updates["priority"] = {"高": "high", "低": "low"}.get(level, "normal")

    rename = None
    if not priority_change:
        rename = re.search(
            r"(?:把|将)?\s*[「“\"']?(.+?)[」”\"']?\s*(?:的)?(?:标题)?"
            r"(?:改成|改为|修改为|重命名为|重命名成)\s*[「“\"']?(.+?)[」”\"']?$",
            s,
        )
    if rename:
        keyword = _clean_name(rename.group(1))
        updates["title"] = _clean_name(rename.group(2))

    desc = re.search(
        r"(?:描述|备注)(?:改成|改为|修改为|写成|设为)[：:\s]*[「“\"']?(.+?)[」”\"']?$",
        s,
    )
    if desc:
        updates["description"] = _clean_name(desc.group(1))

    if not priority_change:
        if re.search(r"(高优先级|高优|重要|紧急)", s):
            updates["priority"] = "high"
        elif re.search(r"(低优先级|低优|不急)", s):
            updates["priority"] = "low"
        elif re.search(r"(普通优先级|正常优先级)", s):
            updates["priority"] = "normal"

    if not keyword:
        keyword = re.sub(
            r"(修改|更新|调整|优先级|标题|描述|备注|改成|改为|修改为|重命名|设为|设置|高优先级|低优先级|普通|正常|高优|低优)",
            "",
            _extract_keyword(s),
        )
        keyword = _clean_name(keyword)
    return {"keyword": keyword, "updates": updates}


def _parse_filters(text: str) -> dict:
    filters: dict = {}
    if re.search(r"(未完成|没完成|进行中)", text):
        filters["completed"] = False
    elif re.search(r"(已完成|做完了)", text):
        filters["completed"] = True

    if re.search(r"(高优先级|高优)", text):
        filters["priority"] = "high"
    elif re.search(r"(低优先级|低优)", text):
        filters["priority"] = "low"
    elif re.search(r"(普通优先级|正常优先级)", text):
        filters["priority"] = "normal"
    return filters


def _parse_days(text: str) -> int:
    if re.search(r"(一个月|1个月|30\s*天)", text):
        return 30
    match = re.search(r"(\d+)\s*天", text)
    if match:
        return max(1, min(3650, int(match.group(1))))
    return 30


def _extract_keyword(text: str) -> str:
    s = text.strip()
    s = re.sub(r"^(帮我|请|麻烦你?|我想|我要|能不能|可以)", "", s)
    s = re.sub(r"(标记为|标记|设置为|设为|勾选|改为|改成)", "", s)
    s = re.sub(r"(查一下|查询|搜索|查找|找一下|找找|找|看看|看一下|列出|有哪些)", "", s)
    s = re.sub(r"(删除|删掉|移除|清除|清理|把)", "", s)
    s = re.sub(r"(已完成|未完成|没完成|完成状态|完成)", "", s)
    s = re.sub(r"(的待办|待办事项|待办|任务|事项|todo)", "", s, flags=re.I)
    s = re.sub(r"(高优先级|低优先级|普通优先级|正常优先级|高优|低优|所有|全部|这些|那些)", "", s)
    s = re.sub(r"^(关于|有关)", "", s)
    s = re.sub(r"[「」『』“”\"'《》]", "", s)
    s = _strip_particles(s)
    s = re.sub(r"为$", "", s.strip())
    return s.strip(" ，,。.?？!！：:、的")
