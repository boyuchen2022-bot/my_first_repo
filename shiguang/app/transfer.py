"""读写书单和任务。文件中的旧编号只用于恢复本次导入内的关联。"""

import csv
import io
import json
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from . import core, library

router = APIRouter(prefix="/api", tags=["数据迁移"])

COLUMNS = {
    "书名": "title",
    "作者": "author",
    "分类": "category",
    "总页数": "pages",
    "已读页数": "page",
    "当前页": "page",
    "封面": "cover",
    "笔记": "note",
    "借阅人": "borrower",
    "归还日期": "due",
    "计划读完": "target",
}
NUMBERS = {"pages", "page", "cover", "id"}
MAX_FILE = 1024 * 1024


def _text_rows(stream: io.StringIO):
    for n, line in enumerate(stream, 1):
        if not line.strip():
            continue
        parts = [s.strip() for s in line.split("|", 4)]
        if len(parts) > 4:
            raise ValueError(f"第 {n} 行请按 书名 | 作者 | 总页数 | 分类 填写")
        parts[0] = parts[0].removeprefix("《").removesuffix("》")
        yield dict(zip(("title", "author", "pages", "category"), parts))


def _book_rows(text: str, suffix: str, preview: bool) -> list[dict]:
    stream = io.StringIO(text, newline="")
    if suffix == ".txt":
        rows = _text_rows(stream)
    else:
        reader = csv.DictReader(stream, strict=True)
        keys = [COLUMNS.get(k.strip(), k.strip()) for k in reader.fieldnames or []]
        if "title" not in keys or len(set(keys)) != len(keys):
            raise ValueError("CSV 表头需包含「书名」或 title，且列名不能重复")
        reader.fieldnames = keys
        rows = reader

    result = []
    for n, row in enumerate(rows, 1):
        if preview and n > 500:
            raise ValueError("助手一次最多预览 500 条记录，请分批上传")
        if None in row or None in row.values():
            raise ValueError(f"第 {n} 条图书的列数与表头不符")
        fields = {}
        for key, value in row.items():
            value = value.strip()
            if not value:
                continue
            if key in NUMBERS:
                if not value.isdecimal() or len(value) > 18:
                    raise ValueError(f"第 {n} 条图书的 {key} 必须为整数")
                value = int(value)
            fields[key] = value
        result.append(fields)
    return result


def _validate(rows: list, model, label: str, ids: set[int]) -> list[dict]:
    result = []
    for n, raw in enumerate(rows, 1):
        if isinstance(raw, str) and label == "图书":
            raw = {"title": raw}
        if not isinstance(raw, dict):
            raise TypeError(f"第 {n} 条{label}需要用 JSON 对象表示")
        fields = raw.copy()
        old_id = fields.pop("id", None)
        try:
            item = model.model_validate(fields).model_dump(mode="json")
        except ValidationError as exc:
            error = exc.errors()[0]
            field = ".".join(map(str, error["loc"]))
            raise ValueError(
                f"第 {n} 条{label} {field} 格式有误（{error['msg']}）"
            ) from exc
        if label == "图书" and old_id is not None:
            if type(old_id) is not int or not 1 <= old_id <= 2**63 - 1 or old_id in ids:
                raise ValueError(f"第 {n} 条图书的 id 无效或重复")
            ids.add(old_id)
            item["id"] = old_id
        if (
            label == "任务"
            and item["book_id"] is not None
            and item["book_id"] not in ids
        ):
            raise ValueError(f"第 {n} 条任务关联的书不在本文件中")
        result.append(item)
    return result


def read_file(
    file: UploadFile, *, preview: bool = False
) -> tuple[list[dict], list[dict]]:
    """先完整校验，再由业务层在一个事务中合并。仅接受 UTF-8 文本。"""
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".csv", ".json", ".txt"}:
        raise HTTPException(415, "请选择 TXT、CSV 或 JSON 文件")
    limit = MAX_FILE if preview else MAX_FILE * 16
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"文件不能超过 {limit // MAX_FILE} MB")
    try:
        text = data.decode("utf-8-sig")
        if "\x00" in text:
            raise ValueError("文件含有无效字符")
        if suffix == ".json":
            payload = json.loads(text)
            if isinstance(payload, list):
                payload = {"books": payload}
            if not isinstance(payload, dict) or set(payload) - {
                "books",
                "tasks",
                "version",
            }:
                raise ValueError("JSON 需为书目数组或包含 books、tasks 的对象")
            if payload.get("version", 1) != 1:
                raise ValueError("不支持此导出版本")
            books, tasks = payload.get("books", []), payload.get("tasks", [])
        else:
            books, tasks = _book_rows(text, suffix, preview), []
        if not isinstance(books, list) or not isinstance(tasks, list):
            raise TypeError("books 和 tasks 必须是数组")
        if not books and not tasks:
            raise ValueError("文件中没有书籍或任务")
        if preview and len(books) + len(tasks) > 500:
            raise ValueError("助手一次最多预览 500 条记录，请分批上传")
        ids: set[int] = set()
        return _validate(books, library.BookIn, "图书", ids), _validate(
            tasks, library.TaskIn, "任务", ids
        )
    except UnicodeDecodeError as exc:
        raise HTTPException(422, "请将文件另存为 UTF-8 编码后重试") from exc
    except (json.JSONDecodeError, RecursionError, csv.Error) as exc:
        raise HTTPException(422, "文件结构不完整，请检查分隔符和引号") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


def merge(user: dict, books: list[dict], tasks: list[dict]) -> dict:
    counts = library.import_data(user, books, tasks)
    message = "新增 {books} 本图书、{tasks} 条任务，跳过 {skipped} 条重复记录。".format(
        **counts
    )
    return {**counts, "message": message}


@router.post("/import")
def import_file(file: UploadFile, user: Annotated[dict, Depends(core.writer)]):
    return merge(user, *read_file(file))


@router.get("/export")
def export_file(user: Annotated[dict, Depends(core.current)]):
    state = library.list_state(user)
    payload = {"version": 1}
    for key, model in (("books", library.BookIn), ("tasks", library.TaskIn)):
        columns = ["id", *model.model_fields]
        payload[key] = [{k: row[k] for k in columns} for row in state[key]]
    return JSONResponse(
        payload,
        headers={
            "Content-Disposition": 'attachment; filename="shiguang.json"',
            "Cache-Control": "no-store",
        },
    )
