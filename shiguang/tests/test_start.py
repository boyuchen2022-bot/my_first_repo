from fastapi.testclient import TestClient


def test_start(tmp_path, monkeypatch):
    monkeypatch.setenv("BOOK_DB", str(tmp_path / "start.sqlite3"))
    from app.main import app

    with TestClient(app) as client:
        assert client.get("/api/health").json()["service"] == "shiguang"
        assert "拾光书架" in client.get("/").text
