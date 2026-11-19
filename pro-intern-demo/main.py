from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import models  # noqa: F401  确保模型在 create_all 前完成注册
from database import Base, SessionLocal, engine
from routers import chat, todos
from seed import seed_if_empty

BASE_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时：建表 + 首次运行写入示例数据
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_if_empty(db)
    yield


app = FastAPI(
    title="Demo App",
    version="1.0",
    description="FastAPI + SQLite + Jinja2 的待办事项示例",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")

app.include_router(todos.router)
app.include_router(chat.router)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index(request: Request):
    """首页：待办事项管理页面"""
    return templates.TemplateResponse(request, "index.html", {"title": "待办事项"})


@app.get("/api/hello", tags=["基础"])
def hello():
    return {"message": "Hello Shanghai"}


@app.get("/health", tags=["基础"], summary="健康检查")
def health():
    return {"status": "ok"}


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    """浏览器默认会请求 /favicon.ico，返回站点图标，避免 404 日志"""
    return FileResponse(
        BASE_DIR / "static" / "favicon.svg", media_type="image/svg+xml"
    )


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
