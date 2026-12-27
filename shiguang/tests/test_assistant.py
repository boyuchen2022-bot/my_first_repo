"""使用隔离的 SQLite 和模拟模型响应，不依赖网络或本机模型。"""

import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import assistant, core, library, transfer


def _register(client, username):
    response = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": secrets.token_urlsafe(12),
        },
    )
    response.raise_for_status()
    return {"Authorization": "Bearer " + response.json()["token"]}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BOOK_DB", str(tmp_path / "assistant.sqlite3"))
    monkeypatch.setattr(assistant, "_pending", {})
    core.init()
    library.init()
    app = FastAPI()
    for module in (core, library, assistant, transfer):
        app.include_router(module.router)
    with TestClient(app) as session:
        session.headers.update(_register(session, "测试读者甲"))
        yield session


def _ask(client, message, provider="rules", files=None):
    response = client.post(
        "/api/chat", data={"message": message, "provider": provider}, files=files
    )
    response.raise_for_status()
    return response.json()


def _state(client):
    return client.get("/api/state").json()


def _execute(client, text):
    before = _state(client)
    answer = _ask(client, text)
    assert answer["confirmation"] and _state(client) == before
    response = client.post(
        "/api/chat/confirm", json={"confirmation": answer["confirmation"]}
    )
    response.raise_for_status()
    assert response.json()["confirmation"] is None
    return _state(client)


def test_tasks(client):
    task = _execute(client, "帮我新增一个任务：明天整理笔记")["tasks"][0]
    assert task["title"] == "整理笔记"
    assert task["due"] == (library.today() + timedelta(days=1)).isoformat()
    assert "整理笔记" in _ask(client, "查看未完成任务")["reply"]
    assert (
        _execute(client, "把任务 #1 改为 复习第二章")["tasks"][0]["title"]
        == "复习第二章"
    )
    assert _execute(client, "修改任务 1 为 整理大纲")["tasks"][0]["title"] == "整理大纲"
    assert "整理大纲" in _ask(client, "查看任务 #1")["reply"]
    assert _execute(client, "完成任务 #1")["tasks"][0]["done"]
    assert not _ask(client, "不要删除任务 #1")["confirmation"]
    assert _execute(client, "删除任务 #1")["tasks"] == []


def test_book_progress_and_loan(client):
    book = _execute(client, "添加图书《小王子》 作者 圣埃克苏佩里 共120页")["books"][0]
    assert book["author"] == "圣埃克苏佩里" and book["pages"] == 120
    assert (
        _execute(client, "新增任务 明天读完《小王子》")["tasks"][0]["book_id"]
        == book["id"]
    )
    assert _execute(client, "《小王子》读到第30页")["books"][0]["page"] == 30
    assert "30/120" in _ask(client, "查询《小王子》")["reply"]
    assert not _ask(client, "《小王子》读到第130页")["confirmation"]
    assert _execute(client, "把《小王子》进度更新为50%")["books"][0]["page"] == 60
    assert not _ask(client, "《小王子》读到第-5页")["confirmation"]
    lent = _execute(client, "把《小王子》借给小林，14天后归还")["books"][0]
    assert (
        lent["borrower"] == "小林"
        and lent["due"] == (library.today() + timedelta(days=14)).isoformat()
    )
    assert "小林" in _ask(client, "查看借阅")["reply"]
    assert not _ask(client, "把《小王子》借给小赵")["confirmation"]
    returned = _execute(client, "归还《小王子》")["books"][0]
    assert not returned["borrower"] and returned["due"] is None


def test_owner_expiry_and_replay(client):
    payload = {"confirmation": _ask(client, "新增任务 练习速读")["confirmation"]}
    other = _register(client, "测试读者乙")
    assert (
        client.post("/api/chat/confirm", headers=other, json=payload).status_code == 409
    )
    with ThreadPoolExecutor(2) as pool:
        requests = [
            pool.submit(client.post, "/api/chat/confirm", json=payload)
            for _ in range(2)
        ]
    assert sorted(r.result().status_code for r in requests) == [200, 409]
    assert len(_state(client)["tasks"]) == 1
    token = _ask(client, "删除任务 #1")["confirmation"]
    assistant._pending[token].expires = 0
    assert (
        client.post("/api/chat/confirm", json={"confirmation": token}).status_code
        == 409
    )
    token = _ask(client, "删除任务 #1")["confirmation"]
    client.patch("/api/tasks/1", json={"title": "已修改"})
    assert (
        client.post("/api/chat/confirm", json={"confirmation": token}).status_code
        == 409
    )
    assert _state(client)["tasks"][0]["title"] == "已修改"


def test_viewer_and_unauthenticated(client):
    pending = _ask(client, "新增任务 复习")["confirmation"]
    with core.connect() as db:
        db.execute("UPDATE users SET role='viewer'")
    files = {"file": ("list.txt", "《边城》".encode())}
    assert not _ask(client, "分析", files=files)["confirmation"]
    assert client.post("/api/import", files=files).status_code == 403
    assert (
        client.post("/api/chat/confirm", json={"confirmation": pending}).status_code
        == 403
    )
    assert (
        client.post(
            "/api/chat", data={"message": "新增任务 复习", "provider": "rules"}
        ).status_code
        == 403
    )
    client.headers.pop("Authorization")
    assert (
        client.get("/api/export").status_code
        == client.get("/api/ai/status").status_code
        == 401
    )
    assert client.post("/api/chat", data={"message": "查看任务"}).status_code == 401


def test_cloud_classification_and_privacy(client, monkeypatch):
    secret = secrets.token_urlsafe(16)
    monkeypatch.setenv("CLOUD_BASE_URL", "https://example.invalid/v1/")
    monkeypatch.setenv("CLOUD_API_KEY", secret)
    monkeypatch.setenv("CLOUD_MODEL", "demo")
    calls = []

    def mock_post(url, **kwargs):
        assert url == "https://example.invalid/v1/chat/completions"
        assert kwargs["headers"] == {"Authorization": "Bearer " + secret}
        body = kwargs["json"]
        assert body["model"] == "demo"
        assert body["messages"][-1]["content"] == "查询《书名》N"
        assert secret not in str(body)
        calls.append(url)
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "choices": [{"message": {"content": '{"intent":"查询图书"}'}}],
            },
        )

    monkeypatch.setattr(assistant.httpx, "post", mock_post)
    assert _ask(client, "查询《私人笔记》 13012345678", "cloud")["provider"] == "cloud"
    files = {"file": ("list.txt", "《边城》".encode())}
    attachment = _ask(client, "只分析", "cloud", files)
    assert not attachment["confirmation"] and len(calls) == 1


def test_model_fallback(client, monkeypatch):
    def timeout(*args, **kwargs):
        raise httpx.ReadTimeout("offline")

    monkeypatch.setattr(assistant.httpx, "post", timeout)
    assert _ask(client, "查看任务", "auto")["provider"] == "rules"
    monkeypatch.setattr(assistant, "_classify", lambda *args: "删除任务")
    assert _ask(client, "查看任务", "ollama")["confirmation"] is None
    assert _ask(client, "查看我的任务", "ollama")["provider"] == "rules"
    monkeypatch.setattr(assistant, "_classify", lambda *args: "阅读统计")
    reply = _ask(client, "给我做个小结", "ollama")
    assert "累计读了" in reply["reply"] and reply["provider"] == "ollama"


def test_import_and_export(client):
    payload = {
        "books": [{"id": 99, "title": "白夜", "pages": 102, "page": 51}],
        "tasks": [{"title": "重读第一章", "book_id": 99}],
    }
    files = {"file": ("shelf.json", json.dumps(payload).encode())}
    preview = _ask(client, "分析书单", files=files)
    assert "51 页" in preview["reply"] and not _state(client)["books"]
    assert (
        client.post(
            "/api/chat/confirm", json={"confirmation": preview["confirmation"]}
        ).status_code
        == 200
    )
    backup = client.get("/api/export")
    assert backup.json()["tasks"][0]["book_id"] == backup.json()["books"][0]["id"] != 99
    client.patch("/api/books/1", json={"page": 102})
    assert client.post("/api/import", files=files).json()["skipped"] == 2
    assert _state(client)["books"][0]["page"] == 102
    client.headers.update(_register(client, "测试读者乙"))
    assert (
        client.post(
            "/api/import", files={"file": ("copy.json", backup.content)}
        ).status_code
        == 200
    )
    state = _state(client)
    assert state["books"][0]["id"] == state["tasks"][0]["book_id"] != 1
    assert state["books"][0]["page"] == 51


@pytest.mark.parametrize(
    ("name", "data", "status"),
    [
        ("s.csv", b"title,pages\nX,10\nY,-1", 422),
        ("s.csv", b"title,pages\nX,1,2", 422),
        ("s.json", b'{"tasks":[{"title":"X","book_id":1}]}', 422),
        ("s.json", b'{"books":[{"title":"X"},{"title":"Y","pages":1,"page":2}]}', 422),
        ("s.json", b"{broken", 422),
        ("s.txt", b"\xff\xfe", 422),
        ("s.exe", b"XYZ", 415),
        ("s.txt", b"X" * (transfer.MAX_FILE + 1), 413),
    ],
    ids=["number", "columns", "link", "page", "syntax", "utf8", "type", "size"],
)
def test_reject_bad_file(client, name, data, status):
    response = client.post("/api/chat", files={"file": (name, data)})
    assert response.status_code == status
    assert not _state(client)["books"] and not _state(client)["tasks"]


def test_extract_tasks_local_only(client, monkeypatch):
    lines = [
        "待办：新书摘录",
        "已完成：还书",
        "- [x] 旧任务",
        "- [ ] 复习",
        "计划：写读后感",
        "已取消预约",
        "明天讨论结尾",
        "随笔",
    ]
    files = {"file": ("list.txt", "\n".join(lines).encode())}
    selected = [2, 3, 6, 7]
    calls = []

    def mock_post(url, **kwargs):
        assert (
            url.host == "127.0.0.1"
            and not kwargs["follow_redirects"]
            and not kwargs["trust_env"]
        )
        calls.append(url)
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"message": {"content": json.dumps(selected)}},
        )

    monkeypatch.setattr(assistant.httpx, "post", mock_post)
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:11434")
    answer = _ask(client, "提取待办", "auto", files)
    assert answer["provider"] == "ollama" and "校验" in answer["reply"]
    assert not _state(client)["tasks"]
    client.post(
        "/api/chat/confirm", json={"confirmation": answer["confirmation"]}
    ).raise_for_status()
    state = _state(client)
    assert not state["books"] and [t["title"] for t in state["tasks"]] == [
        lines[i] for i in (0, 3, 4, 6)
    ]
    data = {"message": "提取任务", "provider": "ollama"}
    selected[:] = [0, 42]
    assert client.post("/api/chat", data=data, files=files).status_code == 503
    assert (
        client.post(
            "/api/chat", data=data, files={"file": ("long.txt", b"X" * 2001)}
        ).status_code
        == 422
    )
    monkeypatch.setenv("OLLAMA_URL", "https://example.invalid")
    assert client.post("/api/chat", data=data, files=files).status_code == 503
    assert (
        client.post(
            "/api/chat", data={**data, "provider": "cloud"}, files=files
        ).status_code
        == 422
    )
    with core.connect() as db:
        db.execute("UPDATE users SET role='viewer'")
    assert client.post("/api/chat", data=data, files=files).status_code == 403
    assert len(calls) == 2
