# キジロボ（AI自動記事投稿）からブログへ記事を受け取る API
#
# キジロボの投稿先「カスタムAPI」に、次のように登録する（管理画面の「キジロボ連携」にも表示）:
#   作成URL      POST  https://<ドメイン>/api/blog/posts
#   公開URL      POST  https://<ドメイン>/api/blog/posts/{{id}}/publish
#   更新URL      PATCH https://<ドメイン>/api/blog/posts/{{id}}
#   確認URL      GET   https://<ドメイン>/api/blog/ping
#   認証         Authorization: Bearer {token}   … トークンは管理画面で発行
#   送る内容     {"title": {{title}}, "body_html": {{body_html}}, "summary": {{summary}},
#                 "status": {{status}}, "date": {{date}}, "category": {{category}}}
#   応答の読み方  IDの場所 id / URLの場所 url
import hashlib
import json
import secrets
import time
from collections import defaultdict, deque
from datetime import date
from html import escape

from fastapi import APIRouter, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse

import admin
import blog

TOKEN_PREFIX = "zj_"
_MAX_FAILS, _WINDOW = 10, 15 * 60  # 同じIPから15分に10回トークン違い → 15分ロック
_fails: dict[str, deque] = defaultdict(deque)

BODY_TEMPLATE = ('{"title": {{title}}, "body_html": {{body_html}}, "summary": {{summary}}, '
                 '"status": {{status}}, "date": {{date}}, "category": {{category}}}')


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _err(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def make_blog_api_router(engine, ensure_posts_table) -> APIRouter:
    from sqlalchemy import text

    router = APIRouter()
    state = {"ready": False}

    def ensure_table():
        if state["ready"]:
            return
        ensure_posts_table()
        with engine.begin() as conn:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS api_tokens (
                    id           SERIAL PRIMARY KEY,
                    name         TEXT NOT NULL,
                    token_hash   TEXT NOT NULL UNIQUE,
                    token_hint   TEXT NOT NULL,
                    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                    last_used_at TIMESTAMPTZ
                )"""))
        state["ready"] = True

    # ── 認証 ──
    def authenticate(request: Request):
        """正しいトークンなら None、だめならエラー応答を返す。"""
        ip = admin._client_ip(request)
        q, now = _fails[ip], time.time()
        while q and now - q[0] > _WINDOW:
            q.popleft()
        if len(q) >= _MAX_FAILS:
            return _err(429, "認証に続けて失敗したため、しばらく受け付けません。")
        auth = request.headers.get("authorization", "")
        token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if not token:
            q.append(now)
            return _err(401, "トークンがありません（Authorization: Bearer ...）。")
        try:
            ensure_table()
            with engine.begin() as conn:
                row = conn.execute(text("SELECT id FROM api_tokens WHERE token_hash=:h"),
                                   {"h": _hash(token)}).first()
                if row:
                    conn.execute(text("UPDATE api_tokens SET last_used_at=now() WHERE id=:i"), {"i": row[0]})
        except Exception:  # noqa: BLE001
            return _err(503, "データベースに接続できません。")
        if not row:
            q.append(now)
            return _err(401, "トークンが正しくありません。")
        return None

    async def read_json(request: Request):
        try:
            data = await request.json()
        except (ValueError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def to_fields(data: dict, *, partial: bool) -> tuple[dict, str]:
        """キジロボから届いた JSON を記事の列にする。partial のときは届いた項目だけ。"""
        out: dict = {}
        if "title" in data or not partial:
            title = str(data.get("title") or "").strip()[:blog.TITLE_MAX]
            if not title and not partial:
                return out, "title がありません。"
            if title:
                out["title"] = title
        body = data.get("body_html", data.get("body"))
        if body is not None:
            out["body"] = str(body)[:blog.BODY_MAX]
        elif not partial:
            out["body"] = ""
        if "summary" in data or "excerpt" in data:
            out["excerpt"] = str(data.get("summary", data.get("excerpt")) or "").strip()[:blog.EXCERPT_MAX]
        if "category" in data:
            out["category"] = str(data.get("category") or "").strip()[:100]
        # 公開か下書きか（status: "publish"/"draft"、または published: true/false）
        published = None
        if "published" in data:
            published = bool(data.get("published"))
        if "status" in data:
            published = str(data.get("status")).lower() in ("publish", "published", "public")
        if published is not None:
            out["status"] = "published" if published else "draft"
        if data.get("date"):
            try:
                out["published_at"] = date.fromisoformat(str(data["date"])[:10])
            except ValueError:
                return out, "date は YYYY-MM-DD で送ってください。"
        return out, ""

    def result(post_id: int, request: Request):
        return {"id": post_id, "url": f"https://zeirishi-jidouka-homepage.samurai-hub.com/blog/{post_id}"}

    # ── API ──
    @router.get("/api/blog/ping", include_in_schema=False)
    def ping(request: Request):
        if (e := authenticate(request)):
            return e
        return {"ok": True, "site": blog.SITE_NAME}

    @router.post("/api/blog/posts", include_in_schema=False)
    async def create(request: Request):
        if (e := authenticate(request)):
            return e
        data = await read_json(request)
        if data is None:
            return _err(400, "JSON で送ってください。")
        f, err = to_fields(data, partial=False)
        if err:
            return _err(400, err)
        f.setdefault("status", "draft")
        f.setdefault("excerpt", "")
        f.setdefault("category", "")
        if f["status"] == "published":
            f.setdefault("published_at", date.today())
        else:
            f.setdefault("published_at", None)
        with engine.begin() as conn:
            new_id = conn.execute(text(
                "INSERT INTO blog_posts (title, body, excerpt, status, published_at, body_format, source, category) "
                "VALUES (:title, :body, :excerpt, :status, :published_at, 'html', 'kijirobo', :category) RETURNING id"),
                f).scalar()
        return JSONResponse(result(new_id, request), status_code=201)

    def _update(post_id: int, f: dict):
        sets = ", ".join(f"{k}=:{k}" for k in f)
        with engine.begin() as conn:
            row = conn.execute(text("SELECT id, status, published_at FROM blog_posts WHERE id=:id"),
                               {"id": post_id}).first()
            if row is None:
                return False
            if f.get("status") == "published" and "published_at" not in f and row[2] is None:
                f["published_at"] = date.today()
                sets = ", ".join(f"{k}=:{k}" for k in f)
            if sets:
                conn.execute(text(f"UPDATE blog_posts SET {sets}, updated_at=now() WHERE id=:id"),
                             {**f, "id": post_id})
        return True

    @router.post("/api/blog/posts/{post_id}/publish", include_in_schema=False)
    async def publish(request: Request, post_id: int):
        if (e := authenticate(request)):
            return e
        data = await read_json(request) or {}
        f, err = to_fields(data, partial=True)
        if err:
            return _err(400, err)
        f["status"] = "published"
        if "body" in f:
            f["body_format"] = "html"
        if not _update(post_id, f):
            return _err(404, "記事が見つかりません。")
        return result(post_id, request)

    @router.api_route("/api/blog/posts/{post_id}", methods=["PATCH", "PUT"], include_in_schema=False)
    async def update(request: Request, post_id: int):
        if (e := authenticate(request)):
            return e
        data = await read_json(request)
        if data is None:
            return _err(400, "JSON で送ってください。")
        f, err = to_fields(data, partial=True)
        if err:
            return _err(400, err)
        if "body" in f:
            f["body_format"] = "html"
        if not _update(post_id, f):
            return _err(404, "記事が見つかりません。")
        return result(post_id, request)

    # ── 管理画面：キジロボ連携（トークンの発行・削除と設定の案内） ──
    def page(request: Request, new_token: str = "", notice: str = ""):
        ensure_table()
        with engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT id, name, token_hint, created_at, last_used_at FROM api_tokens ORDER BY id")).mappings().all()
        host = request.headers.get("host", request.url.netloc)
        local = host.startswith(("localhost", "127.0.0.1"))
        base = f"{'http' if local else 'https'}://{host}"  # 本番は nginx の後ろで https

        def fmt(dt):
            return dt.astimezone().strftime("%Y/%m/%d %H:%M") if dt else "まだ使われていません"

        tokens = "".join(
            f'<div class="prow"><span class="t" style="cursor:default">{escape(r["name"])}</span>'
            f'<span class="d">…{escape(r["token_hint"])}・発行 {fmt(r["created_at"])}・最終利用 {fmt(r["last_used_at"])}</span>'
            f'<form method="post" action="/admin/blog/kijirobo/tokens/{r["id"]}/delete" '
            f'onsubmit="return confirm(\'このトークンを無効にします。キジロボからの投稿は止まります。よろしいですか？\')">'
            f'<input type="hidden" name="csrf" value="{admin._csrf(request)}">'
            f'<button class="btn btn-danger btn-sm" type="submit">無効にする</button></form></div>'
            for r in rows) or '<div class="empty" style="padding:20px">まだトークンがありません。</div>'
        shown = ""
        if new_token:
            shown = f"""<div class="card" style="border-color:#ff6a1a">
  <b>トークンを発行しました（この画面を離れると二度と表示されません）</b>
  <div class="message" style="font-family:monospace;font-size:15px;user-select:all">{escape(new_token)}</div>
  <p style="margin:8px 0 0;font-size:13px;color:#5b6878">キジロボの投稿先の「トークン」欄に貼り付けてください。</p></div>"""

        def row(label, value):
            return (f'<dt>{label}</dt><dd><code style="user-select:all;word-break:break-all">'
                    f'{escape(value)}</code></dd>')

        settings = "".join([
            row("投稿先の種類", "カスタムAPI"),
            row("作成URL", f"{base}/api/blog/posts"),
            row("認証ヘッダー名", "Authorization"),
            row("認証の値の形", "Bearer {token}"),
            row("送る内容", BODY_TEMPLATE),
            row("IDの場所", "id"),
            row("URLの場所", "url"),
            row("公開URL", f"{base}/api/blog/posts/{{{{id}}}}/publish"),
            row("公開の方法", "POST"),
            row("公開で送る内容", BODY_TEMPLATE),
            row("更新URL", f"{base}/api/blog/posts/{{{{id}}}}"),
            row("更新の方法", "PATCH"),
            row("確認URL", f"{base}/api/blog/ping"),
        ])
        return admin._page("キジロボ連携", blog._ADMIN_CSS + admin.admin_header(request, "/admin/blog") + f"""
<main>
  {admin._msg(ok=notice)}
  <div class="toolbar"><div><h2>キジロボ連携</h2>
  <p class="count" style="margin:0">キジロボ（AI自動記事投稿）から、このブログへ記事を自動で投稿できるようにします。</p></div>
  <a class="btn btn-ghost btn-sm" href="/admin/blog">← 記事一覧へ</a></div>
  {shown}
  <h3 style="color:#0f2a4a;margin:24px 0 8px">1. トークンを発行する</h3>
  <form method="post" action="/admin/blog/kijirobo/tokens" class="editor" style="grid-template-columns:1fr auto;align-items:end">
    <input type="hidden" name="csrf" value="{admin._csrf(request)}">
    <div><label for="name">名前<span class="hint">どこで使うトークンか分かるように</span></label>
      <input type="text" id="name" name="name" maxlength="50" value="キジロボ"></div>
    <button class="btn btn-primary" type="submit">トークンを発行</button>
  </form>
  <div class="plist" style="margin-top:12px">{tokens}</div>
  <h3 style="color:#0f2a4a;margin:28px 0 8px">2. キジロボに投稿先を登録する</h3>
  <p style="margin:0 0 10px;color:#5b6878;font-size:14px">キジロボの「投稿先」で「カスタムAPI」を選び、次のとおり入力してください。</p>
  <div class="card"><dl>{settings}</dl></div>
  <p style="margin:12px 0 0;color:#5b6878;font-size:13px">届いた記事は「キジロボ」の印付きで記事一覧に入ります。
  キジロボで「下書き」にした記事はブログに下書きとして入り、キジロボで公開すると公開されます。</p>
</main>""")

    @router.get("/admin/blog/kijirobo", include_in_schema=False)
    def settings_page(request: Request, msg: str = ""):
        if not admin.current_admin(request):
            return RedirectResponse("/admin/login", 303)
        try:
            return page(request, notice={"deleted": "トークンを無効にしました。"}.get(msg, ""))
        except Exception:  # noqa: BLE001
            return admin._page("エラー", "<main><p>データベースに接続できませんでした。</p></main>")

    @router.post("/admin/blog/kijirobo/tokens", include_in_schema=False)
    def issue_token(request: Request, name: str = Form("キジロボ"), csrf: str = Form("")):
        if not admin.current_admin(request):
            return RedirectResponse("/admin/login", 303)
        if not admin._csrf_ok(request, csrf):
            return RedirectResponse("/admin/blog/kijirobo", 303)
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        ensure_table()
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO api_tokens (name, token_hash, token_hint) VALUES (:n, :h, :t)"),
                         {"n": (name.strip() or "キジロボ")[:50], "h": _hash(token), "t": token[-4:]})
        # 発行したトークンはこの1回だけ表示する（DB にはハッシュだけを保存）
        return page(request, new_token=token)

    @router.post("/admin/blog/kijirobo/tokens/{token_id}/delete", include_in_schema=False)
    def delete_token(request: Request, token_id: int, csrf: str = Form("")):
        if not admin.current_admin(request):
            return RedirectResponse("/admin/login", 303)
        if admin._csrf_ok(request, csrf):
            ensure_table()
            with engine.begin() as conn:
                conn.execute(text("DELETE FROM api_tokens WHERE id=:i"), {"i": token_id})
        return RedirectResponse("/admin/blog/kijirobo?msg=deleted", 303)

    return router

