"""仅在 pytest 临时目录中运行，验证密码、角色、隔离、外借和数据导入。"""

import csv
import secrets
import time

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app import core, library, seed


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BOOK_DB", str(tmp_path / "test.sqlite3"))
    core.init()
    library.init()
    app = FastAPI()
    app.include_router(core.router)
    app.include_router(library.router)
    with TestClient(app) as client:
        yield client


def register(client, username="读者甲"):
    body = {"username": username, "password": secrets.token_urlsafe(14)}
    response = client.post("/api/auth/register", json=body)
    assert response.status_code == 200
    return {"Authorization": "Bearer " + response.json()["token"]}, body


def test_session_lifecycle(client):
    assert client.get("/api/state").status_code == 401
    headers, payload = register(client)
    assert client.post("/api/auth/register", json=payload).status_code == 409
    assert (
        client.post("/api/auth/register", json={**payload, "role": "admin"}).status_code
        == 422
    )
    wrong = {**payload, "password": secrets.token_urlsafe(16)}
    assert client.post("/api/auth/login", json=wrong).status_code == 401
    assert client.get("/api/auth/me", headers=headers).json()["role"] == "editor"
    with core.connect() as db:
        encoded = db.execute("SELECT password_hash FROM users").fetchone()[0]
        assert encoded.startswith("$argon2") and encoded != payload["password"]
        digest = db.execute("SELECT token_hash FROM sessions").fetchone()[0]
        assert digest != headers["Authorization"].split()[1]
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    assert client.get("/api/auth/me", headers=headers).status_code == 401
    token = client.post("/api/auth/login", json=payload).json()["token"]
    with core.connect() as db:
        db.execute("UPDATE sessions SET expires_at = ?", (int(time.time()) - 1,))
    assert (
        client.get(
            "/api/state", headers={"Authorization": "Bearer " + token}
        ).status_code
        == 401
    )


def test_loan_progress_and_tasks(client):
    headers, _ = register(client)
    client.headers.update(headers)
    original = {"title": "  星夜  ", "pages": 200, "page": 37}
    book = client.post("/api/books", json=original).json()
    book_url = f"/api/books/{book['id']}"
    assert book["title"] == "星夜"
    assert client.post("/api/books", json=original).status_code == 409
    for bad in [
        {"pages": 20},
        {"page": 201},
        {"cover": 9},
        {"owner": 42},
        {"title": "  "},
        {"page": False},
        {"target": "2025-02-29"},
        {"due": "2028-02-29"},
    ]:
        assert client.patch(book_url, json=bad).status_code == 422
    loan = {"borrower": "小林", "due": "2028-02-29"}
    assert client.patch(book_url, json=loan).json() == {**book, **loan}
    returned = client.patch(book_url, json={"borrower": "", "due": None, "page": 200})
    assert returned.json() == {**book, "page": 200}
    task = client.post(
        "/api/tasks", json={"title": "记录读后感", "book_id": book["id"]}
    ).json()
    task_url = f"/api/tasks/{task['id']}"
    assert task["done"] is False
    assert client.patch(task_url, json={"done": True}).json()["done"] is True
    assert client.delete(book_url).status_code == 200
    state = client.get("/api/state").json()
    assert state["books"] == []
    assert state["tasks"] == [{**task, "book_id": None, "done": True}]
    assert client.delete(task_url).status_code == 200
    assert client.get("/api/state").json()["tasks"] == []


def test_no_cross_owner_access(client):
    first, _ = register(client)
    second, _ = register(client, "读者乙")
    book = client.post("/api/books", headers=first, json={"title": "私人藏书"}).json()
    task = client.post("/api/tasks", headers=first, json={"title": "私人任务"}).json()
    assert client.get("/api/state", headers=second).json()["books"] == []
    for collection, item in [("books", book), ("tasks", task)]:
        url = f"/api/{collection}/{item['id']}"
        assert (
            client.patch(url, headers=second, json={"title": "覆盖"}).status_code == 404
        )
        assert client.delete(url, headers=second).status_code == 404
    link = {"title": "越权关联", "book_id": book["id"]}
    assert client.post("/api/tasks", headers=second, json=link).status_code == 404
    assert client.get("/api/state", headers=first).json()["books"] == [book]
    assert "私人藏书" not in client.get("/api/showcase").text


def test_atomic_import_maps_old_ids(client):
    headers, _ = register(client)
    user = client.get("/api/auth/me", headers=headers).json()
    books = [{"id": 77, "title": "月光", "pages": 60}]
    tasks = [{"id": 5, "title": "读最后一章", "book_id": 77}]
    with pytest.raises(HTTPException):
        library.import_data(user, books, tasks + [{"title": "无效关联", "book_id": 99}])
    assert library.list_state(user)["books"] == []
    assert library.import_data(user, books, tasks) == {
        "books": 1,
        "tasks": 1,
        "skipped": 0,
    }
    assert library.import_data(user, books, tasks) == {
        "books": 0,
        "tasks": 0,
        "skipped": 2,
    }
    state = library.list_state(user)
    assert state["tasks"][0]["book_id"] == state["books"][0]["id"] != 77


def test_seed_roles_and_session_revocation(client, tmp_path):
    assert seed.seed() is True
    path = tmp_path / "accounts.txt"
    with path.open(encoding="utf-8") as handle:
        credentials = {
            r["username"]: r["password"] for r in csv.DictReader(handle, delimiter="\t")
        }
    assert seed.seed() is False

    def sign_in(name):
        payload = {"username": name, "password": credentials[name]}
        token = client.post("/api/auth/login", json=payload).json()["token"]
        return {"Authorization": "Bearer " + token}

    admin, reader, visitor = map(sign_in, ["admin", "reader", "visitor"])
    for auth in (admin, reader, visitor):
        state = client.get("/api/state", headers=auth).json()
        assert [book["cover"] for book in state["books"]] == list(range(1, 9))
        assert len(state["tasks"]) == 4
        assert all(
            t["book_id"] in {b["id"] for b in state["books"]} for t in state["tasks"]
        )
    assert (
        client.post("/api/books", headers=visitor, json={"title": "写入"}).status_code
        == 403
    )
    assert client.get("/api/admin/users", headers=reader).status_code == 403
    rows = client.get("/api/admin/users", headers=admin).json()
    assert all(set(row) == {"id", "username", "role"} for row in rows)
    ids = {row["username"]: row["id"] for row in rows}
    change = {"role": "viewer"}
    assert (
        client.patch(
            f"/api/admin/users/{ids['admin']}", headers=admin, json=change
        ).status_code
        == 409
    )
    assert (
        client.patch(
            f"/api/admin/users/{ids['reader']}", headers=admin, json=change
        ).status_code
        == 200
    )
    assert client.get("/api/state", headers=reader).status_code == 401
    fresh = sign_in("reader")
    assert client.get("/api/state", headers=fresh).status_code == 200
    assert (
        client.post("/api/tasks", headers=fresh, json={"title": "写入"}).status_code
        == 403
    )
