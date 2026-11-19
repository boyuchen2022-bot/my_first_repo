from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

# SQLite 数据库文件，放在项目根目录
DATABASE_URL = "sqlite:///./app.db"

# check_same_thread=False 是 SQLite 在多线程（FastAPI 线程池）下的必要设置
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    """所有 ORM 模型的基类"""


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖：每个请求拿一个会话，结束后自动关闭"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
