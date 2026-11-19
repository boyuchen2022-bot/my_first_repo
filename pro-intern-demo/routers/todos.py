from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

import crud
from database import get_db
from schemas import Priority, Stats, TodoCreate, TodoList, TodoOut, TodoUpdate

router = APIRouter(prefix="/api/todos", tags=["待办事项"])


@router.get("", response_model=TodoList, summary="分页查询待办")
def read_todos(
    page: int = Query(1, ge=1, description="页码，从 1 开始"),
    size: int = Query(10, ge=1, le=100, description="每页数量"),
    completed: bool | None = Query(None, description="是否完成，不传表示全部"),
    priority: Priority | None = Query(None, description="按优先级过滤"),
    q: str | None = Query(None, max_length=50, description="标题/描述关键字"),
    db: Session = Depends(get_db),
):
    total, items = crud.list_todos(
        db, page=page, size=size, completed=completed, priority=priority, q=q
    )
    return {"total": total, "items": items}


@router.get("/stats", response_model=Stats, summary="统计信息")
def read_stats(db: Session = Depends(get_db)):
    return crud.get_stats(db)


# 注意：这个静态路由必须放在 /{todo_id} 之前，否则 "completed" 会被当成 id
@router.delete("/completed", summary="清除已完成的待办")
def clear_completed(db: Session = Depends(get_db)):
    return {"deleted": crud.delete_completed(db)}


@router.get("/{todo_id}", response_model=TodoOut, summary="获取单条待办")
def read_todo(todo_id: int, db: Session = Depends(get_db)):
    todo = crud.get_todo(db, todo_id)
    if todo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="待办不存在")
    return todo


@router.post(
    "",
    response_model=TodoOut,
    status_code=status.HTTP_201_CREATED,
    summary="创建待办",
)
def create_todo(payload: TodoCreate, db: Session = Depends(get_db)):
    return crud.create_todo(db, payload)


@router.put("/{todo_id}", response_model=TodoOut, summary="更新待办")
def update_todo(
    todo_id: int, payload: TodoUpdate, db: Session = Depends(get_db)
):
    todo = crud.get_todo(db, todo_id)
    if todo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="待办不存在")
    return crud.update_todo(db, todo, payload)


@router.patch("/{todo_id}/toggle", response_model=TodoOut, summary="切换完成状态")
def toggle_todo(todo_id: int, db: Session = Depends(get_db)):
    todo = crud.get_todo(db, todo_id)
    if todo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="待办不存在")
    return crud.update_todo(db, todo, TodoUpdate(completed=not todo.completed))


@router.delete(
    "/{todo_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除待办"
)
def delete_todo(todo_id: int, db: Session = Depends(get_db)):
    todo = crud.get_todo(db, todo_id)
    if todo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="待办不存在")
    crud.delete_todo(db, todo)
