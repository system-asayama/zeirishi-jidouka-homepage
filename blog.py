# ブログ機能
#   公開ページ : /blog（記事一覧） /blog/{id}（記事）
#   管理画面   : /admin/blog（一覧） /admin/blog/new（新規） /admin/blog/{id}/edit（編集）
# 本文は Markdown で書く（# 見出し、**太字**、- 箇条書き、[文字](URL)、![説明](画像URL) など）。
# 安全のため本文中の HTML タグはそのまま文字として表示される（実行されない）。
import re
from datetime import date
from html import escape

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
import nh3
from markdown_it import MarkdownIt

import admin

SITE_NAME = "税理士事務所の自動化"
PER_PAGE = 10
TITLE_MAX, EXCERPT_MAX, BODY_MAX = 200, 300, 300_000
FORMAT_MARKDOWN, FORMAT_HTML = "markdown", "html"  # 管理画面で書いた記事 / キジロボから届いた記事

_md = MarkdownIt("commonmark", {"html": False, "breaks": True}).enable(["table", "strikethrough"])


def render_markdown(body: str) -> str:
    """Markdown → HTML（生の HTML は無効化。javascript: などの危険なリンクも無効）。"""
    return _md.render(body or "")


def sanitize_html(body: str) -> str:
    """キジロボなど外から届いた HTML を安全な形にする（script・onclick・javascript: などを除去）。"""
    return nh3.clean(body or "", link_rel="noopener noreferrer")


def render_post(body: str, fmt: str = FORMAT_MARKDOWN) -> str:
    return sanitize_html(body) if fmt == FORMAT_HTML else render_markdown(body)


def make_excerpt(body: str, limit: int = 110, fmt: str = FORMAT_MARKDOWN) -> str:
    html = render_post(body, fmt)
    html = re.sub(r"(?i)<br\s*/?>|</(p|li|h\d|blockquote|pre|tr|td|th)>", " ", html)  # 段落の区切りは空白に
    text = re.sub(r"<[^>]+>", "", html)  # 太字などの装飾タグは消すだけ
    text = re.sub(r"\s+", " ", text).strip()
    text = (text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
            .replace("&quot;", '"').replace("&#39;", "'"))
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def fmt_date(d) -> str:
    return d.strftime("%Y年%-m月%-d日") if d else ""


# ── 公開ページの見た目（ホームページと同じ配色） ──
_PUBLIC_CSS = """
:root{--navy:#0f2a4a;--ink:#1d2733;--muted:#5b6878;--line:#e3e8ef;--bg-soft:#f4f7fb;
--accent:#ff6a1a;--accent-dark:#e0560b;--accent-soft:#fff1e8}
*{box-sizing:border-box}
body{margin:0;font-family:"Noto Sans JP",system-ui,-apple-system,"Hiragino Sans","Yu Gothic",sans-serif;
color:var(--ink);background:#fff;line-height:1.9;-webkit-font-smoothing:antialiased}
a{color:var(--navy)}
img{max-width:100%;height:auto;border-radius:10px}
.container{max-width:1120px;margin:0 auto;padding:0 20px}
header.site{position:sticky;top:0;z-index:50;background:rgba(255,255,255,.95);backdrop-filter:blur(8px);border-bottom:1px solid var(--line)}
.header-inner{display:flex;align-items:center;justify-content:space-between;height:64px;gap:12px}
.logo{display:flex;align-items:center;gap:10px;text-decoration:none;font-weight:900;font-size:19px;color:var(--navy);white-space:nowrap}
.logo-mark{width:32px;height:32px;border-radius:9px;background:var(--accent);color:#fff;display:grid;place-items:center;font-size:17px}
.hnav{display:flex;align-items:center;gap:18px;font-size:14px;font-weight:500}
.hnav a{text-decoration:none;color:var(--ink);white-space:nowrap}
.btn{display:inline-flex;align-items:center;justify-content:center;padding:12px 24px;border-radius:999px;font-weight:700;
text-decoration:none;font-size:15px;white-space:nowrap}
.btn-primary{background:var(--accent);color:#fff!important;box-shadow:0 6px 18px rgba(255,106,26,.3)}
.btn-primary:hover{background:var(--accent-dark)}
.hnav .btn{padding:9px 18px;font-size:14px}
.page-head{background:var(--bg-soft);padding:48px 0 40px;border-bottom:1px solid var(--line)}
.eyebrow{display:inline-block;font-size:13px;font-weight:700;letter-spacing:.12em;color:var(--accent);margin-bottom:6px}
.page-head h1{margin:0;font-size:clamp(24px,3.6vw,34px);color:var(--navy);line-height:1.4;font-weight:900}
.page-head p{margin:8px 0 0;color:var(--muted)}
.list{display:grid;gap:18px;padding:40px 0 56px;max-width:820px;margin:0 auto}
.post-card{display:block;background:#fff;border:1px solid var(--line);border-radius:16px;padding:24px 26px;text-decoration:none;color:inherit;transition:.15s}
.post-card:hover{border-color:var(--accent);box-shadow:0 8px 24px rgba(15,42,74,.08)}
.post-card time{font-size:13px;color:var(--muted)}
.post-card h2{margin:4px 0 8px;font-size:20px;color:var(--navy);line-height:1.5}
.post-card p{margin:0;color:var(--muted);font-size:15px}
.empty{padding:56px 0;text-align:center;color:var(--muted)}
.pager{display:flex;justify-content:space-between;max-width:820px;margin:0 auto 56px;gap:12px}
.pager a{font-weight:700;text-decoration:none}
article.post{max-width:760px;margin:0 auto;padding:40px 0 24px}
article.post .meta{color:var(--muted);font-size:14px}
article.post h1{font-size:clamp(24px,4vw,34px);line-height:1.45;color:var(--navy);margin:6px 0 28px;font-weight:900}
.body{font-size:16.5px;word-wrap:break-word;overflow-wrap:anywhere}
.body h1,.body h2{font-size:22px;color:var(--navy);margin:44px 0 14px;padding-bottom:8px;border-bottom:2px solid var(--line)}
.body h3{font-size:19px;color:var(--navy);margin:32px 0 10px;padding-left:12px;border-left:4px solid var(--accent)}
.body h4{font-size:17px;margin:24px 0 8px}
.body p{margin:0 0 1.2em}
.body ul,.body ol{padding-left:1.4em;margin:0 0 1.2em}
.body blockquote{margin:0 0 1.2em;padding:12px 18px;background:var(--bg-soft);border-left:4px solid var(--line);color:var(--muted)}
.body code{background:var(--bg-soft);padding:2px 6px;border-radius:4px;font-size:.92em}
.body pre{background:var(--navy);color:#fff;padding:16px;border-radius:10px;overflow-x:auto}
.body pre code{background:none;padding:0}
.body table{border-collapse:collapse;width:100%;margin:0 0 1.2em;display:block;overflow-x:auto}
.body th,.body td{border:1px solid var(--line);padding:8px 12px;text-align:left}
.body th{background:var(--bg-soft)}
.body hr{border:0;border-top:1px solid var(--line);margin:32px 0}
.cta{max-width:760px;margin:16px auto 56px;background:var(--accent-soft);border-radius:18px;padding:28px 24px;text-align:center}
.cta h2{margin:0 0 6px;font-size:20px;color:var(--navy)}
.cta p{margin:0 0 18px;color:var(--muted);font-size:14px}
.back{display:inline-block;margin:0 0 8px;font-size:14px;text-decoration:none;color:var(--muted)}
footer.site{background:var(--navy);color:rgba(255,255,255,.8);padding:28px 0;font-size:13px}
.footer-inner{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}
footer.site a{color:inherit}
@media(max-width:640px){.hnav .hide-sm{display:none}.logo{font-size:16px}.logo-mark{width:28px;height:28px;font-size:15px}
.header-inner{height:58px}.post-card{padding:20px}.container{padding:0 16px}
.hnav{gap:12px}.hnav .btn{padding:8px 12px;font-size:13px}}
@media(max-width:420px){.logo{font-size:14px;gap:8px}}
@media(max-width:385px){.logo-text{display:none}}
"""


def public_page(title: str, body: str, description: str = "", canonical_path: str = "",
                og_type: str = "website") -> HTMLResponse:
    desc = escape(description or f"{SITE_NAME}のブログ。税理士事務所の業務効率化・AI・クラウド活用に役立つ情報をお届けします。")
    full_title = escape(f"{title}｜{SITE_NAME}")
    canon = f'<link rel="canonical" href="{escape(canonical_path)}">' if canonical_path else ""
    html = f"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{full_title}</title>
<meta name="description" content="{desc}">
<meta property="og:title" content="{full_title}">
<meta property="og:description" content="{desc}">
<meta property="og:type" content="{og_type}">
<meta property="og:site_name" content="{escape(SITE_NAME)}">
{canon}
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+JP:wght@400;500;700;900&display=swap" rel="stylesheet">
<style>{_PUBLIC_CSS}</style></head><body>
<header class="site"><div class="container header-inner">
  <a class="logo" href="/"><span class="logo-mark">自</span><span class="logo-text">{escape(SITE_NAME)}</span></a>
  <nav class="hnav"><a href="/" class="hide-sm">ホーム</a><a href="/#features" class="hide-sm">機能</a><a href="/blog">ブログ</a>
  <a href="/#contact" class="hide-sm">無料相談</a>
  <a href="/#contact" class="btn btn-primary">導入相談</a></nav>
</div></header>
{body}
<footer class="site"><div class="container footer-inner">
  <span>&copy; {date.today().year} {escape(SITE_NAME)}（運営：税理士法人OKS岡山）</span>
  <span><a href="/">ホーム</a> ・ <a href="/blog">ブログ</a> ・ <a href="/#contact">お問い合わせ</a> ・ <a href="/privacy">プライバシーポリシー</a></span>
</div></footer>
</body></html>"""
    return HTMLResponse(html)


# ── 管理画面の追加スタイル ──
_ADMIN_CSS = """<style>
.toolbar{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:18px;flex-wrap:wrap}
.btn-sm{padding:8px 14px;font-size:13px}
.btn-danger{background:#fff;color:#c62828;border:1px solid #f1c4c4}
.plist{display:grid;gap:10px}
.prow{background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px 18px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.prow .t{font-weight:700;color:var(--navy);flex:1;min-width:200px;text-decoration:none}
.prow .d{color:var(--muted);font-size:13px}
.st{font-size:12px;font-weight:700;padding:2px 10px;border-radius:999px}
.st.pub{background:#e6f7f0;color:#14a06f}.st.draft{background:#eef1f5;color:#5b6878}
.st.src{background:#eaf1fb;color:#1b3d66}
.editor{background:#fff;border:1px solid var(--line);border-radius:16px;padding:24px;display:grid;gap:16px}
.editor label{display:block;font-weight:700;font-size:14px;margin-bottom:6px}
.editor .hint{font-weight:400;color:var(--muted);font-size:12px;margin-left:6px}
.editor input[type=text],.editor input[type=date],.editor textarea,.editor select{width:100%;padding:12px 14px;border:1px solid #cdd5df;
border-radius:10px;font-size:16px;font-family:inherit;background:#fff;color:var(--ink)}
.editor textarea{min-height:420px;line-height:1.7;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,"Noto Sans JP",monospace;font-size:15px}
.editor textarea.ex{min-height:80px;font-family:inherit}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.actions{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.mdhelp{background:var(--bg);border-radius:10px;padding:12px 14px;font-size:13px;color:var(--muted)}
.mdhelp code{background:#fff;padding:1px 6px;border-radius:4px;color:var(--ink)}
.preview{background:#fff;border:1px dashed var(--line);border-radius:12px;padding:16px 18px}
@media(max-width:560px){.row2{grid-template-columns:1fr}.editor{padding:16px}}
</style>"""


def make_blog_router(engine) -> APIRouter:
    from sqlalchemy import text

    router = APIRouter()
    state = {"ready": False}

    def ensure_table():
        if state["ready"]:
            return
        with engine.begin() as conn:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS blog_posts (
                    id           SERIAL PRIMARY KEY,
                    title        TEXT NOT NULL,
                    body         TEXT NOT NULL DEFAULT '',
                    excerpt      TEXT NOT NULL DEFAULT '',
                    status       TEXT NOT NULL DEFAULT 'draft',
                    published_at DATE,
                    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
                    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
                )"""))
            # 後から足した列（既存のテーブルにも追加する）
            conn.execute(text("ALTER TABLE blog_posts ADD COLUMN IF NOT EXISTS body_format TEXT NOT NULL DEFAULT 'markdown'"))
            conn.execute(text("ALTER TABLE blog_posts ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'admin'"))
            conn.execute(text("ALTER TABLE blog_posts ADD COLUMN IF NOT EXISTS category TEXT NOT NULL DEFAULT ''"))
        state["ready"] = True

    # ── 公開ページ ──
    @router.get("/blog", include_in_schema=False)
    def blog_index(request: Request, page: int = 1):
        page = max(1, page)
        try:
            ensure_table()
            with engine.connect() as conn:
                total = conn.execute(text(
                    "SELECT count(*) FROM blog_posts WHERE status='published' AND published_at <= CURRENT_DATE")).scalar()
                rows = conn.execute(text(
                    "SELECT id, title, body, excerpt, published_at, body_format FROM blog_posts "
                    "WHERE status='published' AND published_at <= CURRENT_DATE "
                    "ORDER BY published_at DESC, id DESC LIMIT :n OFFSET :o"),
                    {"n": PER_PAGE, "o": (page - 1) * PER_PAGE}).mappings().all()
        except Exception:  # noqa: BLE001
            total, rows = 0, []
        cards = "".join(
            f'<a class="post-card" href="/blog/{r["id"]}"><time>{fmt_date(r["published_at"])}</time>'
            f'<h2>{escape(r["title"])}</h2><p>{escape(r["excerpt"] or make_excerpt(r["body"], fmt=r["body_format"]))}</p></a>'
            for r in rows) or '<div class="empty">まだ記事がありません。</div>'
        prev_l = f'<a href="/blog?page={page - 1}">← 新しい記事</a>' if page > 1 else "<span></span>"
        next_l = f'<a href="/blog?page={page + 1}">古い記事 →</a>' if page * PER_PAGE < total else "<span></span>"
        pager = f'<div class="pager">{prev_l}{next_l}</div>' if total > PER_PAGE else ""
        return public_page("ブログ", f"""
<section class="page-head"><div class="container"><span class="eyebrow">BLOG</span><h1>ブログ</h1>
<p>税理士事務所の業務効率化・AI・クラウド活用に役立つ情報をお届けします。</p></div></section>
<div class="container"><div class="list">{cards}</div>{pager}</div>""", canonical_path="/blog")

    @router.get("/blog/{post_id}", include_in_schema=False)
    def blog_post(request: Request, post_id: int, preview: str = ""):
        try:
            ensure_table()
            with engine.connect() as conn:
                r = conn.execute(text("SELECT * FROM blog_posts WHERE id=:i"), {"i": post_id}).mappings().first()
        except Exception:  # noqa: BLE001
            r = None
        visible = r is not None and r["status"] == "published" and r["published_at"] and r["published_at"] <= date.today()
        # 下書き・予約記事は、ログイン中の管理者だけがプレビューできる
        if r is not None and not visible and admin.current_admin(request):
            visible = True
        if not visible:
            resp = public_page("記事が見つかりません", """
<div class="container"><div class="empty"><p>お探しの記事は見つかりませんでした。</p>
<p><a href="/blog">ブログ一覧へ</a></p></div></div>""")
            resp.status_code = 404
            return resp
        note = "" if r["status"] == "published" and r["published_at"] and r["published_at"] <= date.today() else \
            '<p class="meta" style="color:#c62828;font-weight:700">※ 下書き（または公開日前）のため、管理者にだけ表示されています</p>'
        resp = public_page(r["title"], f"""
<div class="container"><article class="post">
  <a class="back" href="/blog">← ブログ一覧</a>
  {note}
  <div class="meta"><time>{fmt_date(r["published_at"])}</time></div>
  <h1>{escape(r["title"])}</h1>
  <div class="body">{render_post(r["body"], r["body_format"])}</div>
</article>
<section class="cta"><h2>税理士事務所の業務を、もっと効率的に。</h2>
<p>顧問先管理、資料収集、会計連携、AIによる業務支援についてご相談ください。</p>
<a class="btn btn-primary" href="/#contact">無料で相談する</a></section></div>""",
            description=r["excerpt"] or make_excerpt(r["body"], 120, r["body_format"]),
            canonical_path=f"/blog/{r['id']}", og_type="article")
        if note:
            resp.headers["X-Robots-Tag"] = "noindex"
            resp.headers["Cache-Control"] = "no-store"
        return resp

    # ── 管理画面 ──
    def need_login(request: Request):
        return None if admin.current_admin(request) else RedirectResponse("/admin/login", 303)

    @router.get("/admin/blog", include_in_schema=False)
    def admin_blog_list(request: Request, msg: str = ""):
        if (r := need_login(request)):
            return r
        try:
            ensure_table()
            with engine.connect() as conn:
                rows = conn.execute(text(
                    "SELECT id, title, status, published_at, updated_at, source FROM blog_posts "
                    "ORDER BY COALESCE(published_at, created_at::date) DESC, id DESC")).mappings().all()
            err = ""
        except Exception:  # noqa: BLE001
            rows, err = [], "データベースに接続できませんでした。"
        notice = {"saved": "保存しました。", "deleted": "削除しました。"}.get(msg, "")
        today = date.today()

        def status_badge(r):
            if r["status"] != "published":
                return '<span class="st draft">下書き</span>'
            if r["published_at"] and r["published_at"] > today:
                return '<span class="st draft">公開予約</span>'
            return '<span class="st pub">公開中</span>'

        def source_badge(r):
            return '<span class="st src">キジロボ</span>' if r["source"] == "kijirobo" else ""

        items = "".join(
            f'<div class="prow">{status_badge(r)}{source_badge(r)}<a class="t" href="/admin/blog/{r["id"]}/edit">{escape(r["title"])}</a>'
            f'<span class="d">{fmt_date(r["published_at"]) or "日付なし"}</span>'
            f'<a class="btn btn-ghost btn-sm" href="/blog/{r["id"]}" target="_blank" rel="noopener">表示</a>'
            f'<a class="btn btn-ghost btn-sm" href="/admin/blog/{r["id"]}/edit">編集</a></div>'
            for r in rows)
        listing = f'<div class="empty">{escape(err)}</div>' if err else (
            f'<div class="plist">{items}</div>' if rows else
            '<div class="empty">まだ記事がありません。「新しい記事を書く」から作成できます。</div>')
        return admin._page("ブログ", _ADMIN_CSS + admin.admin_header(request, "/admin/blog") + f"""
<main>
  {admin._msg(ok=notice)}
  <div class="toolbar"><div><h2>ブログ記事</h2><p class="count" style="margin:0">{len(rows)}件</p></div>
  <div class="actions"><a class="btn btn-ghost" href="/admin/blog/kijirobo">キジロボ連携</a>
  <a class="btn btn-ghost" href="/blog" target="_blank" rel="noopener">ブログを見る</a>
  <a class="btn btn-primary" href="/admin/blog/new">＋ 新しい記事を書く</a></div></div>
  {listing}
</main>""")

    def editor_page(request: Request, post: dict, error: str = "", preview_html: str = ""):
        pid = post.get("id")
        action = f"/admin/blog/{pid}/edit" if pid else "/admin/blog/new"
        st = post.get("status", "draft")
        pdate = post.get("published_at") or ""
        if isinstance(pdate, date):
            pdate = pdate.isoformat()
        delete_form = f"""<form method="post" action="/admin/blog/{pid}/delete"
  onsubmit="return confirm('この記事を削除します。元に戻せません。よろしいですか？')">
  <input type="hidden" name="csrf" value="{admin._csrf(request)}">
  <button class="btn btn-danger btn-sm" type="submit">この記事を削除</button></form>""" if pid else ""
        preview = f'<div><label>プレビュー</label><div class="preview body">{preview_html}</div></div>' if preview_html else ""
        fmt = post.get("body_format") or FORMAT_MARKDOWN
        is_html = fmt == FORMAT_HTML
        body_label = ('本文<span class="hint">キジロボから届いた記事のため HTML で編集します（危険なタグは表示時に取り除かれます）</span>'
                      if is_html else '本文<span class="hint">Markdown で書けます</span>')
        return admin._page("記事の編集" if pid else "新しい記事", _ADMIN_CSS + admin.admin_header(request, "/admin/blog") + f"""
<main>
  <div class="toolbar"><h2>{"記事の編集" if pid else "新しい記事"}</h2>
  <a class="btn btn-ghost btn-sm" href="/admin/blog">← 記事一覧へ</a></div>
  {admin._msg(error=error)}
  <form class="editor" method="post" action="{action}">
    <input type="hidden" name="csrf" value="{admin._csrf(request)}">
    <input type="hidden" name="body_format" value="{escape(fmt)}">
    <div><label for="title">タイトル</label>
      <input type="text" id="title" name="title" required maxlength="{TITLE_MAX}" value="{escape(post.get("title", ""))}"></div>
    <div class="row2">
      <div><label for="status">公開状態</label>
        <select id="status" name="status">
          <option value="draft"{" selected" if st != "published" else ""}>下書き（非公開）</option>
          <option value="published"{" selected" if st == "published" else ""}>公開する</option>
        </select></div>
      <div><label for="published_at">公開日<span class="hint">空なら公開時に今日の日付。未来の日付なら予約公開</span></label>
        <input type="date" id="published_at" name="published_at" value="{escape(str(pdate))}"></div>
    </div>
    <div><label for="body">{body_label}</label>
      <textarea id="body" name="body" maxlength="{BODY_MAX}">{escape(post.get("body", ""))}</textarea></div>
    <div class="mdhelp" {"hidden" if is_html else ""}>書き方：<code>## 見出し</code> <code>### 小見出し</code> <code>**太字**</code>
      <code>- 箇条書き</code> <code>1. 番号付き</code> <code>[リンク文字](https://...)</code>
      <code>![画像の説明](画像のURL)</code> <code>&gt; 引用</code>　改行はそのまま反映されます。</div>
    <div><label for="excerpt">一覧に出す紹介文<span class="hint">任意。空なら本文の最初から自動で作ります</span></label>
      <textarea class="ex" id="excerpt" name="excerpt" maxlength="{EXCERPT_MAX}">{escape(post.get("excerpt", ""))}</textarea></div>
    {preview}
    <div class="actions">
      <button class="btn btn-primary" type="submit" name="op" value="save">保存する</button>
      <button class="btn btn-ghost" type="submit" name="op" value="preview">プレビュー</button>
    </div>
  </form>
  <div style="margin-top:16px">{delete_form}</div>
</main>""")

    def parse_form(title, body, excerpt, status, published_at, body_format=FORMAT_MARKDOWN):
        post = {"title": title.strip()[:TITLE_MAX], "body": body[:BODY_MAX],
                "body_format": FORMAT_HTML if body_format == FORMAT_HTML else FORMAT_MARKDOWN,
                "excerpt": excerpt.strip()[:EXCERPT_MAX],
                "status": "published" if status == "published" else "draft", "published_at": None}
        if not post["title"]:
            return post, "タイトルを入力してください。"
        if published_at.strip():
            try:
                post["published_at"] = date.fromisoformat(published_at.strip())
            except ValueError:
                return post, "公開日の形式が正しくありません。"
        if post["status"] == "published" and post["published_at"] is None:
            post["published_at"] = date.today()
        return post, ""

    @router.get("/admin/blog/new", include_in_schema=False)
    def admin_blog_new(request: Request):
        if (r := need_login(request)):
            return r
        return editor_page(request, {})

    @router.post("/admin/blog/new", include_in_schema=False)
    def admin_blog_create(request: Request, title: str = Form(""), body: str = Form(""),
                          excerpt: str = Form(""), status: str = Form("draft"),
                          published_at: str = Form(""), op: str = Form("save"), csrf: str = Form(""),
                          body_format: str = Form(FORMAT_MARKDOWN)):
        if (r := need_login(request)):
            return r
        post, err = parse_form(title, body, excerpt, status, published_at, body_format)
        if not admin._csrf_ok(request, csrf):
            return editor_page(request, post, "画面の有効期限が切れました。もう一度「保存する」を押してください。")
        if op == "preview":
            return editor_page(request, post, err, render_post(post["body"], post["body_format"]))
        if err:
            return editor_page(request, post, err)
        ensure_table()
        with engine.begin() as conn:
            new_id = conn.execute(text(
                "INSERT INTO blog_posts (title, body, excerpt, status, published_at, body_format) "
                "VALUES (:title, :body, :excerpt, :status, :published_at, :body_format) RETURNING id"), post).scalar()
        return RedirectResponse(f"/admin/blog?msg=saved#p{new_id}", 303)

    @router.get("/admin/blog/{post_id}/edit", include_in_schema=False)
    def admin_blog_edit(request: Request, post_id: int):
        if (r := need_login(request)):
            return r
        ensure_table()
        with engine.connect() as conn:
            row = conn.execute(text("SELECT * FROM blog_posts WHERE id=:i"), {"i": post_id}).mappings().first()
        if row is None:
            return RedirectResponse("/admin/blog", 303)
        return editor_page(request, dict(row))

    @router.post("/admin/blog/{post_id}/edit", include_in_schema=False)
    def admin_blog_update(request: Request, post_id: int, title: str = Form(""), body: str = Form(""),
                          excerpt: str = Form(""), status: str = Form("draft"),
                          published_at: str = Form(""), op: str = Form("save"), csrf: str = Form(""),
                          body_format: str = Form(FORMAT_MARKDOWN)):
        if (r := need_login(request)):
            return r
        post, err = parse_form(title, body, excerpt, status, published_at, body_format)
        post["id"] = post_id
        if not admin._csrf_ok(request, csrf):
            return editor_page(request, post, "画面の有効期限が切れました。もう一度「保存する」を押してください。")
        if op == "preview":
            return editor_page(request, post, err, render_post(post["body"], post["body_format"]))
        if err:
            return editor_page(request, post, err)
        ensure_table()
        with engine.begin() as conn:
            conn.execute(text(
                "UPDATE blog_posts SET title=:title, body=:body, excerpt=:excerpt, status=:status, "
                "published_at=:published_at, body_format=:body_format, updated_at=now() WHERE id=:id"), post)
        return RedirectResponse("/admin/blog?msg=saved", 303)

    @router.post("/admin/blog/{post_id}/delete", include_in_schema=False)
    def admin_blog_delete(request: Request, post_id: int, csrf: str = Form("")):
        if (r := need_login(request)):
            return r
        if admin._csrf_ok(request, csrf):
            ensure_table()
            with engine.begin() as conn:
                conn.execute(text("DELETE FROM blog_posts WHERE id=:i"), {"i": post_id})
        return RedirectResponse("/admin/blog?msg=deleted", 303)

    router.ensure_table = ensure_table  # キジロボ連携（blog_api.py）から使う
    return router

