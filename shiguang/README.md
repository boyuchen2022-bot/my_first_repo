# 拾光书架

用阅读待办管理自己的书架。记录页码、笔记和借阅期限，用读书助手修改任务、提取附件中的待办，支持多角色账号与个人数据备份。

![拾光书架桌面首页](evidence/04-home.png)

## 启动

进入 shiguang 目录。使用 Python 3.11 和 Windows PowerShell 运行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m app.seed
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

`POST /api/chat` 接收 multipart 表单 message、provider 和可选的 file。auto 优先本地 Ollama，rules 仅用规则，ollama 选择本地，cloud 显式选择云端。普通指令只发送白名单词构成的摘要，具体字段与书单由本地解析。只有显式调用 TXT 待办提取时，才把附件原文交给本机的 Ollama。模型识别结果与写入动词不符时使用本地规则，响应中 provider 标识实际来源。写操作先预览，调用 `POST /api/chat/confirm` 传入 JSON 的 confirmation，五分钟内一次有效。演示使用单进程，不在进程间共享待确认的操作。

试着依次发送“新增任务 明天整理读书笔记”“查看我的任务”“把任务 #1 改为 复习第二章”“完成任务 #1”“删除任务 #1”。请按返回的实际编号替换 #1。也支持“《小王子》读到第 90 页”“把《小王子》借给小林 14 天”“归还《小王子》”。


4. 完成响应式首页、登录与注册、个人书架、阅读计划、借还登记、阅读统计、模型切换及三种角色的界面。查看 [桌面首页](evidence/04-home.png)、[手机截图](evidence/04-mobile.png) 和 [角色实测](evidence/04-roles.json)。

## 角色与使用

访客可浏览示例，点击右上角注册或登录。会话令牌保存在当前标签页，数据库只存令牌摘要和 Argon2 密码散列。令牌有效期七天，退出时由服务端撤销。用户仅能查询自己的书架，普通读者可编辑，只读用户只能查看和导出。管理员点用户名进入“用户权限”，可变更其他账号角色，变更立即撤销原会话。管理员没有读取他人书架的特权。

在书架点封面可以更新进度、修改笔记、借出或归还图书。“阅读计划”支持独立任务或关联某本书，可按期打卡。“借阅管理”按归还日期排序并标注逾期。“阅读统计”按当前页码和在架数据重算，不保留历史阅读时长。


5. 打通聊天附件、任务提取、备份恢复和批量导入。详见 [网页与数据库对照](evidence/05-ui.json)、[导入证据](evidence/05-import.json) 和 [本机模型提取](evidence/05-extract.json)。

## 导入、导出和附件

- 登录后点用户名或页脚的“导入与导出”。导出 JSON 包含书籍和关联任务。导入会校验全文件，再合并到当前账号。重复记录跳过，关联编号按新账号重建，格式错误整体拒绝。直接导入限 16 MB。
- 在读书助手点回形针，上传 [CSV](examples/books.csv)、[TXT 书单](examples/books.txt) 或 [JSON](examples/reading.json)。发送“仅分析”查看汇总，发送“导入这份书单”先看预览再确认。普通聊天附件限 1 MB 和 500 条，全部使用 UTF-8。
- 要从会议记录提取待办，选择自动或 Ollama，上传 [TXT 纪要](examples/tasks.txt)，输入“提取任务”。本机模型挑选行号，服务端根据原文明确列出的待办、计划、已完成或已取消标记校验结果，只允许原文中的行成为待办。请人工核对后确认，特别注意模型可能遗漏或误选。限 8 KB、2000 字、30 行，每行不超过 160 字。
- 普通 TXT 书单每行填写 `书名 | 作者 | 总页数 | 分类`，后三项可省略。CSV 支持 `书名,作者,总页数,分类,已读页数` 等列。备份包含个人笔记与借阅人，请妥善保管。

## 复核

在已安装开发依赖的环境运行 `python -m pytest -q` 和 `python -m ruff check app tests tools`。单元测试使用临时数据库。浏览器复核另需 `python -m pip install playwright==1.52.0`、`python -m playwright install chromium`、SQLite CLI 和本机 Ollama。在端口 8157 空闲时运行 `python -m tools.check_ui`，会用隔离的临时库重建界面证据。`python -m tools.check_extract` 可独立验证附件提取。

| 场景 | 证据 |
|---|---|
| 阅读计划与借阅 | [完成任务](evidence/05-tasks.png) · [借出](evidence/05-loans.png) · [阅读统计](evidence/05-stats.png) |
| 助手与数据 | [确认写入](evidence/05-chat.png) · [附件预览](evidence/05-attachment.png) · [纪要提取](evidence/05-extract.png) |
| 权限 | [用户角色](evidence/05-admin.png) · [越权拦截](evidence/04-roles.json) |



6. 已在 Windows 本机运行并通过独立的 SSH 反向隧道提供 [HTTPS 公网演示](https://anbpgurirppklxx3c5rhaelx3a.srv.us/)。可查看 [连通性与资源比对](evidence/06-live.json)、[公网账号和写操作](evidence/06-public-actions.json) 以及 [测试结果](evidence/06-tests.txt)。

## 部署与恢复

本次选择本地电脑和内网穿透。Windows 运行 Python 3.11。服务监听 127.0.0.1:8156，前端同源请求 API，SQLite 默认文件为 data/shelf.sqlite3。只有静态目录向外提供文件。Ollama 仅供后端访问，不转发 11434 端口。

1. 第一次安装可以双击 `首次安装.cmd`。使用虚拟环境安装开发依赖，生成演示账号后启动本机托管器。若已在前台手动运行 Uvicorn，先结束前台进程，避免占用同一端口。
2. 使用 `启动本地.cmd` 或 `启动公网.cmd` 启动后台托管器。公网模式需要 Windows OpenSSH 客户端和到 srv.us 的 SSH 连接。双击 `查看状态.cmd` 获取已验证的地址，`停止服务.cmd` 仅停止本项目托管的服务和隧道。若要从公网切回本地，先停止再启动本地。
3. 命令行方式为 `python tools/serve.py start --public`、`python tools/serve.py status` 和 `python tools/serve.py stop`。托管器检查服务与数据库，断开后重试。专用 SSH 密钥位于本机 `%LOCALAPPDATA%\FastAPIDemos\shiguang`，请勿外传或放入仓库。更换主机或密钥，地址可能变化，请以 `data/public_url.txt` 和状态命令为准。
4. 运行 `python tools/verify_live.py` 会复核公网健康检查、首页、静态文件、示例和未登录接口，并写入本轮结果。脚本不使用代理，仅记录网络出口的地区代码。一次 CN 验证不能保证所有运营商和时间段都可访问。核验公网增删改查时，使用随机的临时读者账号，结束后移除了该账号。
5. 部署副本可在已信任的 main 分支执行 `python -m tools.deploy --public`，只快进拉取，测试通过后重启。`python -m tools.deploy --check` 只跑本机检查。未设置无人值守的 Git 回调。更新依赖需单独安装。演示库、环境文件及密码均不在版本控制中，迁移前请备份。
6. 免费转发依赖电脑开机、网络、托管器及转发服务可用，重启电脑后要重新启动公网。仅用于短期课堂演示。不要复用真实密码或上传敏感笔记。断网时仍可在主机上打开本机入口使用本地数据和可用的本机模型。

