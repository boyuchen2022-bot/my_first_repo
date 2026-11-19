from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class Todo(Base):
    """待办事项表"""

    __tablename__ = "todos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    title: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, default=None)
    priority: Mapped[str] = mapped_column(String(10), default="normal", nullable=False)
    completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ExecutionLog(Base):
    """自然语言助手的执行记录：一次对话 / 一次确认对应一条"""

    __tablename__ = "execution_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    user_message: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[str] = mapped_column(String(40), nullable=False)
    summary: Mapped[str] = mapped_column(String(255), nullable=False)
    # pending=等待用户确认，success=已执行，cancelled=用户取消，failed=执行失败
    status: Mapped[str] = mapped_column(
        String(20), default="success", nullable=False
    )
    # 步骤列表：[{kind, title, detail}]，kind 为 api / parse / sql / logic / confirm / cancel
    steps: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    # 记录创建时间用 Python 本地时间，避免 SQLite CURRENT_TIMESTAMP 的 UTC 偏移
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.now, nullable=False
    )
