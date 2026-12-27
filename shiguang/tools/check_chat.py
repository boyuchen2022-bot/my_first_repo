"""在 shiguang 目录运行 python -m tools.check_chat，使用真实 Ollama 和临时书架。"""

import json
import os
import secrets
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import assistant, core, library, transfer

ROOT = Path(__file__).resolve().parents[1]


def _save(filename: str, report: dict):
    path = ROOT / "evidence" / filename
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"{filename} 已保存")


def _login(client, username):
    response = client.post(
        "/api/auth/register",
        json={"username": username, "password": secrets.token_urlsafe(16)},
    )
    response.raise_for_status()
    client.headers["Authorization"] = "Bearer " + response.json()["token"]


def _state(client):
    response = client.get("/api/state")
    response.raise_for_status()
    return response.json()


def _ollama_check(client, timestamp):
    _login(client, "验收读者甲")
    status = client.get("/api/ai/status").json()
    if not status["ollama"]:
        raise RuntimeError(
            "本机 Ollama 未启动或缺少指定模型，请先检查 /api/ai/status。"
        )
    actions = []
    for text, expected in [
        ("新增任务 明天整理读书笔记", "整理读书笔记"),
        ("查看我的任务", "整理读书笔记"),
        ("把任务 #1 改为 复习第二章", "复习第二章"),
        ("完成任务 #1", "复习第二章"),
        ("删除任务 #1", None),
    ]:
        before = _state(client)
        answer = client.post("/api/chat", data={"message": text, "provider": "ollama"})
        answer.raise_for_status()
        data = answer.json()
        if data["provider"] != "ollama":
            raise RuntimeError(f"{text} 没有成功使用本地模型，请检查 Ollama。")
        assert before == _state(client)
        entry = {
            "input": text,
            "provider": data["provider"],
            "reply": data["reply"],
            "unchanged_before_confirm": True,
        }
        if text == "查看我的任务":
            assert expected in data["reply"] and data["confirmation"] is None
        else:
            assert data["confirmation"]
            request = {"confirmation": data["confirmation"]}
            result = client.post("/api/chat/confirm", json=request)
            result.raise_for_status()
            entry["result"] = result.json()["reply"]
            repeat = client.post("/api/chat/confirm", json=request)
            assert repeat.status_code == 409
            entry["replay_http"] = repeat.status_code
        tasks = _state(client)["tasks"]
        assert [t["title"] for t in tasks] == ([expected] if expected else [])
        if tasks:
            assert tasks[0]["done"] == (text == "完成任务 #1")
        entry["tasks_after"] = tasks
        actions.append(entry)
    _save(
        "03-ollama.json",
        {"checked_at": timestamp, "model": status["model"], "actions": actions},
    )


def _transfer_check(client, timestamp):
    actions = []
    for name, books, tasks in [
        ("books.csv", 3, 0),
        ("books.txt", 3, 0),
        ("reading.json", 2, 2),
    ]:
        raw = (ROOT / "examples" / name).read_bytes()
        before = _state(client)
        response = client.post(
            "/api/chat",
            data={"message": "分析并导入这份书单"},
            files={"file": (name, raw)},
        )
        response.raise_for_status()
        preview = response.json()
        assert preview["provider"] == "rules" and before == _state(client)
        confirm = client.post(
            "/api/chat/confirm", json={"confirmation": preview["confirmation"]}
        )
        confirm.raise_for_status()
        after = _state(client)
        assert len(after["books"]) - len(before["books"]) == books
        assert len(after["tasks"]) - len(before["tasks"]) == tasks
        actions.append(
            {
                "file": name,
                "provider": preview["provider"],
                "preview": preview["reply"],
                "unchanged_before_confirm": True,
                "result": confirm.json()["reply"],
            }
        )
    backup = client.get("/api/export")
    backup.raise_for_status()
    files = {"file": ("backup.json", backup.content)}
    duplicate = client.post("/api/import", files=files).json()
    assert duplicate["skipped"] == 10
    _login(client, "验收读者乙")
    copied = client.post("/api/import", files=files).json()
    assert copied["books"] == 8 and copied["tasks"] == 2
    state = _state(client)
    titles = {book["id"]: book["title"] for book in state["books"]}
    links = {task["title"]: titles[task["book_id"]] for task in state["tasks"]}
    assert list(links.values()) == ["瓦尔登湖", "从一到无穷大"]
    bad = b'{"books":[{"title":"X"},{"title":"Y","pages":1,"page":2}]}'
    invalid = client.post("/api/import", files={"file": ("invalid.json", bad)})
    assert invalid.status_code == 422 and _state(client) == state
    _save(
        "05-import.json",
        {
            "checked_at": timestamp,
            "attachments": actions,
            "same_user": duplicate,
            "new_user": copied,
            "restored_links": links,
            "invalid_file_http": invalid.status_code,
            "unchanged_after_rejection": True,
        },
    )


def main():
    load_dotenv(ROOT / ".env")
    app = FastAPI()
    for module in (core, library, assistant, transfer):
        app.include_router(module.router)
    timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
    with (
        TemporaryDirectory() as folder,
        patch.dict(os.environ, BOOK_DB=str(Path(folder) / "check.sqlite3")),
    ):
        core.init()
        library.init()
        with TestClient(app) as client:
            _ollama_check(client, timestamp)
            _transfer_check(client, timestamp)


if __name__ == "__main__":
    main()
