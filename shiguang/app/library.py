"""个人书架、外借记录、阅读任务和批量导入。"""

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from . import core

router = APIRouter(prefix="/api", tags=["书架与阅读任务"])
_CHINA = timezone(timedelta(hours=8))
_MAX_ID = 2**63 - 1
ItemId = Annotated[int, Path(ge=1, le=_MAX_ID)]
Writer = Annotated[dict, Depends(core.writer)]
_BOOK = "title, author, category, cover, pages, page, note, borrower, due, target"
_TASK = "title, done, due, book_id"


def today() -> date:
    return datetime.now(_CHINA).date()


def init():
    with core.connect() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS books (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title TEXT COLLATE NOCASE NOT NULL,
                author TEXT COLLATE NOCASE NOT NULL,
                category TEXT NOT NULL,
                cover INTEGER NOT NULL CHECK(cover BETWEEN 1 AND 8),
                pages INTEGER NOT NULL CHECK(pages BETWEEN 1 AND 100000),
                page INTEGER NOT NULL CHECK(page BETWEEN 0 AND pages),
                note TEXT NOT NULL,
                borrower TEXT NOT NULL,
                due TEXT CHECK(due IS NULL OR borrower != ''),
                target TEXT,
                UNIQUE(owner, title, author)
            );
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                done INTEGER NOT NULL CHECK(done IN (0, 1)),
                due TEXT,
                book_id INTEGER REFERENCES books(id) ON DELETE SET NULL
            );
            CREATE INDEX IF NOT EXISTS tasks_owner ON tasks(owner, id);
            CREATE INDEX IF NOT EXISTS tasks_book ON tasks(book_id);
        """)


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    due: str | None = None

    @field_validator("due", "target", check_fields=False)
    @classmethod
    def check_date(cls, value):
        if value is not None:
            try:
                if date.fromisoformat(value).isoformat() != value:
                    raise ValueError
            except ValueError:
                raise ValueError("请填写有效日期，格式为 YYYY-MM-DD") from None
        return value


class BookIn(_Input):
    title: str = Field(min_length=1, max_length=120)
    author: str = Field(default="", max_length=80)
    category: str = Field(default="未分类", max_length=32)
    cover: int = Field(default=1, ge=1, le=8)
    pages: int = Field(default=1, ge=1, le=100000)
    page: int = Field(default=0, ge=0, le=100000)
    note: str = Field(default="", max_length=4000)
    borrower: str = Field(default="", max_length=64)
    target: str | None = None

    @model_validator(mode="after")
    def check_book(self):
        if self.page > self.pages:
            raise ValueError("已读页数不能超过总页数")
        if self.due and not self.borrower:
            raise ValueError("填写归还日期时需要填写借阅人")
        return self


class TaskIn(_Input):
    title: str = Field(min_length=1, max_length=160)
    done: bool = False
    book_id: int | None = Field(default=None, ge=1, le=_MAX_ID)


def _validate(model, data: dict) -> dict:
    try:
        return model.model_validate(data).model_dump()
    except ValidationError as exc:
        error = exc.errors(include_input=False)[0]
        if error["type"] == "value_error":
            message = str(error["ctx"]["error"])
        else:
            field = ".".join(map(str, error["loc"]))
            message = f"字段 {field} 缺失或格式不正确"
        raise HTTPException(422, message) from None


@contextmanager
def _write(user: dict):
    """先获取写锁再检查当前角色，避免并发改权或更新造成数据不一致。"""
    core.writer(user)
    with core.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute(
            "SELECT 1 FROM users WHERE id = ? AND role IN ('admin', 'editor')",
            (user["id"],),
        ).fetchone():
            raise HTTPException(403, "此账号没有写入权限")
        try:
            yield db
        except sqlite3.IntegrityError as exc:
            if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE:
                raise HTTPException(409, "此书名与作者的书籍已在书架中") from None
            raise


def _book(db, owner, book_id):
    row = db.execute(
        f"SELECT id, {_BOOK} FROM books WHERE owner = ? AND id = ?", (owner, book_id)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "找不到这本书")
    return dict(row)


def _task(db, owner, task_id):
    row = db.execute(
        f"SELECT id, {_TASK} FROM tasks WHERE owner = ? AND id = ?", (owner, task_id)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "找不到这项任务")
    return {**row, "done": bool(row["done"])}


def _insert_book(db, owner, book: dict) -> dict:
    cursor = db.execute(
        f"""
        INSERT INTO books(owner, {_BOOK}) VALUES (
            :owner, :title, :author, :category, :cover, :pages, :page,
            :note, :borrower, :due, :target
        )
    """,
        {**book, "owner": owner},
    )
    return {"id": cursor.lastrowid, **book}


def _insert_task(db, owner, task: dict) -> dict:
    if task["book_id"] is not None:
        _book(db, owner, task["book_id"])
    cursor = db.execute(
        f"""
        INSERT INTO tasks(owner, {_TASK}) VALUES (:owner, :title, :done, :due, :book_id)
    """,
        {**task, "owner": owner},
    )
    return {"id": cursor.lastrowid, **task}


@router.get("/state")
def list_state(user: Annotated[dict, Depends(core.current)]):
    with core.connect() as db:
        db.execute("BEGIN")
        books = db.execute(
            f"SELECT id, {_BOOK} FROM books WHERE owner = ? ORDER BY id", (user["id"],)
        ).fetchall()
        tasks = db.execute(
            f"SELECT id, {_TASK} FROM tasks WHERE owner = ? ORDER BY id", (user["id"],)
        ).fetchall()
    return {
        "books": [dict(row) for row in books],
        "tasks": [{**row, "done": bool(row["done"])} for row in tasks],
        "today": today().isoformat(),
    }


@router.post("/books")
def _add_book(data: BookIn, user: Writer):
    return create_book(user, data.model_dump())


def create_book(user: dict, data: dict):
    with _write(user) as db:
        return _insert_book(db, user["id"], _validate(BookIn, data))


@router.patch("/books/{book_id}")
def patch_book(user: Writer, book_id: ItemId, data: dict):
    with _write(user) as db:
        old = _book(db, user["id"], book_id)
        del old["id"]
        book = _validate(BookIn, {**old, **data})
        db.execute(
            """
            UPDATE books SET title = :title, author = :author, category = :category,
                cover = :cover, pages = :pages, page = :page, note = :note,
                borrower = :borrower, due = :due, target = :target
            WHERE owner = :owner AND id = :id
        """,
            {**book, "owner": user["id"], "id": book_id},
        )
        return {"id": book_id, **book}


@router.delete("/books/{book_id}")
def delete_book(user: Writer, book_id: ItemId):
    with _write(user) as db:
        cursor = db.execute(
            "DELETE FROM books WHERE owner = ? AND id = ?", (user["id"], book_id)
        )
        if not cursor.rowcount:
            raise HTTPException(404, "找不到这本书")
    return {"ok": True}


@router.post("/tasks")
def _add_task(data: TaskIn, user: Writer):
    return create_task(user, data.model_dump())


def create_task(user: dict, data: dict):
    with _write(user) as db:
        return _insert_task(db, user["id"], _validate(TaskIn, data))


@router.patch("/tasks/{task_id}")
def patch_task(user: Writer, task_id: ItemId, data: dict):
    with _write(user) as db:
        old = _task(db, user["id"], task_id)
        del old["id"]
        task = _validate(TaskIn, {**old, **data})
        if task["book_id"] is not None:
            _book(db, user["id"], task["book_id"])
        db.execute(
            """
            UPDATE tasks SET title = :title, done = :done, due = :due, book_id = :book_id
            WHERE owner = :owner AND id = :id
        """,
            {**task, "owner": user["id"], "id": task_id},
        )
        return {"id": task_id, **task}


@router.delete("/tasks/{task_id}")
def delete_task(user: Writer, task_id: ItemId):
    with _write(user) as db:
        cursor = db.execute(
            "DELETE FROM tasks WHERE owner = ? AND id = ?", (user["id"], task_id)
        )
        if not cursor.rowcount:
            raise HTTPException(404, "找不到这项任务")
    return {"ok": True}


def import_data(user: dict, books: list[dict], tasks: list[dict]) -> dict:
    """以一个事务导入书籍和任务。文件中的编号只能引用本批书籍。"""
    with _write(user) as db:
        return _import_data(db, user["id"], books, tasks)


def _import_data(db, owner, books, tasks):
    counts = {"books": 0, "tasks": 0, "skipped": 0}
    mapping = {}
    for source in books:
        data = dict(source)
        old_id = data.pop("id", None)
        if old_id is not None and (
            type(old_id) is not int or not 1 <= old_id <= _MAX_ID or old_id in mapping
        ):
            raise HTTPException(422, "导入文件中的书籍编号无效或重复")
        book = _validate(BookIn, data)
        existing = db.execute(
            "SELECT id FROM books WHERE owner = ? AND title = ? AND author = ?",
            (owner, book["title"], book["author"]),
        ).fetchone()
        if existing:
            new_id = existing["id"]
            counts["skipped"] += 1
        else:
            new_id = _insert_book(db, owner, book)["id"]
            counts["books"] += 1
        if old_id is not None:
            mapping[old_id] = new_id

    known = {
        tuple(row)
        for row in db.execute(
            "SELECT title, book_id, due FROM tasks WHERE owner = ?", (owner,)
        )
    }
    for source in tasks:
        data = dict(source)
        data.pop("id", None)
        task = _validate(TaskIn, data)
        if task["book_id"] is not None:
            if task["book_id"] not in mapping:
                raise HTTPException(422, "阅读任务关联的书籍不在导入文件中")
            task["book_id"] = mapping[task["book_id"]]
        key = task["title"], task["book_id"], task["due"]
        if key in known:
            counts["skipped"] += 1
            continue
        _insert_task(db, owner, task)
        counts["tasks"] += 1
        known.add(key)
    return counts


@router.get("/showcase")
def showcase():
    """纯演示数据。展示页永远不查询用户的私人记录。"""
    now = today()

    def offset(days):
        return (now + timedelta(days=days)).isoformat()

    books = [
        BookIn(
            title="小王子",
            author="圣埃克苏佩里",
            category="童话",
            cover=1,
            pages=128,
            page=78,
            target=offset(3),
            note="读到狐狸和小王子约定见面的时间。",
        ),
        BookIn(
            title="瓦尔登湖",
            author="梭罗",
            category="散文",
            cover=2,
            pages=320,
            page=112,
            target=offset(14),
            note="抄下湖面结冰时的几段描写。",
        ),
        BookIn(
            title="飞鸟集",
            author="泰戈尔",
            category="诗歌",
            cover=3,
            pages=192,
            page=192,
            borrower="小禾",
            due=offset(1),
        ),
        BookIn(
            title="海底两万里",
            author="儒勒·凡尔纳",
            category="科幻",
            cover=4,
            pages=480,
            page=216,
            target=offset(18),
        ),
        BookIn(
            title="朝花夕拾",
            author="鲁迅",
            category="散文",
            cover=5,
            pages=160,
            page=160,
            note="想再读一次《从百草园到三味书屋》。",
        ),
        BookIn(
            title="月亮与六便士",
            author="毛姆",
            category="小说",
            cover=6,
            pages=288,
            borrower="阿远",
            due=offset(12),
        ),
        BookIn(title="山月记", author="中岛敦", category="小说", cover=7, pages=208),
        BookIn(
            title="鲁滨逊漂流记",
            author="丹尼尔·笛福",
            category="冒险",
            cover=8,
            pages=304,
        ),
    ]
    tasks = [
        TaskIn(title="读完《小王子》第 21 章", book_id=1, due=offset(0)),
        TaskIn(title="摘录《瓦尔登湖》里的湖畔描写", book_id=2, due=offset(1)),
        TaskIn(title="画出鹦鹉螺号的航行路线", book_id=4, due=offset(5)),
        TaskIn(title="整理《朝花夕拾》读书笔记", book_id=5, due=offset(-1), done=True),
    ]
    return {
        "books": [{"id": i, **b.model_dump()} for i, b in enumerate(books, 1)],
        "tasks": [{"id": i, **t.model_dump()} for i, t in enumerate(tasks, 1)],
        "today": now.isoformat(),
    }
