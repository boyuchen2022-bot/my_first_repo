"""可选的 Git 更新与重启工具。在自己信任的 Windows 部署副本运行。"""

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = "https://atomgit.com/gcw_OPUDHyO5/my_first_repo.git"


def run(*args, output=False):
    result = subprocess.run(
        args,
        cwd=ROOT,
        capture_output=output,
        check=True,
        encoding="utf8" if output else None,
    )
    return result.stdout.strip() if output else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public", action="store_true", help="更新后开启公网演示")
    parser.add_argument(
        "--check", action="store_true", help="只验证工作树与本地测试，不拉取或重启"
    )
    args = parser.parse_args()
    if run("git", "branch", "--show-current", output=True) != "main":
        raise SystemExit("仅接受 main 分支")
    if run("git", "remote", "get-url", "origin", output=True) != TARGET:
        raise SystemExit("仅接受目标仓库")
    if not args.check:
        if run("git", "status", "--porcelain", output=True):
            raise SystemExit("工作树有未提交的文件，取消更新")
        run("git", "pull", "--ff-only", "origin", "main")
    run(sys.executable, "-m", "pytest", "-q")
    if args.check:
        return
    service = [sys.executable, "-X", "utf8", "tools/serve.py"]
    run(*service, "stop")
    run(*service, "start", *(["--public"] if args.public else []))


if __name__ == "__main__":
    main()
