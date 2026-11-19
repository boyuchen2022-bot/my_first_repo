from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

import assistant
from database import get_db
from schemas import (
    ChatCancel,
    ChatConfirm,
    ChatRequest,
    ChatResponse,
    ExecutionLogList,
)

router = APIRouter(prefix="/api/chat", tags=["自然语言助手"])


@router.post(
    "",
    response_model=ChatResponse,
    summary="自然语言对话：查询直接回答，修改返回待确认动作",
)
def chat(payload: ChatRequest, db: Session = Depends(get_db)):
    return assistant.handle_message(db, payload.session_id, payload.message)


@router.post("/confirm", response_model=ChatResponse, summary="确认并执行待确认动作")
def confirm(payload: ChatConfirm, db: Session = Depends(get_db)):
    return assistant.confirm_action(
        db, payload.session_id, payload.action_id, payload.selected_ids
    )


@router.post("/cancel", response_model=ChatResponse, summary="取消待确认动作")
def cancel(payload: ChatCancel, db: Session = Depends(get_db)):
    return assistant.cancel_action(db, payload.session_id, payload.action_id)


@router.get("/logs", response_model=ExecutionLogList, summary="执行记录列表")
def logs(
    session_id: str | None = Query(None, max_length=64, description="按会话过滤"),
    limit: int = Query(30, ge=1, le=100, description="最多返回条数"),
    db: Session = Depends(get_db),
):
    total, items = assistant.list_logs(db, session_id=session_id, limit=limit)
    return {"total": total, "items": items}
