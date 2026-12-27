"""核验拾光书架在本机当前出口下的公网访问。只发出匿名 GET 请求。"""

import http.client
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

if __package__:
    from .serve import LOCAL, PUBLIC, ROOT, URL, fetch
else:
    from serve import LOCAL, PUBLIC, ROOT, URL, fetch

EVIDENCE = ROOT / "evidence" / "06-live.json"
NETWORK_ERRORS = (OSError, ValueError, http.client.HTTPException)


def region():
    """只提取出口国家或地区码，丢弃原始响应中的 IP 等信息。"""
    for source in ("https://www.cloudflare.com", "https://speed.cloudflare.com"):
        try:
            status, body = fetch(source, "/cdn-cgi/trace", timeout=8, maximum=4096)
        except NETWORK_ERRORS:
            continue
        code = re.search(rb"(?m)^loc=([A-Z]{2})\r?$", body)
        if status == 200 and code:
            return code[1].decode("ascii")
    return "unknown"


def verify(base, report):
    checks = report["checks"]

    def call(path, expected=200, compare=False):
        check = {"expected": expected}
        checks["GET " + path] = check
        for attempt in range(1, 4):
            started = time.monotonic()
            try:
                status, data = fetch(base, path, timeout=16)
            except NETWORK_ERRORS:
                if attempt == 3:
                    raise
            else:
                if status not in (502, 503, 504) or attempt == 3:
                    break
            time.sleep(1)
        check.update(
            status=status,
            seconds=round(time.monotonic() - started, 3),
            attempts=attempt,
        )
        if status != expected:
            raise ValueError("状态码与预期不符")
        if compare:
            local_status, local = fetch(LOCAL, path, timeout=4)
            check["same_as_local"] = (
                status == local_status and bool(local) and data == local
            )
            if not check["same_as_local"]:
                raise ValueError("与本机内容不一致")
        return data

    health = json.loads(call("/api/health"))
    if health != {"service": "shiguang", "status": "ok", "database": "ok"}:
        raise ValueError("健康检查不符合预期")
    report["health"] = health
    home = call("/", compare=True).decode("utf-8")
    if "拾光书架" not in home:
        raise ValueError("首页标识不一致")

    sample = json.loads(call("/api/showcase"))
    books, tasks = sample["books"], sample["tasks"]
    if (
        len(books) != 8
        or len(tasks) != 4
        or [b["cover"] for b in books] != list(range(1, 9))
    ):
        raise ValueError("样例书架内容不全")
    report["showcase"] = {"books": len(books), "tasks": len(tasks)}
    for path in ("/api/auth/me", "/api/state", "/api/admin/users"):
        call(path, expected=401)

    # 首页直接引用的资源，以及由脚本按书目动态加载的图像。
    files = set(re.findall(r"""(?:src|href)=["'](/static/[\w./-]+)["']""", home))
    files.update(f"/static/cover{i}.svg" for i in range(1, 9))
    files.update(
        {
            "/static/reading.svg",
            "/static/mark.svg",
            "/static/app.js",
            "/static/style.css",
        }
    )
    for path in sorted(files):
        call(path, compare=True)
    report["verified_static_files"] = len(files)


def main():
    try:
        base = URL.read_text("utf-8").strip()
    except OSError:
        raise SystemExit("未找到公网地址，请检查托管器状态。") from None
    if not PUBLIC.fullmatch(base):
        raise SystemExit("公网地址格式无效，请检查托管器状态。")
    report = {
        "time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "site": base,
        "proxies": False,
        "TLS_verify": True,
        "redirects": False,
        "method": "匿名 HTTPS 直连，首页及静态资源逐字节比对。地区为运行核验脚本时的网络出口。耗时为最后一次请求的秒数。",
        "checks": {},
    }
    with ThreadPoolExecutor(max_workers=1) as worker:
        location = worker.submit(region)
        try:
            verify(base, report)
            report["public_checks_passed"] = True
        except (*NETWORK_ERRORS, KeyError, TypeError, IndexError) as exc:
            # 记录失败步骤及异常种类，不保存 HTTP 响应、异常原文或本机地址。
            report["public_checks_passed"] = False
            report["failed_check"] = next(reversed(report["checks"]), "准备请求")
            report["error_type"] = type(exc).__name__
        report["region_from_trace"] = location.result()
    report["cn_verified"] = (
        report["region_from_trace"] == "CN" and report["public_checks_passed"]
    )
    EVIDENCE.parent.mkdir(exist_ok=True)
    EVIDENCE.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("出口地区", report["region_from_trace"], "记录已写入 evidence/06-live.json")
    if not report["public_checks_passed"]:
        raise SystemExit("公网检查失败，请查看记录中的失败步骤。")
    if not report["cn_verified"]:
        raise SystemExit("公网检查通过，本次出口未确认为 CN。")
    print("本次 CN 出口直连验证通过。")


if __name__ == "__main__":
    main()
