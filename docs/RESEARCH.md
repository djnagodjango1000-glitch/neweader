# neweader の仕様調査

## 調査の範囲

PC の Firefox タブと Android のアプリから同じ購読を読み継ぐ、個人向け RSS リーダーを対象とする。最初に、Inoreader からの移行で失う可能性のあるデータと、端末間同期で壊れやすい操作を調べた。Android の配布形態と Inoreader で実際に利用中の機能は確認待ち。

## 確認した資料と採用候補

| 確認した資料 | 観察 | neweader の判断 |
| --- | --- | --- |
| [Read You の Android 画面](https://github.com/ReadYouApp/ReadYou) | 公開画像の購読一覧、記事一覧、記事詳細を確認。購読一覧はフォルダと件数を表示し、記事一覧は日付で区切られる。詳細では一覧より本文を優先している。 | スマホは画面単位で移動し、戻る操作で記事一覧の位置を復元する。PC では一覧と本文を並べ、スマホで使う操作名と状態表示を揃える。 |
| [Read You の機能一覧](https://github.com/ReadYouApp/ReadYou#features) と [Capy Reader](https://github.com/jocmp/capyreader) | Read You は OPML インポート・エクスポートや原文の全文抽出を掲載。Capy Reader ではサイトごとの全文取得に差があるとしている。 | フィードが配信する本文をまず表示し、原文へのリンクを常に用意する。全文抽出は必要性を確認してから設計する。 |
| [FreshRSS の対応クライアント表](https://github.com/FreshRSS/FreshRSS#apis--native-apps) と [Google Reader 互換 API の資料](https://github.com/FreshRSS/FreshRSS/blob/edge/docs/en/developers/06_GoogleReader_API.md) | 共通 API を使う Android クライアントでも、オフライン、保存、ラベル、購読管理の対応範囲が異なる。 | 既存クライアントを採用する場合は機能名だけで判断せず、再接続と逆方向の同期を実機で確認する。 |
| [BazQux の同期仕様](https://github.com/bazqux/bazqux-api#the-right-way-to-sync) | 古い記事の未読化・保存解除などは、記事公開時刻の差分を取るだけでは検出できない。 | 記事取得とユーザー操作の同期を分け、操作の変更順を表すサーバーカーソルを使う。 |
| [FreshRSS の取込実装](https://github.com/FreshRSS/FreshRSS/blob/edge/app/Controllers/importExportController.php) と [変更履歴](https://github.com/FreshRSS/FreshRSS/blob/edge/CHANGELOG.md) | OPML とは別に記事 JSON を扱う実装があり、Inoreader 由来のラベルへの対応履歴がある。また、条件付きの一括既読で操作範囲が広がる不具合の修正履歴がある。 | 購読の移行と記事状態の移行を別工程にする。一括既読は対象を表示し、同期や新着で対象が増えないようにする。 |
| [Miniflux の対応形式](https://github.com/miniflux/v2) | RSS・Atom・JSON Feed を購読し、OPML を入出力する。 | 初版は RSS 2.0 と Atom を対象にし、JSON Feed は利用中の購読に含まれる場合に追加する。 |
| [MDN の PWA インストール条件](https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/Guides/Making_PWAs_installable) と [SyncManager の互換性データ](https://github.com/mdn/browser-compat-data/blob/main/api/SyncManager.json) | Android ではブラウザーや端末によってインストール方法が異なる。Firefox は SyncManager に未対応。 | PC は通常の Firefox タブを対象とする。Android の暫定案は Chrome から HTTPS でインストールする PWA。アプリ再開・通信復帰・手動更新で同期する。 |

## Inoreader 固有の確認項目

第三者の互換 API と、末尾に記録した Inoreader の公式資料を確認した。ログイン後の画面とユーザーのエクスポートファイルは未確認。以下は現物と [公式ヘルプ](https://www.inoreader.com/knowledge-base)、[公式 API 資料](https://www.inoreader.com/developers/) で照合する。

| 優先度 | 対象 | 確認すること |
| --- | --- | --- |
| 最優先 | 購読・フォルダ | エクスポートメニューの場所。フォルダの階層、複数フォルダ所属、名称、並び順、非 RSS 購読が実ファイルに残るか。 |
| 最優先 | 既読・未読 | 既読履歴を取り出せるか。未読一覧が移行対象期間を網羅するか。記事の閲覧で既読になる条件と、未読に戻した記事の表示。 |
| 最優先 | 保存済み・タグ | ファイルまたは API で一覧と本文を取れるか。購読解除済みの保存記事、同一記事の複数タグ、記事 ID の対応方法。 |
| 高 | 記事表示 | フィード要約と全文の切替、原文を開いた際の既読動作、本文画像、表示設定。 |
| 高 | Android | オフラインに入る直前のダウンロード範囲、アプリ再起動後に読める範囲、機内モードから復帰したときの動作。 |
| 高 | PC | 未読と保存済みの切替、記事送り、キーボードショートカット、複数タブでの整合性。 |
| 利用有無で判断 | 検索、フィルター、ルール、通知、ニュースレター、サイト監視、ポッドキャスト | 使っている機能と頻度、代替を許容できるか、取り出せる設定とデータ。 |

### 移行の検証手順

1. 実データから機密情報や購読 URL の認証情報を除いた小さなサンプルを用意する。通常の購読、フォルダ、同一記事に複数タグ、購読解除済みの保存記事を含める。
2. 購読ファイル、記事ファイル、API の読み取りで得られる項目を別々に照合する。取得できない項目は移行結果に明示する。例えば既読履歴が得られない場合は、空白を「すべて既読」として解釈しない。
3. 取込前にフィード数、フォルダ数、取り込めない項目、重複候補を表示する。取込後にも実数を表示する。同じ入力を二度処理して増殖しないことを検証する。
4. 現行 Inoreader と neweader を並行運用し、代表的な購読で新着・保存・未読を照合する。移行の合否を確認できるまで元アカウントのデータを保持する。

## Mobbin で追加調査する項目

[Mobbin の Android 一覧](https://mobbin.com/discover/apps/android) と Reeder 5 の公開プレビューを確認した。次に調査する機会があれば、Android の記事一覧、長文リーダー、保存済み、インポート、通信不可を対象に、画面遷移、片手操作、状態の表示方法を比較する。Inoreader の収録は確認できていない。

## 追加調査で確認した仕様

### Mobbin

[Reeder 5 の iOS 版](https://mobbin.com/apps/reeder-5-ios-2e88f59a-5197-4435-9b82-3039c348aa89) の公開プレビューを確認した。外部サービスの一覧に、保存・アーカイブ、絞り込み、配信元という異なる分類がまとまっていた。neweader は日常的に切り替える未読・購読・保存済みを主要ナビゲーションに置き、フォルダと配信元は購読内にまとめた。公開プレビューから確認できたのは分類の構成まで。Android の実画面は前項の Read You の公開資料で照合した。

### Inoreader 公式資料

| 確認事項 | 製品への反映 |
| --- | --- |
| Inoreader は購読・既読・保存・ルールをアカウントで保持し、端末をまたいで表示する。 [同期とモバイル](https://www.inoreader.com/help/basic/syncing-mobile-apps) | 購読と記事状態を共有 DB に保存する。ルールは初版の対象外。 |
| モバイルの Pro オフライン機能はセクション単位で設定でき、オフライン操作は接続復帰時に送信される。 [オフライン](https://www.inoreader.com/help/pro/offline-mode) | 初版は直近 500 件と保存済みをキャッシュする方式。個別セクションの選択と画像の保存は後続候補。 |
| 保存には Read later、アーカイブなど複数の概念があり、Read later には読書位置がある。 [保存と後で読む](https://www.inoreader.com/help/basic/saved-read-later) | 初版の「保存済み」は単一の保存状態。既存の保存・アーカイブの種別や読書位置に互換性があると見なさない。 |
| 公式 API は記事の read と starred を別の状態として返し、ストリームに続きの取得方法がある。 [ストリーム](https://www.inoreader.com/developers/stream-contents) [記事 ID](https://www.inoreader.com/developers/item-ids) | 履歴移行を実装するなら状態別に抽出・照合し、継続ページを処理する。Read later の現行画面と starred の対応は実データで確かめる。 |
| API の OAuth にはアプリ登録が必要で、呼び出しに上限がある。 [OAuth](https://www.inoreader.com/developers/oauth) [利用制限](https://www.inoreader.com/developers/rate-limiting) | 移行専用アクセスの可否を利用アカウントで確かめてから API 経由の移行を実装する。OPML の移行で OAuth は不要。 |
| 表示方法の設定、スクロールで既読、全文取得、未読への戻し、範囲指定で一括既読がある。 [記事表示](https://www.inoreader.com/help/basic/article-view) | 初版では記事を開いた時だけ既読化し、明示的に未読に戻せる。全文と一括既読は利用頻度が分かった段階で扱う。 |

ブラウザーでのログイン後の Inoreader および Android 実機上の Inoreader は未検証。既読履歴、Read later とアーカイブ、全タグ、独自ソースの移行可否はユーザーの現行エクスポートで照合する必要がある。
