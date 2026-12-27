# [拾光书架 · 阅读计划与借阅管理](shiguang/README.md)

本次实习项目位于 [shiguang](shiguang) 目录，原有 [pro-intern-demo](pro-intern-demo) 示例和提交记录已保留。

[运行中的书架](https://anbpgurirppklxx3c5rhaelx3a.srv.us/) · [项目说明](shiguang/README.md) · [验收证据](shiguang/evidence) · [单元测试](shiguang/tests)

---

# FastAPI 待办事项 Demo
一个基于FastAPI + SQLite 的轻量待办管理系统，实现完整CRUD接口。

## ✨ 功能
- 新增待办事项
- 查询全部待办，支持按【状态】筛选
- 修改待办标题、详情、状态、优先级
- 删除待办
- 自动生成交互式接口文档/docs
- 数据持久化 SQLite 本地数据库

## 🛠 技术栈
- Python 3.10+
- FastAPI Web框架
- SQLAlchemy ORM
- SQLite（轻量本地数据库，无需额外安装）
- Jinja2前端模板渲染
- Fetch 异步请求，无刷新页面
- Uvicorn ASGI服务

## 简介

本项目是基于FastAPI的待办事项管理系统，使用SQLite实现数据持久化，完成待办的增删改查与状态筛选，配套前端页面与交互式接口文档，用于Web后端开发练习。


## 环境要求
- Python 3.10 及以上版本
- 推荐使用虚拟环境隔离项目依赖


## 目录结构

```
fastapi-todo/
├── database.py    # 数据库连接
├── schemas.py      # 数据校验模型
├── crud.py         # 数据库增删改查逻辑
├── main.py         # 项目入口、路由接口
├── requirements.txt # 依赖清单
├── .gitignore      # git忽略文件
└── README.md       # 项目说明

```
## 快速开始

```
#1.运行步骤
- 新建项目文件夹，把所有文件放进去
- 打开终端，进入项目目录
```bash
# 创建虚拟环境
python -m venv venv

#2.Windows激活
venv\Scripts\activate

#3.安装依赖
pip install -r requirements.txt

#4.启动服务
uvicorn main:app --reload
```


访问地址
- 前端页面：http://127.0.0.1:8000
- 接口文档：http://127.0.0.1:8000/docs

## 接口说明


| 请求方式 | 接口路由 | 说明 |
|--|--|--| 
| GET | /todo/ | 查询待办列表，支持状态筛选 |
|GET  |/todo/{todo_id}|根据id查询单条待办  |
|POST  | /todo/ | 新增待办 |
|PUT  |/todo/{todo_id}  |修改待办  |
| DELETE | /todo/{todo_id} | 删除待办 |



