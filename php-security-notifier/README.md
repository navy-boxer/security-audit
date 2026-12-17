# php-security-notifier

php.net と AWS（Amazon Linux のセキュリティアドバイザリ／AWS セキュリティ速報）の新着情報を、Discord のチャンネルに通知する仕組みです。

## 何を監視するか（feeds.json）

| 名前 | 内容 | 絞り込み | 初期状態 |
|---|---|---|---|
| php.net ニュース | PHP 公式のお知らせ（リリース、セキュリティ予告など） | なし | 有効 |
| ALAS Amazon Linux 2023 (PHP) | Amazon Linux 2023 のアドバイザリ | タイトルのパッケージ名が php で始まるものだけ | 有効 |
| AWS Security Bulletins | AWS 全体のセキュリティ速報 | なし（週に数件程度） | 有効 |
| ALAS Amazon Linux 2 (PHP) | Amazon Linux 2 のアドバイザリ | php を含むもの | **無効**（AL2 のサーバーがあれば `"enabled": true` に変更） |

- 新しい記事だけを通知します。通知済みの記事は `state.json` に記録されます。
- **初回の実行では通知しません**。その時点の記事を「既読」として記録し、Discord に「監視を開始しました」と投稿します。
- あるフィードが6回続けて取得できなかったときは、Discord に警告を投稿します。
- フィードの中身は外部のデータなので、`@everyone` などのメンションは無効化して投稿します。

---

## 共通の準備：Discord の Webhook URL を作る

1. Discord で通知を流したいチャンネルの **歯車アイコン（チャンネルの編集）** を開きます。
2. **連携サービス** → **ウェブフック** → **新しいウェブフック** を押します。
3. 名前を「セキュリティ通知」などに変えて、**ウェブフックURLをコピー** を押します。
4. このURLは **パスワードと同じ扱い** にしてください。知っている人は誰でもそのチャンネルに投稿できます。
   チャットや資料に貼らない、GitHub のファイルに書かない、が原則です。漏れたら Webhook を削除して作り直します。

> MonitoRSS と同じチャンネルに流すと、同じお知らせが2回届きます。別のチャンネルにするか、どちらか一方を止めてください。

---

## 方法A：GitHub Actions で動かす（PC の電源に関係なく動く）

### 料金について（先に確認）

| リポジトリの種類 | Actions の利用料 | おすすめの間隔 |
|---|---|---|
| **公開（Public）** | 無料 | 5分（設定済み） |
| 非公開（Private）・無料プラン | 月 2,000 分まで無料 | **5分間隔だと無料枠を超えます**。30分以上に変更してください |

- 5分ごとだと月に約 8,600 回実行されます。非公開リポジトリでは1回ごとに最低1分として数えられるため、無料枠に収まりません。
- このリポジトリに入るのは、スクリプトと公開フィードの記録だけです。Webhook URL は「Secrets」に保存するので、公開リポジトリにしても URL は見えません。
- 会社の GitHub で使う場合は、公開リポジトリを作ってよいか社内ルールを確認してください。

### 手順

1. **GitHub にリポジトリを作る**
   GitHub にログイン → 右上の「＋」→ **New repository**。名前は `php-security-notifier` など。
   公開／非公開を選び（上の表を参照）、**Create repository** を押します。

2. **ファイルをアップロードする**
   作ったリポジトリの画面で **uploading an existing file** を押し、この zip を展開したフォルダの **中身をすべて** ドラッグします。
   - `.github` フォルダは隠しフォルダなので、Mac の Finder では見えないことがあります。Finder で **⌘＋Shift＋.（ピリオド）** を押すと表示されます。
   - `.github/workflows/notify.yml` が入っていないと自動実行されません。アップロード後、リポジトリに `.github/workflows/notify.yml` があるか確認してください。
   - 画面下の **Commit changes** を押します。

   （git を使える場合）
   ```bash
   cd php-security-notifier
   git init && git add . && git commit -m "init"
   git branch -M main
   git remote add origin https://github.com/<あなたのアカウント>/php-security-notifier.git
   git push -u origin main
   ```

3. **Webhook URL を Secrets に登録する**
   リポジトリの **Settings** → **Secrets and variables** → **Actions** → **New repository secret**
   - Name：`DISCORD_WEBHOOK_URL`
   - Secret：コピーした Webhook URL
   - **Add secret** を押します。

4. **Actions に書き込みを許可する**
   **Settings** → **Actions** → **General** → 下のほうの **Workflow permissions** で
   **Read and write permissions** を選んで **Save**。
   （通知済みの記録 `state.json` を保存するために必要です）

5. **初回を手動で実行する**
   リポジトリの **Actions** タブ → 左の「PHP / AWS セキュリティ情報の監視」→ **Run workflow** → **Run workflow**。
   - Actions タブで「ワークフローを有効にしますか」と聞かれたら、有効にしてください。
   - 1分ほどで緑のチェックになり、Discord に「✅ ○○の監視を開始しました」が3件届けば成功です。
   - リポジトリに `state.json` が追加されていることも確認してください。

6. **あとは自動**
   以降は5分ごとに自動で実行されます。新しいお知らせがあると Discord に投稿されます。

### 間隔を変えたいとき
`.github/workflows/notify.yml` の次の行を編集します（GitHub の画面上で鉛筆アイコンから編集できます）。
```yaml
    - cron: "*/5 * * * *"    # 5分ごと
    - cron: "*/30 * * * *"   # 30分ごと（非公開リポジトリならこちら）
```

### 知っておいてほしいこと
- GitHub が混んでいると、実行が数分〜数十分遅れることがあります。きっちり5分ごとになるとは限りません。
- 公開リポジトリで **60日間リポジトリに動きがない** と、定期実行が自動で止まることがあります。
  GitHub からメールが来たら、Actions タブで再度有効にしてください。
- 実行が失敗すると、GitHub から失敗のメールが届きます（アカウントの通知設定による）。

---

## 方法B：自分の Mac で動かす（PC が起きている間だけ動く）

- Mac がスリープ中や電源オフの間は確認されません。起きたあとに次の実行で追いつきます。
- 料金はかかりません。間隔は自由に短くできます（短くしすぎるとサイトに負荷をかけるので5分程度を推奨）。

### 手順（ターミナルで実行）

1. **フォルダを置く**
   zip を展開した `php-security-notifier` フォルダを、ホームフォルダ直下など **場所を変えない所** に置きます。
   （例：`/Users/<あなたの名前>/php-security-notifier`。デスクトップや「書類」は避けたほうが無難です。
   macOS の保護で、launchd から読めないことがあります）

2. **ターミナルを開いてフォルダに移動**
   ```bash
   cd ~/php-security-notifier
   ```

3. **Webhook URL を保存する**（URL の部分を自分のものに置き換え）
   ```bash
   printf '%s\n' 'https://discord.com/api/webhooks/xxxx/yyyy' > mac/webhook_url.txt
   chmod 600 mac/webhook_url.txt
   ```

4. **動作確認（テスト投稿）**
   ```bash
   bash mac/run.sh --test
   ```
   Discord に「🔔 テスト投稿です」が届けば OK です。
   初めて `python3` を使う Mac では「コマンドライン・デベロッパツールをインストールしますか」と聞かれます。
   インストールしてから、もう一度実行してください。

5. **初回の実行**（既存の記事を既読にする）
   ```bash
   bash mac/run.sh
   ```
   「✅ ○○の監視を開始しました」が3件届きます。

6. **5分ごとの自動実行を登録する**
   ```bash
   sed "s#__PROJECT_DIR__#$PWD#g" mac/com.example.security-notifier.plist \
     > ~/Library/LaunchAgents/com.example.security-notifier.plist
   launchctl load ~/Library/LaunchAgents/com.example.security-notifier.plist
   ```

7. **動いているか確認する**
   ```bash
   launchctl list | grep security-notifier   # 行が表示されれば登録済み
   tail -n 20 mac/notifier.log               # 実行ログ（5分ごとに追記される）
   ```

### 止めたいとき
```bash
launchctl unload ~/Library/LaunchAgents/com.example.security-notifier.plist
rm ~/Library/LaunchAgents/com.example.security-notifier.plist
```

### フォルダを移動したとき
手順6の「止めたいとき」で一度止めてから、新しい場所で手順6をやり直してください。

---

## よくある調整

### 監視するフィードを増やす・止める
`feeds.json` を編集します。
- 止める：その項目の `"enabled"` を `false` に
- Amazon Linux 2 も見る：「ALAS Amazon Linux 2 (PHP)」の `"enabled"` を `true` に
  （この URL は動作未確認です。取得に失敗すると6回目で Discord に警告が出ます）
- 絞り込み：`include_title_patterns` に、タイトルと照合する正規表現を書きます。空なら全件通知します。

AWS Security Bulletins を PHP と Amazon Linux 関係だけにしたい場合の例：
```json
"include_title_patterns": ["PHP", "Amazon Linux"]
```

### 何も届かないとき
1. `--test` でテスト投稿が届くか（方法B）、Actions の実行ログにエラーがないか（方法A）を確認
2. Webhook を作り直した場合は、Secrets（方法A）か `mac/webhook_url.txt`（方法B）を新しい URL に更新
3. Discord のチャンネルがミュートになっていないか確認
4. `state.json` を削除すると、次の実行が「初回」扱いになり、監視を最初からやり直せます

## ファイル構成
```
php-security-notifier/
├── notifier.py                 本体（Python 3.8 以上、標準ライブラリのみ）
├── feeds.json                  監視するフィードの設定
├── state.json                  通知済みの記録（初回実行で自動作成）
├── .github/workflows/notify.yml  GitHub Actions の設定（方法A）
├── mac/run.sh                  Mac での実行用（方法B）
├── mac/com.example.security-notifier.plist  Mac の自動実行設定（方法B）
└── .gitignore                  Webhook URL やログを GitHub に上げないための設定
```
