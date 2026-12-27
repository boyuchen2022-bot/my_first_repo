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


2. 已接入 SQLite，支持书籍与任务增删改查。运行 `python -m tools.check_db`，对照 [HTTP 响应和 sqlite3 命令行查询](evidence/02-sqlite.json)。需要本机 PATH 有 sqlite3 可执行文件。测试使用临时文件，和演示库隔离。

## 数据和账号

运行 `python -m app.seed` 为新库初始化三组随机密码，密保文件为数据库同目录的 `accounts.txt`，重复运行不会重置。`reader` 为读者，`visitor` 为只读用户，`admin` 为管理员。请勿上传账号文件。也可自行注册空书架。启动时自动创建 users、sessions、books 和 tasks 表。私有数据接口从请求头 `Authorization: Bearer <token>` 获取当前身份，按所有者筛选书籍和任务。删除书时会保留原任务并移除关联。

- `POST /api/auth/register` 和 `POST /api/auth/login` 接收 username、password。
- `GET /api/state` 查看当前书架。`/api/books`、`/api/tasks` 可用 POST 创建，路径后加 /{id} 用 PATCH 更新或 DELETE 删除。
- `GET /api/showcase` 只返回虚构示例。日期按北京时间计算。进度不允许超过总页数。

