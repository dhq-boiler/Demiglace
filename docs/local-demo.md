# Try a review locally

[日本語](#日本語) · [Back to the README](../README.md)

See how a developer report, an independent check and your decision differ. One sample issue uses the normal Web UI and a separate scripted MCP reviewer. All notes are synthetic. The script tests a small in-memory retry model. No AI account, provider, cloud instance or real phone is involved.

## Start

Use Python 3.10 or newer, local Docker with Linux containers, and Compose 2.24.4 or newer. Run the command from a trusted checkout in a private terminal. The first build downloads dependencies and images, including a pinned Nginx TCP relay. The generated services listen on a temporary IPv4 loopback port. Do not enter real data, connect an agent, expose the port or share terminal output.

```sh
python ops/demo.py start
```

1. Open the printed issue link. Compare its HTTPS certificate SHA-256 fingerprint with the terminal value **before** using the sample personal key. If they differ, stop. Use the temporary local certificate for this origin only. Sign in with the key shown next to **alex**. Select **EN** in preferences if needed.
2. **2/3** · Open **Read evidence** and expand the third check. Both online tests passed. The simulated phone stayed online. Choose **Send back with a reason**, explain what needs testing, then confirm.
3. In the same checkout run `python ops/demo.py next`. Reload the issue. If the port changed, open the newly printed link. **3/3** · Look at the reconnect result and compare the previous report. Choose **Decide whether to accept** and confirm your decision with a reason. A passing report leaves the issue in review until you decide.
4. **Timeline** shows the issue, developer updates, reviews and your decisions in sequence. Each review uses a short-lived key limited to this issue and revokes it after use.

For a slower walkthrough use `python ops/demo.py start --steps` on a fresh sample. You start with the filed issue. Run `python ops/demo.py next` and reload after each step to see the implementation report and then the independent check. Repeat those two steps after sending it back. To start in Japanese add `--lang ja` on first start. Switching the UI language leaves the sample content intact.

**Timing example.** With build caches and base images already present, a Windows machine running Linux containers took 38.8 seconds to start a new sample, including its first review, and 11.0 seconds to resume a paused sample. Both measurements end at the printed link. Downloads and the time you spend reading the evidence are separate.

## Pause, resume or erase

| Command | Effect |
| --- | --- |
| `python ops/demo.py stop` | Stop only the sample. Its named volumes and keys remain. |
| `python ops/demo.py start` | Resume this checkout's sample and print its current link, certificate fingerprint and key. |
| `python ops/demo.py reset --confirm notes` | Permanently remove this checkout's sample containers, volumes, network and locally built sample images. |

**Recovery.** Use the same checkout path and local Docker context. If a build is interrupted, check free space, Docker and network access for downloads, then run start again. If a check stops, use next to continue. Reopen the latest link if a session expires. If initial account creation was interrupted or the sample was edited outside its guided steps, reset only this sample and start again. An unexpected owner label stops the script. Leave that resource intact and try a fresh clone in a different directory. Never use a global Docker prune for this.

## 日本語

実装者の報告と、別の担当による根拠の確認を見比べ、最後に自分で受け入れを判断する演習です。課題は1件で、メモはすべて架空です。検証役は通常のMCP経由で、メモリ上に作った保存処理の再試行を調べます。実際のAI契約、クラウド環境、実機は使いません。

### 起動と試し方

Python 3.10以降、Linuxコンテナが動作するローカルDocker、Compose 2.24.4以降が必要です。取得したリポジトリの直下で、ほかの人に見えない端末を使います。初回は依存関係とイメージを取得します。接続先はこのPC内の一時ポートです。実データや外部サービスを登録せず、端末の出力やポートを共有しないでください。

```sh
python ops/demo.py start --lang ja
```

1. 表示された課題のリンクを開き、HTTPS証明書のSHA-256指紋と端末の表示が一致することを確認します。一致しない場合は中止してください。証明書の例外はこの接続だけに限定し、alex の横に表示された演習用の個人キーでログインします。
2. **2/3** 「根拠を読む」で3件目を開きます。オンラインの2件は充足していますが、再接続は未確認です。「理由を添えて差し戻す」で不足している試験を書いて確定します。
3. 端末で `python ops/demo.py next` を実行し、画面を再読み込みします。ポートが変わったら新しいリンクを使います。**3/3** 再接続後の件数を前回と比べます。「受け入れを判断」で内容を確認し、納得できたら理由を添えて完了します。検証の合格だけで完了にはなりません。
4. 「タイムライン」で起票から実装報告、検証、差し戻し、再検証、判断までを確認します。検証用のキーはこの課題に限定し、検証後に失効させます。

起票時点から体験するには初回に `python ops/demo.py start --lang ja --steps` を使います。`python ops/demo.py next` のたびに再読み込みして、実装報告、独立検証の順に進めます。差し戻した後も同様に2段階です。サンプル本文の言語は初回に決まり、画面の言語はプリファレンスで切り替えられます。

**所要時間の一例**　WindowsでLinuxコンテナを使用し、ビルドキャッシュと基礎イメージがある状態で、起動からリンク表示までを計測しました。新しい環境の作成と初回検証は38.8秒、停止後の再開は11.0秒です。初回ダウンロードや、人が根拠を読む時間は含みません。

### 停止・復旧

| 操作 | 実行するコマンド |
| --- | --- |
| データを保持して演習だけを停止 | `python ops/demo.py stop` |
| 同じ場所で再開し、接続先・指紋・キーを再表示 | `python ops/demo.py start --lang ja` |
| この演習のコンテナ、保存領域、ネットワーク、専用ビルドイメージを消去 | `python ops/demo.py reset --confirm notes` |

同じフォルダーとローカルのDockerコンテキストで再開します。起動失敗時はDocker、空き容量、イメージ取得の通信を確認し、起動を再試行してください。検証中の中断は next で再開できます。初回のアカウント作成中に中断した場合や、手順外の編集で演習が続けられない場合は、演習専用の初期化後に起動します。所有情報の不一致で停止した場合、その資源はそのまま残し、別の場所に取得したリポジトリで試してください。

初見の利用者を観察する場合は、別の課題を使う[進行役用の手順](first-use.md)を参照してください。
