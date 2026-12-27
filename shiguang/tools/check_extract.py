"""python -m tools.check_extract 使用真实本机 Ollama 与独立的临时数据库。"""

import os
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dotenv import load_dotenv
from fastapi.testclient import TestClient

from app import assistant
from tools.check_chat import ROOT, _login, _save, _state


def main():
    load_dotenv(ROOT / ".env")
    source = ROOT / "examples" / "tasks.txt"
    raw = source.read_bytes()
    lines = raw.decode("utf-8").splitlines()
    with (
        TemporaryDirectory() as folder,
        patch.dict(os.environ, BOOK_DB=str(Path(folder) / "extract.sqlite3")),
    ):
        from app.main import app

        with TestClient(app) as client:
            _login(client, "提取验收员")
            before = _state(client)
            response = client.post(
                "/api/chat",
                data={"provider": "ollama", "message": "提取任务"},
                files={"file": (source.name, raw)},
            )
            response.raise_for_status()
            preview = response.json()
            assert preview["provider"] == "ollama" and before == _state(client)
            assert preview["confirmation"]
            result = client.post(
                "/api/chat/confirm", json={"confirmation": preview["confirmation"]}
            )
            result.raise_for_status()
            after = _state(client)
            tasks = [t["title"] for t in after["tasks"]]
            assert tasks == [lines[1], lines[3]] and not after["books"]
            _save(
                "05-extract.json",
                {
                    "checked_at": datetime.now()
                    .astimezone()
                    .isoformat(timespec="seconds"),
                    "model": assistant._ollama()[1],
                    "provider": preview["provider"],
                    "file": source.name,
                    "input_lines": lines,
                    "selected_lines": [lines.index(t) + 1 for t in tasks],
                    "preview": preview["reply"],
                    "unchanged_before_confirm": True,
                    "result": result.json()["reply"],
                    "tasks_after": tasks,
                    "books_after": len(after["books"]),
                },
            )


if __name__ == "__main__":
    main()
