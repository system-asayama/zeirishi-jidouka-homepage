# zeirishi-jidouka-homepage — 記帳代行サービスのホームページ + MCP サーバー
# FastAPI で LP(/)・お問い合わせAPI(/api/contact)・MCP(/mcp/sse)を提供し、
# お問い合わせは PostgreSQL に保存します。
import logging
import os
from pathlib import Path
from collections import defaultdict, deque
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.middleware.sessions import SessionMiddleware
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import create_engine, text

log = logging.getLogger("uvicorn.error")

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://app:app@db:5432/zeirishi_jidouka_homepage")
# pool_pre_ping=True で接続は使う時まで遅延（起動時にDB未起動でも落ちない）
engine = create_engine(DATABASE_URL, pool_pre_ping=True, future=True)

STATIC_DIR = Path(__file__).parent / "static"

# ── Web アプリ（これは必ず起動する。"/" は DB を使わない＝ヘルスチェックを守る） ──
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

import admin  # noqa: E402  管理者ログイン・管理画面（admin.py）

app.add_middleware(
    SessionMiddleware, secret_key=admin.SECRET_KEY, session_cookie="zj_admin",
    max_age=admin.SESSION_MAX_AGE, same_site="lax", https_only=admin.SESSION_HTTPS_ONLY)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html", media_type="text/html")


@app.get("/health")
def health():
    return {"ok": True}


# ── お問い合わせ ──
_table_ready = False


def _ensure_table():
    """初回のお問い合わせ時にテーブルを作る（起動時に DB が無くても落ちないように）。"""
    global _table_ready
    if _table_ready:
        return
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS contacts (
                id             SERIAL PRIMARY KEY,
                created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
                customer_type  TEXT NOT NULL DEFAULT '',
                name           TEXT NOT NULL,
                company        TEXT NOT NULL DEFAULT '',
                email          TEXT NOT NULL,
                phone          TEXT NOT NULL DEFAULT '',
                monthly_volume TEXT NOT NULL DEFAULT '',
                plan           TEXT NOT NULL DEFAULT '',
                message        TEXT NOT NULL DEFAULT ''
            )"""))
    _table_ready = True


class ContactIn(BaseModel):
    customer_type: str = Field("", max_length=20)
    name: str = Field(..., min_length=1, max_length=100)
    company: str = Field("", max_length=200)
    email: EmailStr
    phone: str = Field("", max_length=30)
    monthly_volume: str = Field("", max_length=30)
    plan: str = Field("", max_length=30)
    message: str = Field("", max_length=4000)
    website: str = ""  # スパム対策のダミー欄（人間は空のまま送る）


_contact_times = defaultdict(deque)

@app.post("/api/contact")
def create_contact(c: ContactIn, request: Request):
    if c.website:  # ボットが埋めた → 保存せず成功扱い
        return {"ok": True}
    ip = admin._client_ip(request)
    q = _contact_times[ip]
    now = time.monotonic()
    while q and q[0] < now - 3600:
        q.popleft()
    if len(q) >= 10:
        raise HTTPException(status_code=429, detail="時間をおいて再度お試しください")
    q.append(now)
    try:
        _ensure_table()
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO contacts (customer_type, name, company, email, phone,
                                      monthly_volume, plan, message)
                VALUES (:customer_type, :name, :company, :email, :phone,
                        :monthly_volume, :plan, :message)"""),
                c.model_dump(exclude={"website"}))
    except Exception:  # noqa: BLE001
        log.exception("お問い合わせの保存に失敗しました")
        raise HTTPException(status_code=503, detail="保存に失敗しました")
    return {"ok": True}


app.include_router(admin.make_router(engine, _ensure_table))

import blog  # noqa: E402  ブログ（blog.py）

_blog_router = blog.make_blog_router(engine)
app.include_router(_blog_router)

import blog_api  # noqa: E402  キジロボからの自動投稿を受け取る API（blog_api.py）

app.include_router(blog_api.make_blog_api_router(engine, _blog_router.ensure_table))


@app.get("/api/blog/latest")
def latest_blog():
    try:
        _blog_router.ensure_table()
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT id,title,excerpt,body,body_format,published_at FROM blog_posts WHERE status='published' AND published_at <= CURRENT_DATE ORDER BY published_at DESC,id DESC LIMIT 3")).mappings().all()
        return [{"id": r["id"], "title": r["title"], "excerpt": r["excerpt"] or blog.make_excerpt(r["body"], fmt=r["body_format"]), "date": str(r["published_at"]), "url": f"/blog/{r['id']}"} for r in rows]
    except Exception:
        log.exception("ブログ一覧の取得に失敗")
        raise HTTPException(503, "ブログを取得できません")

@app.get("/privacy", include_in_schema=False)
def privacy():
    return FileResponse(STATIC_DIR / "privacy.html", media_type="text/html")

@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    if request.url.path.startswith("/admin"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response
