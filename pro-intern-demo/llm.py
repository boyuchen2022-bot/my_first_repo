"""大模型语义解析（火山方舟 Ark，OpenAI 兼容接口）。

配置优先级：
1. 环境变量 ARK_API_KEY / ARK_MODEL / ARK_BASE_URL
2. 项目根目录 .env（已在 .gitignore 中忽略，只提交 .env.example）

未配置 ARK_API_KEY 或调用失败时返回 None，assistant 会自动回退到本地规则解析。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from openai import OpenAI

DEFAULT_BASE_URL = "https://ark.cn-beijing.volces.com/api/v3"
DEFAULT_MODEL = "doubao-seed-2-1-lite-260915"


def load_dotenv(path: str | Path | None = None) -> None:
    """轻量加载 .env：已存在的环境变量优先，不会被文件覆盖"""
    env_path = Path(path) if path else Path(__file__).resolve().parent / ".env"
    if not env_path.is_file():
        return
    try:
        lines = env_path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return

    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if key not in os.environ:
            os.environ[key] = value


load_dotenv()

SYSTEM_PROMPT = """你是「待办助手」的语义解析器，负责把用户的任意一句自然语言解析成结构化 JSON。只输出一个 JSON 对象，不要输出解释或代码块。

可用 intent：
- recommend：询问现在该做什么、下一步做什么、请求任务推荐
- stats：统计待办数量或分布
- search：查询、列出、筛选待办（只读）
- create_todo：新增待办，可以一次新增多条
- update_todo：修改已有待办的标题、描述或优先级
- delete_old_completed：删除若干天前完成的待办
- clear_completed：清除全部已完成待办
- delete_todo：删除指定或符合条件的待办
- toggle_todo：把待办标记为完成 / 未完成
- answer：基于给出的待办数据回答用户的问题
- irrelevant：与待办管理系统无关的输入（闲聊、写代码、问天气、通用知识等）

请只输出这些字段（没有的用空字符串、空数组、null 或默认值）：
intent：上述之一
keyword：用于匹配标题或描述的关键字，可为空
titles：create_todo 要新增的标题数组，可多条
target_ids：用户明确指向某条待办时，从「当前待办」里选出对应编号
updates：update_todo 要修改的字段，例如 {"title": "新标题", "priority": "high"}，没提到的字段省略
filters：附加筛选条件 {"completed": true/false/null, "priority": "low/normal/high/null"}
days：delete_old_completed 的天数，默认 30
completed：toggle_todo 的目标状态（true=标记完成，false=标记未完成）
reply：answer / irrelevant 时给用户看的回答
needs_clarification：信息不足时为 true
question：needs_clarification 为 true 时给用户的一句追问
reason：一句话说明你的理解

规则：
- 用户一次提到多件事时，放进 titles 数组，不要合并成一条。
- 标题保留时间、地点等限定词（例如「今天开产品评审会」）。
- 只说了「开会」「讨论」这类没有具体内容的话时，needs_clarification=true，并给出 question。
- 用户明确指代某条待办（例如「把写周报删掉」）优先填 target_ids；不确定时用 keyword 模糊匹配。
- 「删除 N 天前 / 一个月前的完成事项」→ delete_old_completed，days 分别填 N / 30。
- 「删除所有已完成」→ clear_completed。
- 「把 X 标记完成 / 未完成」→ toggle_todo，completed 表示目标状态。
- 与待办完全无关的输入 → irrelevant，并在 reply 里礼貌说明你只负责待办管理，不要强行解析成待办操作。
- answer 必须基于「当前待办」数据回答，不要编造不存在的待办。
- 如果这次是在补充上一轮追问的信息，要结合原始任务重新判断 intent。
"""


def model_name() -> str:
    return os.getenv("ARK_MODEL") or DEFAULT_MODEL


def base_url() -> str:
    return os.getenv("ARK_BASE_URL") or DEFAULT_BASE_URL


def configured() -> bool:
    return bool(os.getenv("ARK_API_KEY"))


def _extract_json(raw: str) -> dict:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start : end + 1])
        raise


def interpret(
    message: str, *, context: str | None = None, snapshot: str | None = None
) -> dict | None:
    """让大模型把一句话解析成结构化意图；未配置 API Key 时返回 None"""
    api_key = os.getenv("ARK_API_KEY")
    if not api_key:
        return None

    client = OpenAI(base_url=base_url(), api_key=api_key, timeout=60)

    parts: list[str] = []
    if snapshot:
        parts.append(f"当前待办数据：\n{snapshot}")
    if context:
        parts.append(
            "这是一次需要补充信息的任务。\n"
            f"原始任务：{context}\n"
            f"用户补充：{message}\n"
            "请结合原始任务和补充信息重新解析。"
        )
    else:
        parts.append(f"用户输入：{message}")
    user_content = "\n\n".join(parts)

    try:
        # Responses 接口在方舟上响应更快，优先使用；不可用时回退 chat.completions
        raw = _responses(client, user_content)
    except Exception:
        raw = _chat_completion(client, user_content)

    data = _extract_json(raw)
    data["_model"] = model_name()
    return data


def _chat_completion(client: OpenAI, user_content: str) -> str:
    response = client.chat.completions.create(
        model=model_name(),
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
        temperature=0.1,
    )
    return response.choices[0].message.content or ""


def _responses(client: OpenAI, user_content: str) -> str:
    responses_api = getattr(client, "responses", None)
    if responses_api is None:
        raise RuntimeError("当前 openai SDK 不支持 responses 接口")
    response = responses_api.create(
        model=model_name(),
        instructions=SYSTEM_PROMPT,
        input=user_content,
    )
    return response.output_text or ""
