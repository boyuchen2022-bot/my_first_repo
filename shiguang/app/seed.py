"""在本机执行 python -m app.seed，生成三套独立的演示书架。"""

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

from . import core, library

_ROLES = (("reader", "editor"), ("admin", "admin"), ("visitor", "viewer"))


def seed() -> bool:
    """若已初始化则保持原账号、密码及私人书架不变。"""
    core.init()
    library.init()
    destination = core.db_path().with_name("accounts.txt")
    sample = library.showcase()
    wrote_file = False
    try:
        with core.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            present = db.execute(
                "SELECT username FROM users WHERE username IN (?, ?, ?)",
                tuple(name for name, _ in _ROLES),
            ).fetchall()
            if len(present) == len(_ROLES):
                return False
            if present or destination.exists():
                raise RuntimeError(
                    "演示用户名或账号文件已存在。请核对数据库和文件，原数据保持不变。"
                )
            rows = ["username\trole\tpassword"]
            for name, role in _ROLES:
                password = secrets.token_urlsafe(18)
                uid = db.execute(
                    "INSERT INTO users(username, password_hash, role) VALUES (?, ?, ?)",
                    (name, core.hash_password(password), role),
                ).lastrowid
                library._import_data(db, uid, sample["books"], sample["tasks"])
                rows.append(f"{name}\t{role}\t{password}")
            # 独占创建，避免覆盖原有凭据。类 Unix 环境只允许文件所有者读写。
            fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            wrote_file = True
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as output:
                output.write("\n".join(rows) + "\n")
    except Exception:
        if wrote_file:
            destination.unlink(missing_ok=True)
        raise
    return True


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    if seed():
        print(
            "示例书架已初始化，登录信息保存在数据库同目录的 accounts.txt，请妥善保管。"
        )
    else:
        print("已有演示账号，保留全部原始数据和登录信息。")
