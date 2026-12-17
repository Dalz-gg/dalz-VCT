# ChatGPT・Gemini で BOT を直す・設定するときの説明書（運営者向け）

Claude 以外の AI（ChatGPT・Gemini など）にも、BOT の操作・設定・編集を手伝ってもらうための手順です。
AI に渡す最初の文章は [AI_HANDOVER_PROMPT.md](AI_HANDOVER_PROMPT.md)、AI が読む説明書はリポジトリの一番上の [AGENTS.md](../AGENTS.md) です。

---

## まず: AI に頼む前に見分ける

| やりたいこと | どうするか |
| --- | --- |
| 機能の ON/OFF、通知のチャンネル、ショップの商品・値段、メンバーの FP の編集、投票、投稿 | **ダッシュボードで自分で操作**（コードの変更は要らない）。操作が分からなければ AI に聞く |
| FP・XP の量、デイリーの金額や時刻など「全サーバー共通の数字」 | AI にコードを直してもらう → GitHub でマージ → Restart |
| 新しい機能・見た目の変更・不具合の修正 | AI にコードを直してもらう → GitHub でマージ → Restart |
| トークン・API キーの追加や変更 | **自分で Portainer に入れる**（AI に値を見せない） |

---

## 絶対に守ること

- **トークン・API キー・パスワード・`.env` の中身を AI のチャットに貼らない。** AI に聞かれても貼らない。必要なのは「名前」だけです。
- **GitHub のリポジトリは公開**です。AI が書いたコードに、キーやサーバーのフォルダの場所が入っていないか、気になったら AI に「秘密の値が入っていないか確認して」と聞く。
- **`main` に直接コミットしない。** GitHub の画面で保存するときは、必ず「新しいブランチを作って Pull request」を選ぶ（下の手順）。`main` に入った内容は、Restart した瞬間に本番になります。
- Portainer のログを AI に貼るときは、トークンなどが写っていないか見てから貼る。

---

## やり方 A: チャットの AI（ChatGPT・Gemini アプリ）に頼む

AI は GitHub に書き込めないので、AI が作った内容を **自分で GitHub に貼り付けます**。

1. ChatGPT か Gemini で新しいチャットを開き、[AI_HANDOVER_PROMPT.md](AI_HANDOVER_PROMPT.md) の「最初に貼る文章」をコピーして貼る。
2. 続けて、やりたいことを書く（例: 「デイリーの FP を 100 から 150 にしたい」）。
3. AI に「どのファイルを見ればいいか」を聞かれたら、そのファイルを GitHub で開いて「Raw」を押し、表示された中身を全部コピーして貼る（リンクを読める AI ならリンクだけでもよい）。
4. AI が「このファイルをこの内容に変えてください」と出したら、下の「GitHub の Web 画面で直す」で反映する。

> AI が一部分だけを出してきたら、「ファイル全体を出して」と頼むと貼り間違いが減ります。

## やり方 B: GitHub につなげる AI に頼む

ChatGPT の **Codex**、Google の **Jules** などは、GitHub につなぐとリポジトリを読んで、自分でテストを動かし、Pull request（変更の提案）まで作れます。

1. その AI の画面で GitHub と連携し、リポジトリ `Dalz-gg/dalz-VCT` を選ぶ（画面の名前はサービスによって違い、変わることもあります）。
2. [AI_HANDOVER_PROMPT.md](AI_HANDOVER_PROMPT.md) の文章と、やりたいことを書いて頼む。
   - Codex は `AGENTS.md`、Gemini CLI は `GEMINI.md` を自動で読みます。
3. AI が Pull request を作ったら、下の「マージする」から先をやる。

---

## GitHub の Web 画面で直す（やり方 A のとき）

### 今あるファイルを書き換える

1. https://github.com/Dalz-gg/dalz-VCT を開き、変えるファイルを開く（例: `economy` → `config.py`）
2. 右上の **鉛筆マーク（Edit this file）** を押す
3. 中身を全部選んで（パソコンなら Ctrl+A）消し、AI が出したファイル全体を貼る
4. 右上の緑の **「Commit changes...」** を押す
5. 出てきた画面で
   - 「Commit message」に何を変えたかを短く書く（例: デイリーの FP を 150 に）
   - **「Create a new branch for this commit and start a pull request」を選ぶ**（「Commit directly to the main branch」は選ばない）
   - **「Propose changes」** を押す
6. 次の画面で **「Create pull request」** を押す

### 新しいファイルを足す

1. 足したいフォルダを開く（例: `cogs`）→ 右上の **「Add file」→「Create new file」**
2. 上の欄にファイル名（例: `my_feature.py`）、下に AI が出した中身を貼る
3. あとは上の 4〜6 と同じ

### いくつものファイルを変えるとき

1 つ目のファイルで Pull request を作ったら、**そのブランチのまま**残りのファイルも直します。
ブランチの切り替え: リポジトリのトップで左上の「main」と書かれたボタン → さっき作ったブランチ名を選ぶ → ファイルを開いて鉛筆 → 「Commit changes...」で **「Commit directly to the ○○ branch」**（さっきのブランチ）を選ぶ。

---

## マージする

1. GitHub → **Pull requests** → 作った Pull request を開く
2. 「Files changed」で、変わる場所が頼んだ内容と合っているかざっと見る（分からなければ、その画面の内容を AI に見せて確認してもらう）
3. 下の **「Squash and merge」→「Confirm squash and merge」** を押す

## 本番に反映する（Restart）

1. Portainer を開く → 左の **Containers**
2. `dalz-bot` の左のチェックを入れる → 上の **「Restart」**
3. 1〜2 分待ち、Discord で BOT がオンラインになったか、直したところが動くかを確かめる

- `.env`（キーや URL）を変えたときだけは Restart ではなく、**Stacks → スタックを開く → Editor → 「Update the stack」**。

## うまく動かないとき

1. Portainer → Containers → `dalz-bot` → **Logs** を開き、最後のほうに出ている赤い・英語のエラー（`Traceback` から下）をコピーする
2. **トークンなどが写っていないか確認してから**、AI に貼って「何が起きているか、どう直すか」を聞く
3. すぐ元に戻したいとき:
   1. GitHub → Pull requests → 上の「Closed」→ 原因の Pull request を開く
   2. 下のほうの **「Revert」** → 「Create pull request」→ 「Squash and merge」
   3. Portainer で `dalz-bot` を Restart

---

## AI への頼み方のコツ

- 1 回に 1 つのことを頼む（「デイリーの金額を変える」と「ショップに機能を足す」は別々に）。
- 「何をしたいか」と「なぜか」を書く。見た目の話ならスクリーンショットを付ける。
- 終わったら「Restart したあと、何を確かめればいい？」と聞く。
- 分からない言葉は「〇〇ってなに？」とそのまま聞いてよい。
