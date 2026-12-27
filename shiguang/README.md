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


3. 读书助手支持自然语言处理任务、进度和借阅。见 [Ollama 实测记录](evidence/03-ollama.json)。`python -m tools.check_chat` 使用临时库和本机真实模型复核。

## 模型接入与命令

在 Ollama 中运行 `ollama pull qwen2.5:1.5b`，启动 Ollama，默认监听回环端口 11434。按需复制 `.env.example` 为 `.env`。云端使用兼容 Chat Completions 的 HTTPS 服务，填写 CLOUD_BASE_URL（含供应商要求的版本路径，程序追加 /chat/completions）、CLOUD_MODEL 和 CLOUD_API_KEY 并重启。密钥只放后端。本次实测包含本地 Ollama 和模拟云端接口，未使用真实云密钥。

`POST /api/chat` 接收 multipart 表单 message、provider 和可选的 file。auto 优先本地 Ollama，rules 仅用规则，ollama 选择本地，cloud 显式选择云端。模型只接收白名单词构成的指令摘要，具体字段及附件由本地解析。模型识别结果与写入动词不符时使用本地规则，响应中 provider 标识实际来源。写操作先预览，调用 `POST /api/chat/confirm` 传入 JSON 的 confirmation，五分钟内一次有效。演示使用单进程，不在进程间共享待确认的操作。

试着依次发送“新增任务 明天整理读书笔记”“查看我的任务”“把任务 #1 改为 复习第二章”“完成任务 #1”“删除任务 #1”。请按返回的实际编号替换 #1。也支持“《小王子》读到第 90 页”“把《小王子》借给小林 14 天”“归还《小王子》”。


4. 完成响应式首页、登录与注册、个人书架、阅读计划、借还登记、阅读统计、模型切换及三种角色的界面。查看 [桌面首页](evidence/04-home.png)、[手机截图](evidence/04-mobile.png) 和 [角色实测](evidence/04-roles.json)。

## 角色与使用

访客可浏览示例，点击右上角注册或登录。会话令牌保存在当前标签页，数据库只存令牌摘要和 Argon2 密码散列。令牌有效期七天，退出时由服务端撤销。用户仅能查询自己的书架，普通读者可编辑，只读用户只能查看和导出。管理员点用户名进入“用户权限”，可变更其他账号角色，变更立即撤销原会话。管理员没有读取他人书架的特权。

在书架点封面可以更新进度、修改笔记、借出或归还图书。“阅读计划”支持独立任务或关联某本书，可按期打卡。“借阅管理”按归还日期排序并标注逾期。“阅读统计”按当前页码和在架数据重算，不保留历史阅读时长。

