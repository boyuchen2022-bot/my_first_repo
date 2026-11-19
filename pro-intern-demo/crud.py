from datetime import datetime

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from models import Todo
from schemas import TodoCreate, TodoUpdate


def create_todo(db: Session, payload: TodoCreate) -> Todo:
    todo = Todo(**payload.model_dump())
    db.add(todo)
    db.commit()
    db.refresh(todo)
    return todo


def get_todo(db: Session, todo_id: int) -> Todo | None:
    return db.get(Todo, todo_id)


def list_todos(
    db: Session,
    *,
    page: int = 1,
    size: int = 10,
    completed: bool | None = None,
    priority: str | None = None,
    q: str | None = None,
) -> tuple[int, list[Todo]]:
    """分页 + 过滤 + 关键字搜索，返回 (总数, 当前页数据)"""
    stmt = select(Todo)

    if completed is not None:
        stmt = stmt.where(Todo.completed.is_(completed))
    if priority is not None:
        stmt = stmt.where(Todo.priority == priority)
    if q:
        keyword = f"%{q}%"
        stmt = stmt.where(
            or_(Todo.title.ilike(keyword), Todo.description.ilike(keyword))
        )

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = list(
        db.scalars(
            stmt.order_by(Todo.completed, Todo.id.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
    )
    return total, items


def update_todo(db: Session, todo: Todo, payload: TodoUpdate) -> Todo:
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        setattr(todo, field, value)
    db.commit()
    db.refresh(todo)
    return todo


def delete_todo(db: Session, todo: Todo) -> None:
    db.delete(todo)
    db.commit()


def delete_todos_by_ids(db: Session, ids: list[int]) -> int:
    """按 id 批量删除，返回实际删除条数"""
    if not ids:
        return 0
    todos = list(db.scalars(select(Todo).where(Todo.id.in_(ids))))
    for todo in todos:
        db.delete(todo)
    db.commit()
    return len(todos)


def list_todos_by_ids(db: Session, ids: list[int]) -> list[Todo]:
    if not ids:
        return []
    return list(db.scalars(select(Todo).where(Todo.id.in_(ids)).order_by(Todo.id)))


def list_pending(db: Session, limit: int = 50) -> list[Todo]:
    """未完成待办，按 高 → 普通 → 低 排序，同优先级按 id 倒序"""
    priority_rank = case(
        (Todo.priority == "high", 0),
        (Todo.priority == "normal", 1),
        else_=2,
    )
    return list(
        db.scalars(
            select(Todo)
            .where(Todo.completed.is_(False))
            .order_by(priority_rank, Todo.id.desc())
            .limit(limit)
        )
    )


def list_completed(db: Session, limit: int = 200) -> list[Todo]:
    return list(
        db.scalars(
            select(Todo)
            .where(Todo.completed.is_(True))
            .order_by(Todo.updated_at)
            .limit(limit)
        )
    )


def list_old_completed(db: Session, cutoff: datetime) -> list[Todo]:
    """已完成且最后更新时间早于 cutoff 的待办"""
    return list(
        db.scalars(
            select(Todo)
            .where(Todo.completed.is_(True), Todo.updated_at < cutoff)
            .order_by(Todo.updated_at)
        )
    )


def find_todos(
    db: Session,
    keyword: str,
    *,
    completed: bool | None = None,
    limit: int = 10,
) -> list[Todo]:
    """按标题/描述模糊匹配"""
    stmt = select(Todo)
    if keyword:
        like = f"%{keyword}%"
        stmt = stmt.where(or_(Todo.title.ilike(like), Todo.description.ilike(like)))
    if completed is not None:
        stmt = stmt.where(Todo.completed.is_(completed))
    return list(db.scalars(stmt.order_by(Todo.id.desc()).limit(limit)))


def find_todos_filtered(
    db: Session,
    *,
    keyword: str | None = None,
    completed: bool | None = None,
    priority: str | None = None,
    limit: int = 20,
) -> list[Todo]:
    """按关键字 + 完成状态 + 优先级组合筛选"""
    stmt = select(Todo)
    if keyword:
        like = f"%{keyword}%"
        stmt = stmt.where(or_(Todo.title.ilike(like), Todo.description.ilike(like)))
    if completed is not None:
        stmt = stmt.where(Todo.completed.is_(completed))
    if priority:
        stmt = stmt.where(Todo.priority == priority)
    return list(db.scalars(stmt.order_by(Todo.id.desc()).limit(limit)))


def delete_completed(db: Session) -> int:
    """删除所有已完成的待办，返回删除条数"""
    todos = list(db.scalars(select(Todo).where(Todo.completed.is_(True))))
    for todo in todos:
        db.delete(todo)
    db.commit()
    return len(todos)


def get_stats(db: Session) -> dict:
    total = db.scalar(select(func.count()).select_from(Todo)) or 0
    completed = db.scalar(
        select(func.count()).select_from(Todo).where(Todo.completed.is_(True))
    ) or 0
    rows = db.execute(
        select(Todo.priority, func.count()).group_by(Todo.priority)
    ).all()

    return {
        "total": total,
        "completed": completed,
        "pending": total - completed,
        "by_priority": {priority: count for priority, count in rows},
    }
