# 拾光书架

个人阅读计划与借阅管理项目。用书籍、阅读待办和借还日期管理自己的小书架。与仓库原有示例相互独立。

## 启动

进入 shiguang 目录。使用 Python 3.11 和 Windows PowerShell 运行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8156
```

打开[本机入口](http://127.0.0.1:8156/)或[交互文档](http://127.0.0.1:8156/docs)。本地 API 与静态前端共用一个端口，配置模板为 `.env.example`。

## 技术和目录

- `app/` 包含 FastAPI、Uvicorn 和 Python 业务模块。
- `app/static/` 存放原生 HTML、CSS、JavaScript 与插画。
- `tests/` 放置 pytest 测试，`evidence/` 存放脱敏验收材料。
- `tools/` 管理启动和公网演示，`examples/` 提供书单样例。
- `data/` 保存本机运行数据，不进入 Git。

## 阶段记录

1. 初始化独立项目，提供 Web 首页与 [健康检查](evidence/01-health.json)。

