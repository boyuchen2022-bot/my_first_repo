from sqlalchemy import func, select
from sqlalchemy.orm import Session

from models import Todo

SAMPLE_TODOS = [
    {"title": "学习 FastAPI 的路由与依赖注入", "priority": "high"},
    {"title": "把待办事项存进 SQLite 数据库", "priority": "normal"},
    {"title": "写一个页面展示接口数据", "priority": "normal"},
    {"title": "给接口补上分页与搜索", "priority": "low", "completed": True},
]


def seed_if_empty(db: Session) -> None:
    """表为空时写入几条示例数据，方便打开页面就能看到内容"""
    count = db.scalar(select(func.count()).select_from(Todo)) or 0
    if count > 0:
        return

    db.add_all(Todo(**item) for item in SAMPLE_TODOS)
    db.commit()
