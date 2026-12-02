# zeirishi-jidouka-homepage
税理士事務所向け業務自動化サービス。FastAPI + PostgreSQL。main push で本番デプロイ。
## 管理者初期設定
サーバーで次を実行して初期設定コードを取得（第三者に共有しない）。
```
cd ~/apps/zeirishi-jidouka-homepage
docker compose exec -T web cat /var/lib/zeirishi-secrets/setup-token
```
/admin/setup で初期設定コード、ログインID、12文字以上のパスワードを登録。登録後は初期設定不可。ADMIN_SETUP_TOKEN が設定されている場合はその値を使用。セッション署名キー・コードは専用永続ボリュームに保存。問い合わせは /admin/contacts に保存（メール通知未設定）。
## キジロボ
/admin/blog/kijirobo からこのサイト専用トークンを発行（表示は一度、DBにはハッシュのみ）。キジロボの投稿先でカスタムAPIを選び画面の設定を登録。
- POST /api/blog/posts
- POST /api/blog/posts/{{id}}/publish
- PATCH /api/blog/posts/{{id}}
- GET /api/blog/ping
- Authorization: Bearer {token}
- ID: id / URL: url
- 本文テンプレート: {"title": {{title}}, "body_html": {{body_html}}, "summary": {{summary}}, "status": {{status}}, "date": {{date}}, "category": {{category}}}
公開ブログ /blog、記事 /blog/{id}、最新記事 /api/blog/latest。HTMLはnh3で安全化。
料金は個別見積り。サービス名・提供主体・掲載機能・プライバシーポリシーは運営者が確認すること。
