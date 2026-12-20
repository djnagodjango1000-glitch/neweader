# neweader

Firefox のタブと Android のホーム画面から、同じ購読を読み継ぐ個人用 RSS リーダーです。RSS・Atom、未読と既読、保存、OPML の取込と書出しに対応しています。最近の 500 件と保存済みは端末に保持し、オフライン中の既読・保存操作は再接続後に送信します。

## ローカルで起動

Python 3.11 以上を用意します。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
read -rs -p 'アプリのパスワード（16文字以上）: ' NEWEADER_PASSWORD
export NEWEADER_PASSWORD
.venv/bin/python server.py
```

ブラウザーで `http://127.0.0.1:3000` を開きます。初回ログイン後、公開 RSS・Atom の URL を入力するか、「移行と設定」から OPML を取り込みます。OPML が移すのは購読先とフォルダで、記事の状態や履歴は含みません。

## PC と Android から使う

- 両端末からアクセスできる HTTPS の URL を用意し、TLS を終端するリバースプロキシからサーバーへ転送します。サーバーは内部アドレスにバインドし、`--secure-cookie` を付けて起動します。公開する場合はリバースプロキシでログインへの試行回数も制限します。
- Firefox では通常のタブで、Android では同じ URL を Chrome で開きます。Chrome のメニューからアプリをインストールし、同じパスワードでログインします。インストール項目や表示名は Android の環境により異なります。
- 状態は SQLite に保存されます。既定は `data/neweader.sqlite3` で、永続ディスクを使います。移行・バックアップには、停止後にデータベースをコピーするか SQLite のオンラインバックアップを使います。
- フィードの取得はサーバーが行います。直接の外向き接続が制限された環境では、運用者が信頼する HTTPS プロキシを環境に設定したうえで、`NEWEADER_PROXY_FEED_HOSTS` に許可する正確な公開ホスト名をカンマ区切りで指定できます。通常の運用では設定不要です。
- フィードの本文はテキストとして表示します。配信元が抜粋のみ提供する場合は、原文リンクを使います。複数アカウント、Inoreader の既読・保存履歴の移行、全文抽出、通知、APK 配布は未対応です。

## 検証

```sh
.venv/bin/python -m unittest discover -s tests -v
```

調査対象と未確認点は [仕様調査](docs/RESEARCH.md)、操作と受け入れ条件は [製品仕様案](docs/PRODUCT-SPEC.md) にまとめています。
