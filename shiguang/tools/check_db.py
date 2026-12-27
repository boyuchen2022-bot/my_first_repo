"""运行 python tools/check_db.py，在临时库中复核 CRUD、角色和会话。"""

import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]


def check(value, expected):
    if value != expected:
        raise RuntimeError(f"验证未通过，预期 {expected!r}，实际 {value!r}")


def run(db: Path, sqlite: str):
    sys.path.insert(0, str(ROOT))
    from app import core, library, seed

    # 独立挂载业务路由，避免加载本机 .env、其他服务或生产数据。
    check(core.db_path(), db.resolve())
    check(seed.seed(), True)
    app = FastAPI()
    app.include_router(core.router)
    app.include_router(library.router)

    def query(sql):
        data = subprocess.run(
            [
                sqlite,
                "-batch",
                "-bail",
                "-json",
                db.name,
                "PRAGMA foreign_keys=ON; " + sql,
            ],
            cwd=db.parent,
            capture_output=True,
            check=True,
            encoding="utf-8",
            timeout=15,
        ).stdout.strip()
        return json.loads(data) if data else []

    with db.with_name("accounts.txt").open(encoding="utf-8") as handle:
        accounts = {
            row["username"]: row["password"]
            for row in csv.DictReader(handle, delimiter="\t")
        }

    with TestClient(app) as client:

        def login(name):
            response = client.post(
                "/api/auth/login", json={"username": name, "password": accounts[name]}
            )
            check(response.status_code, 200)
            return {"Authorization": "Bearer " + response.json()["token"]}

        admin, reader, visitor = map(login, ("admin", "reader", "visitor"))
        info = {
            "环境": "FastAPI TestClient + sqlite3 CLI，独立临时数据库",
            "sqlite3": query("SELECT sqlite_version() AS version;")[0]["version"],
            "数据表": query(
                "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name;"
            ),
            "操作": [],
        }
        roles = {"环境": "独立演示账号，以下操作在同一临时库完成", "检查": []}

        def record(description, method, url, headers, expected, **kwargs):
            response = client.request(method, url, headers=headers, **kwargs)
            check(response.status_code, expected)
            roles["检查"].append(
                {
                    "验证": description,
                    "请求": f"{method} {url}",
                    "状态码": response.status_code,
                }
            )
            return response

        payload = {"title": "夜读札记", "author": "示例作者", "pages": 240, "page": 12}
        post = client.post("/api/books", headers=reader, json=payload)
        check(post.status_code, 200)
        book_id = int(post.json()["id"])
        url = f"/api/books/{book_id}"
        selection = f"SELECT title, author, pages, page FROM books WHERE id={book_id};"

        def snapshot(label, response, expected_rows):
            check(response.status_code, 200)
            rows = query(selection)
            check(rows, expected_rows)
            info["操作"].append(
                {
                    "请求": label,
                    "状态码": response.status_code,
                    "sqlite3 查询": selection,
                    "库内结果": rows,
                }
            )

        snapshot("POST /api/books", post, [payload])
        state = client.get("/api/state", headers=reader)
        check(post.json() in state.json()["books"], True)
        snapshot("GET /api/state", state, [payload])
        updated = client.patch(url, headers=reader, json={"page": 106})
        snapshot(f"PATCH {url}", updated, [{**payload, "page": 106}])
        record("管理员不能更改他人书架", "PATCH", url, admin, 404, json={"page": 88})
        check(query(selection)[0]["page"], 106)
        snapshot(f"DELETE {url}", client.delete(url, headers=reader), [])

        # 直接使用本机 sqlite3 再跑一遍 SQL，演示数据库端的变化。
        commands = [
            (
                (
                    "INSERT INTO books(owner, title, author, category, cover, pages, page, note, borrower) "
                    "SELECT id, 'CLI sample', '', 'Demo', 1, 90, 0, '', '' FROM users WHERE username='reader';"
                ),
                [{"page": 0}],
            ),
            ("UPDATE books SET page=30 WHERE title='CLI sample';", [{"page": 30}]),
            ("DELETE FROM books WHERE title='CLI sample';", []),
        ]
        info["命令行复核"] = []
        for change, expected in commands:
            sql = change + " SELECT page FROM books WHERE title='CLI sample';"
            result = query(sql)
            check(result, expected)
            info["命令行复核"].append({"SQL": sql, "结果": result})
        info["完整性"] = query("PRAGMA integrity_check;")
        check(info["完整性"], [{"integrity_check": "ok"}])
        check(query("PRAGMA foreign_key_check;"), [])

        record("未登录不可读取", "GET", "/api/state", {}, 401)
        record("只读用户可查看书架", "GET", "/api/state", visitor, 200)
        record("只读用户不可新增", "POST", "/api/books", visitor, 403, json=payload)
        record("编辑用户不可列出账号", "GET", "/api/admin/users", reader, 403)
        users = record("管理员查看角色", "GET", "/api/admin/users", admin, 200).json()
        ids = {row["username"]: row["id"] for row in users}
        user_url = f"/api/admin/users/{ids['reader']}"
        self_url = f"/api/admin/users/{ids['admin']}"
        record(
            "不能降低自己的权限", "PATCH", self_url, admin, 409, json={"role": "viewer"}
        )
        record(
            "管理员将编辑用户改为只读",
            "PATCH",
            user_url,
            admin,
            200,
            json={"role": "viewer"},
        )
        roles["降权后数据库状态"] = query(
            "SELECT role, COUNT(s.user_id) AS active_sessions FROM users u "
            "LEFT JOIN sessions s ON u.id=s.user_id WHERE username='reader' GROUP BY u.id;"
        )
        check(roles["降权后数据库状态"], [{"role": "viewer", "active_sessions": 0}])
        record("原登录凭据失效", "GET", "/api/auth/me", reader, 401)
        fresh = login("reader")
        record("重新登录后可查看", "GET", "/api/state", fresh, 200)
        record("重新登录后写入被拒", "POST", "/api/books", fresh, 403, json=payload)
        record(
            "管理员恢复编辑权限", "PATCH", user_url, admin, 200, json={"role": "editor"}
        )
        record("恢复角色后旧凭据同样失效", "GET", "/api/state", fresh, 401)
        record(
            "重新登录后可写入", "POST", "/api/books", login("reader"), 200, json=payload
        )
    return {"02-sqlite.json": info, "04-roles.json": roles}


def main():
    sqlite = shutil.which("sqlite3")
    if not sqlite:
        raise SystemExit("未找到 sqlite3，请将 SQLite 命令行程序加入 PATH。")
    with tempfile.TemporaryDirectory(prefix="shiguang-") as directory:
        db = Path(directory) / "check.sqlite3"
        with patch.dict(os.environ, {"BOOK_DB": str(db)}):
            reports = run(db, sqlite)
    evidence = ROOT / "evidence"
    evidence.mkdir(exist_ok=True)
    for name, report in reports.items():
        (evidence / name).write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"验证通过 evidence/{name}")


if __name__ == "__main__":
    main()
