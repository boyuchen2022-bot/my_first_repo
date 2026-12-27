"""拾光书架的数据库连接、账号、会话和角色权限。"""

import hashlib
import os
import secrets
import sqlite3
import time
from pathlib import Path
from threading import BoundedSemaphore
from typing import Annotated, Literal

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, HTTPException
from fastapi import Path as PathParam
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, SecretStr

router = APIRouter(prefix="/api", tags=["账号与权限"])
_bearer = HTTPBearer(auto_error=False)
_hasher = PasswordHasher()
_hash_slots = BoundedSemaphore(2)  # 限制同时进行的内存密集型密码运算数量
_SESSION_SECONDS = 7 * 24 * 3600
_DEFAULT_DB = Path(__file__).resolve().parents[1] / "data" / "shelf.sqlite3"
_PUBLIC = "id, username, role"


def db_path() -> Path:
    return Path(os.getenv("BOOK_DB") or _DEFAULT_DB).expanduser().resolve()


class _Connection(sqlite3.Connection):
    """退出 with 块时提交或回滚，并释放文件句柄。"""

    def __exit__(self, *exc):
        try:
            return super().__exit__(*exc)
        finally:
            self.close()


def connect() -> sqlite3.Connection:
    db = sqlite3.connect(db_path(), timeout=10, factory=_Connection)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init() -> None:
    db_path().parent.mkdir(parents=True, exist_ok=True)
    with connect() as db:
        db.executescript("""
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'editor'
                    CHECK(role IN ('admin','editor','viewer'))
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS sessions_owner ON sessions(user_id);
            CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires_at);
        """)


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(pattern=r"^[a-zA-Z0-9_\-\u4e00-\u9fff]{3,32}$")
    password: SecretStr = Field(min_length=8, max_length=128)


class RoleChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["admin", "editor", "viewer"]


def hash_password(password: str) -> str:
    with _hash_slots:
        return _hasher.hash(password)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _new_session(db: sqlite3.Connection, user_id: int) -> dict:
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
    db.execute(
        "INSERT INTO sessions(token_hash, user_id, expires_at) VALUES (?, ?, ?)",
        (_digest(token), user_id, now + _SESSION_SECONDS),
    )
    user = db.execute(
        f"SELECT {_PUBLIC} FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    return {"token": token, "user": dict(user)}


def _token_hash(
    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    if auth is None:
        raise HTTPException(401, "请先登录", headers={"WWW-Authenticate": "Bearer"})
    return _digest(auth.credentials)


def current(token_hash: Annotated[str, Depends(_token_hash)]) -> dict:
    with connect() as db:
        user = db.execute(
            """
            SELECT u.id, u.username, u.role FROM users u
            JOIN sessions s ON s.user_id = u.id
            WHERE s.token_hash = ? AND s.expires_at > ?
        """,
            (token_hash, int(time.time())),
        ).fetchone()
    if user is None:
        raise HTTPException(
            401, "登录已失效，请重新登录", headers={"WWW-Authenticate": "Bearer"}
        )
    return dict(user)


def writer(user: Annotated[dict, Depends(current)]) -> dict:
    if user["role"] not in ("admin", "editor"):
        raise HTTPException(403, "此账号只有查看权限")
    return user


def _admin(user: Annotated[dict, Depends(current)]) -> dict:
    if user["role"] != "admin":
        raise HTTPException(403, "需要管理员权限")
    return user


@router.post("/auth/register")
def register(data: Credentials):
    password = data.password.get_secret_value()
    if not password.strip():
        raise HTTPException(422, "密码不能全为空白字符")
    encoded = hash_password(password)
    with connect() as db:
        try:
            user_id = db.execute(
                "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                (data.username, encoded),
            ).lastrowid
        except sqlite3.IntegrityError:
            raise HTTPException(409, "用户名已存在") from None
        return _new_session(db, user_id)


@router.post("/auth/login")
def login(data: Credentials):
    with connect() as db:
        user = db.execute(
            "SELECT id, password_hash FROM users WHERE username = ?", (data.username,)
        ).fetchone()
        password = data.password.get_secret_value()
        with _hash_slots:
            try:
                if user is None:
                    # 无此账号时也执行一次密码运算。
                    _hasher.hash(password)
                else:
                    _hasher.verify(user["password_hash"], password)
            except (VerificationError, InvalidHashError):
                user = None
        if user is None:
            raise HTTPException(401, "用户名或密码错误")
        return _new_session(db, user["id"])


@router.get("/auth/me")
def me(user: Annotated[dict, Depends(current)]):
    return user


@router.post("/auth/logout")
def logout(token_hash: Annotated[str, Depends(_token_hash)]):
    with connect() as db:
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
    return {"ok": True}


@router.get("/admin/users")
def users(admin: Annotated[dict, Depends(_admin)]):
    with connect() as db:
        return [
            dict(row) for row in db.execute(f"SELECT {_PUBLIC} FROM users ORDER BY id")
        ]


@router.patch("/admin/users/{user_id}")
def change_role(
    user_id: Annotated[int, PathParam(ge=1, le=2**63 - 1)],
    data: RoleChange,
    admin: Annotated[dict, Depends(_admin)],
):
    if user_id == admin["id"]:
        raise HTTPException(409, "不能修改自己的角色")
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        # 两个管理员并发操作时，也要保证至少保留一位管理员。
        if not db.execute(
            "SELECT 1 FROM users WHERE id = ? AND role = 'admin'", (admin["id"],)
        ).fetchone():
            raise HTTPException(403, "需要管理员权限")
        row = db.execute(
            f"SELECT {_PUBLIC} FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(404, "用户不存在")
        if data.role != row["role"]:
            db.execute("UPDATE users SET role = ? WHERE id = ?", (data.role, user_id))
            db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        return {**dict(row), "role": data.role}
