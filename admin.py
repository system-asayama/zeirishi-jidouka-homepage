# 管理者ログインと管理画面（お問い合わせ一覧）
#
# ■ 初回ログイン（ブートストラップ）
#   管理者がまだ1人もいないとき、/admin/login を開くと「初期設定」画面になり、
#   最初の管理者のログインIDとパスワードをその場で作れます。
#   ※ 初期設定コードを持つ管理者のみ登録可能。
#   管理者を作ったあとは初期設定画面は二度と表示されません。
#
# ■ その他の設定（任意・アプリフォルダの .env に書く）
#   SECRET_KEY        … ログイン状態を守る秘密の文字列（未設定なら起動ごとに自動生成）
#   ADMIN_USER / ADMIN_PASSWORD … 緊急用ログイン（DBの管理者と別に、.env の値でもログインできる）
from pathlib import Path
import hashlib
import hmac
import logging
import os
import secrets
import time
from collections import defaultdict, deque
from html import escape

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

log = logging.getLogger("uvicorn.error")

ENV_ADMIN_USER = os.environ.get("ADMIN_USER", "admin")
ENV_ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
def _persistent_secret(name):
    directory = Path(os.environ.get("APP_SECRET_DIR", "/var/lib/zeirishi-secrets"))
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / name
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return path.read_text().strip()
    value = secrets.token_urlsafe(32)
    with os.fdopen(fd, "w") as f:
        f.write(value + "\n")
    return value

SECRET_KEY = os.environ.get("SECRET_KEY") or _persistent_secret("session-key")
SETUP_TOKEN = os.environ.get("ADMIN_SETUP_TOKEN") or _persistent_secret("setup-token")
SESSION_HTTPS_ONLY = os.environ.get("SESSION_HTTPS_ONLY", "1") != "0"
SESSION_MAX_AGE = 60 * 60 * 8  # 8時間でログアウト
MIN_PASSWORD_LEN = 12


# ── 総当たり対策：同じIPから15分に5回失敗したら15分ロック ──
_MAX_FAILS, _WINDOW = 5, 15 * 60
_fails: dict[str, deque] = defaultdict(deque)


def _client_ip(request: Request) -> str:
    ip = request.headers.get("x-real-ip") or request.headers.get("x-forwarded-for", "")
    ip = ip.split(",")[0].strip()
    return ip or (request.client.host if request.client else "unknown")


def _locked(ip: str) -> bool:
    q, now = _fails[ip], time.time()
    while q and now - q[0] > _WINDOW:
        q.popleft()
    return len(q) >= _MAX_FAILS


# ── パスワードのハッシュ化（標準ライブラリの scrypt） ──
_N, _R, _P = 2 ** 14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, dk = stored.split("$")
        if algo != "scrypt":
            return False
        calc = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt),
                              n=int(n), r=int(r), p=int(p), dklen=len(bytes.fromhex(dk)))
        return hmac.compare_digest(calc.hex(), dk)
    except Exception:  # noqa: BLE001
        return False


def _eq(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def current_admin(request: Request) -> str:
    return request.session.get("admin_user") or ""


def _csrf(request: Request) -> str:
    tok = request.session.get("csrf")
    if not tok:
        tok = secrets.token_urlsafe(24)
        request.session["csrf"] = tok
    return tok


def _csrf_ok(request: Request, token: str) -> bool:
    expected = request.session.get("csrf", "")
    return bool(expected) and _eq(token, expected)


def _start_session(request: Request, username: str):
    request.session.clear()  # ログイン前のセッションを捨てる
    request.session["admin_user"] = username
    request.session["csrf"] = secrets.token_urlsafe(24)


# ── 見た目（ホームページと同じ配色） ──
_CSS = """
:root{--navy:#0f2a4a;--ink:#1d2733;--muted:#5b6878;--line:#e3e8ef;--bg:#f4f7fb;
--accent:#ff6a1a;--accent-dark:#e0560b}
*{box-sizing:border-box}
body{margin:0;font-family:"Noto Sans JP",system-ui,-apple-system,"Hiragino Sans","Yu Gothic",sans-serif;
color:var(--ink);background:var(--bg);line-height:1.7}
a{color:var(--navy)}
.logo{display:flex;align-items:center;gap:10px;font-weight:900;font-size:18px;color:var(--navy);text-decoration:none}
.logo-mark{width:30px;height:30px;border-radius:8px;background:var(--accent);color:#fff;display:grid;place-items:center;font-size:16px}
.btn{display:inline-flex;align-items:center;justify-content:center;padding:12px 22px;border-radius:999px;
font-weight:700;font-size:15px;border:0;cursor:pointer;font-family:inherit;text-decoration:none}
.btn-primary{background:var(--accent);color:#fff}.btn-primary:hover{background:var(--accent-dark)}
.btn-ghost{background:#fff;color:var(--navy);border:1px solid var(--line)}
.logo,.btn{white-space:nowrap}
/* form card */
.login-wrap{min-height:100vh;display:grid;place-items:center;padding:24px 16px}
.login{width:100%;max-width:420px;background:#fff;border-radius:18px;padding:36px 28px;box-shadow:0 10px 30px rgba(15,42,74,.08)}
.login h1{font-size:20px;margin:22px 0 4px;color:var(--navy)}
.login p.sub{margin:0 0 18px;color:var(--muted);font-size:14px}
.login label{display:block;font-weight:700;font-size:14px;margin:14px 0 6px}
.login .hint{font-weight:400;color:var(--muted);font-size:12px;margin-left:6px}
.login input{width:100%;padding:13px 14px;border:1px solid #cdd5df;border-radius:10px;font-size:16px;font-family:inherit}
.login input:focus{outline:2px solid var(--accent);border-color:transparent}
.login .btn{width:100%;margin-top:22px}
.msg{padding:12px 14px;border-radius:10px;font-size:14px;font-weight:700;margin-bottom:6px}
.msg.ng{background:#fdecec;color:#c62828}.msg.ok{background:#e6f7f0;color:#14a06f}
.msg.info{background:#fff1e8;color:#9a3d06;font-weight:500}
.back{display:block;text-align:center;margin-top:18px;font-size:13px;color:var(--muted)}
/* admin */
header.bar{background:#fff;border-bottom:1px solid var(--line)}
.bar-inner{max-width:1200px;margin:0 auto;padding:0 16px;height:60px;display:flex;align-items:center;justify-content:space-between;gap:12px}
.bar-right{display:flex;align-items:center;gap:8px}
.bar-right form{margin:0}
.tabs{max-width:1200px;margin:0 auto;padding:0 16px;display:flex;gap:4px;overflow-x:auto}
.tab{padding:10px 14px;font-size:14px;font-weight:700;color:var(--muted);text-decoration:none;border-bottom:3px solid transparent;white-space:nowrap}
.tab.on{color:var(--navy);border-bottom-color:var(--accent)}
main{max-width:1200px;margin:0 auto;padding:24px 16px 48px}
h2{color:var(--navy);margin:0 0 4px;font-size:22px}
.count{color:var(--muted);margin:0 0 18px;font-size:14px}
.cards{display:grid;gap:14px}
.card{background:#fff;border:1px solid var(--line);border-radius:14px;padding:18px 20px}
.card-head{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:baseline;margin-bottom:8px}
.card-head b{font-size:17px;color:var(--navy)}
.tag{display:inline-block;background:#fff1e8;color:var(--accent-dark);font-size:12px;font-weight:700;padding:2px 10px;border-radius:999px}
.date{color:var(--muted);font-size:13px;margin-left:auto}
dl{display:grid;grid-template-columns:110px 1fr;gap:4px 12px;margin:0;font-size:14px}
dt{color:var(--muted)}dd{margin:0;word-break:break-all}
.message{margin-top:10px;background:var(--bg);border-radius:10px;padding:12px 14px;font-size:14px;white-space:pre-wrap;word-break:break-word}
.empty{background:#fff;border-radius:14px;padding:40px;text-align:center;color:var(--muted)}
@media(max-width:560px){dl{grid-template-columns:90px 1fr}.date{margin-left:0;width:100%}
.bar-inner .logo{font-size:15px}.bar-inner .logo-mark{width:26px;height:26px;font-size:14px}
.bar-inner .btn{padding:8px 12px;font-size:13px}}
@media(max-width:380px){.bar-inner .logo-text{display:none}}
"""


def _page(title: str, body: str) -> HTMLResponse:
    html = f"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>{escape(title)}｜税理士事務所の自動化 管理画面</title>
<style>{_CSS}</style></head><body>{body}</body></html>"""
    resp = HTMLResponse(html)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Frame-Options"] = "DENY"
    return resp


_LOGO = ('<a class="logo" href="/"><span class="logo-mark">自</span>'
         '<span class="logo-text">税理士事務所の自動化</span></a>')


def _msg(error: str = "", info: str = "", ok: str = "") -> str:
    if error:
        return f'<div class="msg ng" role="alert">{escape(error)}</div>'
    if ok:
        return f'<div class="msg ok" role="status">{escape(ok)}</div>'
    if info:
        return f'<div class="msg info">{escape(info)}</div>'
    return ""


ADMIN_TABS = [("/admin/contacts", "お問い合わせ"), ("/admin/blog", "ブログ"),
              ("/admin/password", "パスワード変更")]


def admin_header(request: Request, active: str = "") -> str:
    tabs = "".join(
        f'<a class="tab{" on" if href == active else ""}" href="{href}">{label}</a>'
        for href, label in ADMIN_TABS)
    return f"""<header class="bar"><div class="bar-inner">{_LOGO}
  <div class="bar-right">
    <form method="post" action="/admin/logout"><input type="hidden" name="csrf" value="{_csrf(request)}">
    <button class="btn btn-ghost" type="submit">ログアウト</button></form>
  </div></div>
  <nav class="tabs">{tabs}</nav></header>"""


def make_router(engine, ensure_contacts_table) -> APIRouter:
    from sqlalchemy import text

    router = APIRouter()
    state = {"table_ready": False, "has_admin": False}

    def ensure_admin_table():
        if state["table_ready"]:
            return
        with engine.begin() as conn:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS admin_users (
                    id            SERIAL PRIMARY KEY,
                    username      TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
                    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
                )"""))
        state["table_ready"] = True

    def needs_bootstrap() -> bool:
        """DBに管理者が1人もおらず、.env の緊急用パスワードもないとき True。"""
        if state["has_admin"] or ENV_ADMIN_PASSWORD:
            return False
        ensure_admin_table()
        with engine.connect() as conn:
            n = conn.execute(text("SELECT count(*) FROM admin_users")).scalar()
        if n:
            state["has_admin"] = True
        return not n

    def check_login(username: str, password: str) -> bool:
        if ENV_ADMIN_PASSWORD and _eq(username, ENV_ADMIN_USER) and _eq(password, ENV_ADMIN_PASSWORD):
            return True
        ensure_admin_table()
        with engine.connect() as conn:
            row = conn.execute(text("SELECT password_hash FROM admin_users WHERE username=:u"),
                               {"u": username}).first()
        if row is None:
            verify_password(password, hash_password("dummy"))  # 存在有無で応答時間を変えない
            return False
        return verify_password(password, row[0])

    def db_error_page(request: Request):
        return _page("エラー", f"""<div class="login-wrap"><div class="login">{_LOGO}
  <h1>データベースに接続できません</h1>
  <p class="sub">しばらくしてから再読み込みしてください。</p></div></div>""")

    # ── 初期設定（ブートストラップ） ──
    def setup_page(request: Request, error: str = "", user: str = ""):
        return _page("初期設定", f"""
<div class="login-wrap"><form class="login" method="post" action="/admin/setup" autocomplete="off">
  {_LOGO}
  <h1>管理者の初期設定</h1>
  <p class="sub">サーバー管理者から初期設定コードを取得してください。</p>
  {_msg(error=error)}
  <input type="hidden" name="csrf" value="{_csrf(request)}">
  <label for="setup-code">初期設定コード</label>
  <input id="setup-code" name="setup_code" type="password" required autocomplete="off">
  <label for="u">ログインID</label>
  <input id="u" name="username" required maxlength="50" autocomplete="username" value="{escape(user)}">
  <label for="p">パスワード<span class="hint">{MIN_PASSWORD_LEN}文字以上</span></label>
  <input id="p" name="password" type="password" required minlength="{MIN_PASSWORD_LEN}" autocomplete="new-password">
  <label for="p2">パスワード（確認）</label>
  <input id="p2" name="password2" type="password" required minlength="{MIN_PASSWORD_LEN}" autocomplete="new-password">
  <button class="btn btn-primary" type="submit">管理者を登録してログイン</button>
  <a class="back" href="/">← ホームページに戻る</a>
</form></div>""")

    @router.get("/admin/setup", include_in_schema=False)
    def setup_get(request: Request):
        try:
            if not needs_bootstrap():
                return RedirectResponse("/admin/login", 303)
        except Exception:  # noqa: BLE001
            return db_error_page(request)
        return setup_page(request)

    @router.post("/admin/setup", include_in_schema=False)
    def setup_post(request: Request, username: str = Form(""),
                   password: str = Form(""), password2: str = Form(""), csrf: str = Form(""), setup_code: str = Form("")):
        ip = _client_ip(request)
        username = username.strip()
        try:
            if not needs_bootstrap():
                return RedirectResponse("/admin/login", 303)
        except Exception:  # noqa: BLE001
            return db_error_page(request)
        if not _csrf_ok(request, csrf):
            return setup_page(request, "画面の有効期限が切れました。もう一度お試しください。", username)
        if _locked(ip):
            return setup_page(request, "時間をおいてお試しください。", username)
        if not SETUP_TOKEN or not _eq(setup_code, SETUP_TOKEN):
            _fails[ip].append(time.time())
            return setup_page(request, "初期設定コードが違います。", username)
        if not username or len(username) > 50:
            return setup_page(request, "ログインIDを入力してください。", username)
        if len(password) < MIN_PASSWORD_LEN:
            return setup_page(request, f"パスワードは{MIN_PASSWORD_LEN}文字以上にしてください。", username)
        if password != password2:
            return setup_page(request, "確認用のパスワードが一致しません。", username)
        with engine.begin() as conn:
            # 同時に2人が登録しようとしても、最初の1人だけが登録されるようにする
            conn.execute(text("LOCK TABLE admin_users IN EXCLUSIVE MODE"))
            if conn.execute(text("SELECT count(*) FROM admin_users")).scalar():
                return RedirectResponse("/admin/login", 303)
            conn.execute(text("INSERT INTO admin_users (username, password_hash) VALUES (:u, :h)"),
                         {"u": username, "h": hash_password(password)})
        state["has_admin"] = True
        _fails.pop(ip, None)
        log.warning("管理者「%s」を初期設定で登録しました（以後、初期設定画面は無効）", username)
        _start_session(request, username)
        return RedirectResponse("/admin/contacts?welcome=1", 303)

    # ── ログイン ──
    def login_page(request: Request, error: str = "", ok: str = "", user: str = ""):
        return _page("ログイン", f"""
<div class="login-wrap"><form class="login" method="post" action="/admin/login" autocomplete="on">
  {_LOGO}
  <h1>管理者ログイン</h1>
  <p class="sub">管理画面に入るには、ログインIDとパスワードを入力してください。</p>
  {_msg(error=error, ok=ok)}
  <input type="hidden" name="csrf" value="{_csrf(request)}">
  <label for="u">ログインID</label>
  <input id="u" name="username" required autocomplete="username" value="{escape(user)}">
  <label for="p">パスワード</label>
  <input id="p" name="password" type="password" required autocomplete="current-password">
  <button class="btn btn-primary" type="submit">ログイン</button>
  <a class="back" href="/">← ホームページに戻る</a>
</form></div>""")

    @router.get("/admin", include_in_schema=False)
    def admin_root(request: Request):
        return RedirectResponse("/admin/contacts" if current_admin(request) else "/admin/login", 303)

    @router.get("/admin/login", include_in_schema=False)
    def login_get(request: Request, out: str = ""):
        if current_admin(request):
            return RedirectResponse("/admin/contacts", 303)
        try:
            if needs_bootstrap():
                return RedirectResponse("/admin/setup", 303)
        except Exception:  # noqa: BLE001
            return db_error_page(request)
        return login_page(request, ok="ログアウトしました。" if out else "")

    @router.post("/admin/login", include_in_schema=False)
    def login_post(request: Request, username: str = Form(""), password: str = Form(""),
                   csrf: str = Form("")):
        ip = _client_ip(request)
        username = username.strip()
        if not _csrf_ok(request, csrf):
            return login_page(request, "画面の有効期限が切れました。もう一度お試しください。", user=username)
        if _locked(ip):
            return login_page(request, "ログインに続けて失敗したため、しばらく（15分ほど）ログインできません。")
        try:
            ok = check_login(username, password)
        except Exception:  # noqa: BLE001
            return db_error_page(request)
        if not ok:
            _fails[ip].append(time.time())
            return login_page(request, "ログインIDまたはパスワードが違います。", user=username)
        _fails.pop(ip, None)
        _start_session(request, username)
        return RedirectResponse("/admin/contacts", 303)

    @router.post("/admin/logout", include_in_schema=False)
    def logout(request: Request, csrf: str = Form("")):
        if _csrf_ok(request, csrf):
            request.session.clear()
        return RedirectResponse("/admin/login?out=1", 303)

    # ── パスワード変更 ──
    def password_page(request: Request, error: str = "", ok: str = ""):
        return _page("パスワード変更", admin_header(request, "/admin/password") + f"""
<div class="login-wrap" style="min-height:auto;padding-top:32px"><form class="login" method="post" action="/admin/password">
  <h1 style="margin-top:0">パスワード変更</h1>
  <p class="sub">ログイン中：{escape(current_admin(request))}</p>
  {_msg(error=error, ok=ok)}
  <input type="hidden" name="csrf" value="{_csrf(request)}">
  <label for="cur">今のパスワード</label>
  <input id="cur" name="current" type="password" required autocomplete="current-password">
  <label for="p">新しいパスワード<span class="hint">{MIN_PASSWORD_LEN}文字以上</span></label>
  <input id="p" name="password" type="password" required minlength="{MIN_PASSWORD_LEN}" autocomplete="new-password">
  <label for="p2">新しいパスワード（確認）</label>
  <input id="p2" name="password2" type="password" required minlength="{MIN_PASSWORD_LEN}" autocomplete="new-password">
  <button class="btn btn-primary" type="submit">変更する</button>
</form></div>""")

    @router.get("/admin/password", include_in_schema=False)
    def password_get(request: Request):
        if not current_admin(request):
            return RedirectResponse("/admin/login", 303)
        return password_page(request)

    @router.post("/admin/password", include_in_schema=False)
    def password_post(request: Request, current: str = Form(""), password: str = Form(""),
                      password2: str = Form(""), csrf: str = Form("")):
        user = current_admin(request)
        if not user:
            return RedirectResponse("/admin/login", 303)
        if not _csrf_ok(request, csrf):
            return password_page(request, "画面の有効期限が切れました。もう一度お試しください。")
        try:
            ensure_admin_table()
            with engine.connect() as conn:
                row = conn.execute(text("SELECT password_hash FROM admin_users WHERE username=:u"),
                                   {"u": user}).first()
        except Exception:  # noqa: BLE001
            return db_error_page(request)
        if row is None:
            return password_page(request, ".env の緊急用ログインのパスワードは、ここでは変更できません（.env を書き換えてください）。")
        if not verify_password(current, row[0]):
            return password_page(request, "今のパスワードが違います。")
        if len(password) < MIN_PASSWORD_LEN:
            return password_page(request, f"新しいパスワードは{MIN_PASSWORD_LEN}文字以上にしてください。")
        if password != password2:
            return password_page(request, "確認用のパスワードが一致しません。")
        with engine.begin() as conn:
            conn.execute(text("UPDATE admin_users SET password_hash=:h, updated_at=now() WHERE username=:u"),
                         {"h": hash_password(password), "u": user})
        return password_page(request, ok="パスワードを変更しました。")

    # ── お問い合わせ一覧 ──
    @router.get("/admin/contacts", include_in_schema=False)
    def contacts(request: Request, welcome: str = ""):
        if not current_admin(request):
            return RedirectResponse("/admin/login", 303)
        rows, err = [], ""
        try:
            ensure_contacts_table()
            with engine.connect() as conn:
                rows = conn.execute(text(
                    "SELECT * FROM contacts ORDER BY id DESC LIMIT 500")).mappings().all()
        except Exception:  # noqa: BLE001
            err = "データベースに接続できませんでした。しばらくしてから再読み込みしてください。"

        def row_html(r):
            created = r["created_at"].strftime("%Y/%m/%d %H:%M") if r["created_at"] else ""
            tags = "".join(f'<span class="tag">{escape(t)}</span>'
                           for t in (r["customer_type"], r["plan"]) if t)
            items = [("事務所名", r["company"]), ("メール", r["email"]),
                     ("電話", r["phone"]), ("事務所規模", r["monthly_volume"])]
            dl = "".join(
                f"<dt>{k}</dt><dd>" + (
                    f'<a href="mailto:{escape(v)}">{escape(v)}</a>' if k == "メール" else
                    f'<a href="tel:{escape(v)}">{escape(v)}</a>' if k == "電話" else escape(v)
                ) + "</dd>" for k, v in items if v)
            msg = f'<div class="message">{escape(r["message"])}</div>' if r["message"] else ""
            return (f'<article class="card"><div class="card-head"><b>{escape(r["name"])} 様</b>'
                    f'{tags}<span class="date">#{r["id"]}・{created}</span></div>'
                    f'<dl>{dl}</dl>{msg}</article>')

        if err:
            listing = f'<div class="empty">{escape(err)}</div>'
        elif not rows:
            listing = '<div class="empty">まだお問い合わせはありません。</div>'
        else:
            listing = '<div class="cards">' + "".join(row_html(r) for r in rows) + "</div>"
        hello = _msg(ok="管理者を登録しました。次回からは、このログインIDとパスワードでログインできます。") if welcome else ""

        return _page("お問い合わせ一覧", admin_header(request, "/admin/contacts") + f"""
<main>
  {hello}
  <h2>お問い合わせ一覧</h2>
  <p class="count">{len(rows)}件（新しい順・最大500件）</p>
  {listing}
</main>""")

    # 起動時、初期設定がまだならログで知らせる
    @router.on_event("startup")
    def announce_setup():
        if state.get("announced"):
            return
        state["announced"] = True
        try:
            if needs_bootstrap():
                log.warning("【管理画面】管理者が未登録です。/admin/login を開いて最初の管理者を登録してください")
        except Exception:  # noqa: BLE001
            pass

    return router
