"""可选端到端实测。独立运行临时服务和数据库，不向公网发送凭据。"""

import csv
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evidence"
URL = "http://127.0.0.1:8157"


def check(db):
    rows = csv.DictReader(
        (db.parent / "accounts.txt").read_text("utf-8").splitlines(), delimiter="\t"
    )
    passwords = {row["username"]: row["password"] for row in rows}
    events, errors = [], []
    steps = []

    def record(action):
        command = "SELECT id,title,done,due FROM tasks WHERE id > 12 AND owner=1;"
        out = subprocess.check_output(
            [shutil.which("sqlite3"), "-batch", "-json", db.name, command],
            cwd=db.parent,
            encoding="utf-8",
        )
        result = json.loads(out or "[]")
        steps.append({"网页操作": action, "SQL": command, "sqlite3": result})
        return result

    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--no-proxy-server"])
        page = browser.new_page(viewport={"width": 1360, "height": 862})
        page.set_default_timeout(6500)
        page.on("pageerror", lambda exc: errors.append(type(exc).__name__))

        def response(r):
            if r.url.startswith(URL + "/api/"):
                events.append([r.request.method, r.url.removeprefix(URL), r.status])

        page.on("response", response)
        page.goto(URL, wait_until="networkidle")
        loc = page.locator

        def click(action):
            loc('[data-go="' + action + '"]').first.click()

        def fill(name, val):
            loc('dialog [name="' + name + '"]').fill(str(val))

        def shot(name):
            page.wait_for_timeout(350)
            page.screenshot(path=OUT / (name + ".png"))

        def submit():
            loc("dialog .bottom .primary").click()
            expect(loc("dialog")).not_to_be_visible()

        def login(name):
            click("login")
            fill("username", name)
            fill("password", passwords[name])
            submit()
            expect(loc(".profile")).to_contain_text(name)
            expect(loc(".tile")).to_have_count(8)

        def logout():
            click("profile")
            click("logout")
            expect(loc('[data-go="login"]')).to_be_visible()

        for w in (320, 393, 760, 1024, 1360):
            page.set_viewport_size({"width": w, "height": 862})
            assert page.locator("body").evaluate("el=>el.scrollWidth") <= w
        login("reader")
        loc("#search").fill("小王子")
        expect(loc(".tile")).to_have_count(1)
        loc("#search").fill("")
        click("list")
        click("filter:3")
        expect(loc(".tile")).to_have_count(2)
        click("grid")
        click("filter:0")
        click("book:1")
        fill("page", 93)
        submit()
        expect(loc(".hero p")).to_contain_text("93")
        click("new")
        fill("title", "清晨的图书馆")
        fill("author", "林晓")
        fill("pages", 200)
        submit()
        expect(loc(".tile")).to_have_count(9)
        new_action = loc(".tile").last.get_attribute("data-go")
        n = new_action.split(":")[1]
        click(new_action)
        click("lend:" + n)
        fill("borrower", "阿青")
        fill("due", "2027-06-30")
        submit()
        click("loans")
        expect(loc(".loan")).to_have_count(3)
        shot("05-loans")
        click("return:" + n)
        submit()
        expect(loc(".loan")).to_have_count(2)
        click("home")
        click(new_action)
        click("edit:" + n)
        click("removebook:" + n)
        submit()
        expect(loc(".tile")).to_have_count(8)
        click("tasks")
        assert record("新增前") == []
        click("newtask")
        fill("title", "验收：整理读书笔记")
        submit()
        expect(loc(".taskname").filter(has_text="验收")).to_have_count(1)
        (row,) = record("新增阅读任务")
        assert row["done"] == 0
        tid = str(row["id"])
        click("task:" + tid)
        fill("title", "验收：摘录湖畔描写")
        submit()
        expect(loc(".taskname").filter(has_text="验收")).to_contain_text("摘录湖畔")
        assert record("修改任务名称")[0]["title"] == "验收：摘录湖畔描写"
        click("toggle:" + tid)
        expect(loc(".done .taskname").filter(has_text="验收")).to_be_visible()
        assert record("点击完成")[0]["done"] == 1
        shot("05-tasks")
        click("task:" + tid)
        click("removetask:" + tid)
        submit()
        expect(loc(".taskname").filter(has_text="验收")).to_have_count(0)
        assert record("删除后") == []
        click("stats")
        shot("05-stats")
        click("home")
        click("chat")
        expect(loc('#ask option[value="ollama"]')).to_be_enabled(timeout=9000)
        loc("#ask select").select_option("ollama")
        fill("message", "新增任务 明天整理读书笔记")
        loc("#ask textarea").press("Enter")
        button = loc('button[data-go^="confirm:"]')
        expect(button).to_be_visible(timeout=36000)
        expect(loc(".bot").last).to_contain_text("Ollama")
        button.click()
        expect(button).to_have_count(0)
        expect(loc(".bot").last).to_contain_text("已新增")
        shot("05-chat")
        click("close")
        click("chat")
        loc("#file").set_input_files(ROOT / "examples" / "reading.json")
        fill("message", "导入这份书单")
        loc("#ask textarea").press("Enter")
        expect(button).to_be_visible(timeout=12000)
        expect(loc(".bot").last).to_contain_text("2 项任务")
        shot("05-attachment")
        button.click()
        expect(button).to_have_count(0)
        click("close")
        expect(loc(".tile")).to_have_count(9)
        click("profile")
        loc('dialog [data-go="backup"]').click()
        with page.expect_download() as download:
            click("download")
        backup = db.parent / "backup.json"
        download.value.save_as(backup)
        data = json.loads(backup.read_text("utf-8"))
        assert len(data["books"]) == 9 and len(data["tasks"]) == 7
        loc('dialog input[type="file"]').set_input_files(backup)
        submit()
        expect(loc("#notice")).to_contain_text("跳过")
        expect(loc(".tile")).to_have_count(9)
        click("chat")
        loc("#file").set_input_files(ROOT / "examples" / "tasks.txt")
        fill("message", "提取任务")
        loc("#ask textarea").press("Enter")
        expect(button).to_be_visible(timeout=40000)
        expect(loc(".bot").last).to_contain_text("Ollama")
        expect(loc(".bot").last).to_contain_text("整理三条读书笔记")
        shot("05-extract")
        button.click()
        expect(button).to_have_count(0)
        click("close")
        click("tasks")
        expect(loc(".taskname").filter(has_text="整理三条读书笔记")).to_have_count(1)
        logout()
        login("admin")
        click("profile")
        click("admin")
        shot("05-admin")
        visitor = loc("form.role").filter(has_text="visitor")
        visitor.locator("select").select_option("editor")
        visitor.locator("button").click()
        expect(loc("#notice")).to_contain_text("权限已更新")
        expect(visitor.locator("select")).to_have_value("editor")
        click("close")
        logout()
        click("login")
        click("register")
        fill("username", "verify_reader")
        fill("password", secrets.token_urlsafe(15))
        submit()
        expect(loc(".profile")).to_contain_text("verify_reader")
        expect(loc(".tile")).to_have_count(0)
        logout()
        browser.close()
    assert not errors, errors
    assert all(r[2] == 200 for r in events), [r for r in events if r[2] != 200]
    result = {
        "环境": "Playwright Chromium + Uvicorn + 临时 SQLite + Ollama",
        "页面与数据库": steps,
        "导出后重新导入": {"图书": 9, "任务": 7, "无重复": True},
        "浏览器错误": errors,
        "请求": events,
    }
    (OUT / "05-ui.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("UI PASS", len(events), "requests", len(steps), "SQLite snapshots")


def main():
    os.chdir(ROOT)
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "test.sqlite3"
        env = {**os.environ, "BOOK_DB": str(db), "CLOUD_API_KEY": "", "PYTHONUTF8": "1"}
        subprocess.run(
            [sys.executable, "-m", "app.seed"],
            env=env,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        child = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "8157",
                "--no-access-log",
                "--log-level",
                "warning",
            ],
            env=env,
        )
        try:
            for _ in range(70):
                if child.poll() is not None:
                    raise RuntimeError("临时服务未启动")
                try:
                    with build_opener(ProxyHandler({})).open(
                        URL + "/api/health", timeout=1
                    ) as resp:
                        assert json.load(resp)["service"] == "shiguang"
                    break
                except OSError:
                    time.sleep(0.2)
            else:
                raise TimeoutError("等待临时服务超时")
            check(db)
        finally:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=10)


if __name__ == "__main__":
    main()
