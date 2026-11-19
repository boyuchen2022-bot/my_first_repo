from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Priority = Literal["low", "normal", "high"]


class TodoBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=100, description="标题")
    description: str | None = Field(default=None, max_length=2000, description="描述")
    priority: Priority = Field(default="normal", description="优先级")


class TodoCreate(TodoBase):
    """创建待办时的请求体"""


class TodoUpdate(BaseModel):
    """更新待办时的请求体，所有字段可选（部分更新）"""

    title: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    priority: Priority | None = None
    completed: bool | None = None


class TodoOut(TodoBase):
    """返回给前端的待办结构"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    completed: bool
    created_at: datetime
    updated_at: datetime


class TodoList(BaseModel):
    total: int
    items: list[TodoOut]


class Stats(BaseModel):
    total: int
    completed: int
    pending: int
    by_priority: dict[str, int]


# ---------- 自然语言助手 ----------

ChatType = Literal["answer", "clarify", "confirm"]


class ChatRequest(BaseModel):
    """一句自然语言指令"""

    session_id: str = Field(..., min_length=1, max_length=64)
    message: str = Field(..., min_length=1, max_length=500)


class ChatItem(BaseModel):
    """确认框里展示的一条数据"""

    id: int = 0
    title: str
    meta: str | None = None
    checked: bool = True


class ChatAction(BaseModel):
    """需要用户确认的动作（不包含内部执行参数）"""

    action_id: str
    kind: str
    title: str
    hint: str | None = None
    confirm_text: str = "确认"
    items: list[ChatItem] = Field(default_factory=list)


class ChatResponse(BaseModel):
    # answer=直接回答，clarify=需要追问，confirm=等待用户确认
    type: ChatType
    reply: str
    action: ChatAction | None = None
    log_id: int | None = None


class ChatConfirm(BaseModel):
    session_id: str
    action_id: str
    selected_ids: list[int] = Field(default_factory=list)


class ChatCancel(BaseModel):
    session_id: str
    action_id: str | None = None


class LogStep(BaseModel):
    kind: str
    title: str
    detail: str


class ExecutionLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: str
    user_message: str
    intent: str
    summary: str
    status: str
    steps: list[LogStep]
    created_at: datetime


class ExecutionLogList(BaseModel):
    total: int
    items: list[ExecutionLogOut]
