# クラウド Windows 実行基盤の再利用範囲と共通契約

2026-12-27 ｜ [要件 F10・C01〜C06・A07〜A09・A13](../requirements.md) ｜ WBS boundary

**採用するのは Windows 内の操作・観測の仕組み。** 課題、権限、手順、試行、証跡、監査は Demiglace に集約する。Windows VM は一試行専用。WinDesktopAppOnCloud の単独サービス、既存の顧客管理、課金機構は起動しない。ローカル評価版のまま設計を先行し、一般公開の保留を維持する。

既定は無効。3社とも未実証、実課金・自動選択は不可。本決定ではクラウド接続、鍵の取得、既存サービスの改修、第三者コードの取り込みを行っていない。

## 1　Windows 側

調査対象は隣接リポジトリ WinDesktopAppOnCloud の `0c27efa1ea5741b79c40870b39159b1f69454649`。以下のパスと行番号は同版基準。作業中の設定変更を移植しない。

|既存の資産|採用方法|利用を止める条件|
|---|---|---|
|docs/adr/0002-session-0-and-session-1-split.md、SandboxAgent、DesktopHelper|Session 0 は認証・実行制御、操作は割り当てた対話セッションで行う。番号1を固定しない。起動ごとに利用者、デスクトップ、DPI、対象窓、試験入力と画像を照合する。|画面ロック、暗転、対象不一致、別セッションへの切替。操作と録画を中断する。|
|DesktopHelper/Services/DesktopSessionService.cs、WindowCapture.cs、WinDesktopMcp/Tools/DesktopTools.cs|UIツリー、要素の一意検索と操作、対象窓の画像差分を許可済み手順に限定。対象は起動したプロセス、生成時刻、窓に紐付ける。|候補複数、権限昇格、対象外の映り込み。任意座標や別画面へ自動で切り替えない。|
|SandboxAgent/Controllers/DebugController.cs:116、Services/ProcessInspector.cs:145、CrashWatcher.cs|.NETスレッド、スタック、クラッシュ記録を採用候補にする。既存のSession 0除外に実行主体と対象の一致確認を追加。ClrMDのスナップショットは一時停止の影響を記録する。|対象外PID、再利用されたPID、シンボル不一致、ネイティブ解析やステップ実行必須。観測不足を正常扱いしない。|
|packer/golden-ami.pkr.hcl、SessionTools.cs:235,648,671|Windows準備と健全性検査を共通化し、イメージを各社で別作成。検証済みバイナリ、対応PDB、合成入力のみをハッシュ照合して転送。|OS、GPU、音声、利用許諾が不明。quick_start、rebuild_session、Nitro、休止復帰、別クラウドへのAMIコピーを前提にしない。|
|ControlPlane/Services/Ec2ProvisioningService.cs:53,117,131,148–153、SessionReconcileService.cs|EC2呼び出しと画面を閉じても照合する考え方を参考にする。付随資源は個別追跡する。|既存の照会は空結果と例外の両方が null。これを削除完了に変換しない。|

### 診断ツールの公開契約

ControlPlane/Program.cs:442 はアセンブリ走査。WinDesktopMcp/Tools 内で明示された名前71件のうち、重複は DesktopTools.cs:337,679 の `get_debug_output`。片方は対話側の Unix ミリ秒、もう片方はサービス側の日時・件数。登録順に依存させない。

- Demiglace 側は許可リストから1件だけ登録。引数は runId（UUID）、pid（正整数）、sinceUnixMs（UTC、0以上）、limit（1〜200）。すべて必須。実行権、対象の生成時刻、対話セッションと PID を照合後、`api/desktop/diag/debug-output` に pid、sinceUnixMs、limit を渡す。DesktopHelper/Program.cs:629 の応答から対象ログのみを抽出する。取得状態が異常なら欠測。全プロセスを含む `api/debug/output-trace` へ代替しない。
- DesktopTools.cs:40–56 の `build_project` は廃止エラーを返す。ツール一覧、説明、実行経路から除外。アセンブリ全件登録と既存の絶対パス指定を引き継がない。製品実装時に tools/list の名前・引数一意性、権限失効後の拒否を統合試験する。
- 実行ごとの一時資格だけをゲストに渡す。クラウド管理資格はゲスト・AIに渡さない。ゲスト発の認証済み通信を基本とし、管理ポートを一般公開しない。

## 2　3社共通の作成・照会・回収

[型と判定処理](../../experiments/cloud-contract/Contract.cs) は .NET 10 の独立した設計検証用。製品の [ReplayRun](../../src/Queue.cs) に対し、プロジェクトID・試行ID・作成試行ID・接続先を一組で記録する。再生の連打は既存の RequestId で集約し、意図した再実行は新しい試行とする。

|操作|呼び出し前に固定する情報|応答と次の動作|
|---|---|---|
|CreateAsync|接続先参照、地域・ゾーン、SKU、購入方式、イメージ、手順・成果物・PDB・許可条件のダイジェスト、見積IDと期限、破棄期限|送信権を永続化して一度だけ送る。操作参照と結果コードを保存。タイムアウト・送信直前の停止を含め成否不明なら照会へ。|
|InspectAsync|作成試行ID、同一の接続範囲、あれば操作参照。操作応答が届かなくても追跡できる名前・タグを準備|作成処理の決着、全ページ照会の完了、資源一覧、所有者、ゲスト検査結果を返す。権限不足・通信断・反映待ちは Unknown。稼働中だけでは操作しない。|
|ReclaimAsync|完全な照会結果から所有者を再照合した専用資源1件。共有ネットワークなどは対象外|同じ対象への再要求に耐える。削除受付後に再照会。VM、専用ディスク、NIC、IP、スナップショットを依存順に回収する。|

作成時は許可と予算の予約、要求記録を一体で永続化してから送信する。Authorized は信頼された管理側が判定する入力で、利用者から受け付けない。ローカル端末の失敗を契機とする無断切替は禁止。契約変更・見積失効は送信前に再評価する。既に送信した試行を新規作成し直さない。次候補は前の作成処理の決着、残存ゼロ、再承認条件を確認して別の作成試行IDで開始する。

|接続先|作成応答が失われた場合の照合設計|
|---|---|
|AWS EC2|[RunInstances の ClientToken](https://docs.aws.amazon.com/ec2/latest/devguide/ec2-api-idempotency.html) に作成試行IDを用い、アカウント・リージョン・ゾーン・引数を固定。インスタンスとEBS等を別々に確認する。|
|Azure Virtual Machines|作成試行IDから専用VMのリソースIDを決める。[Azure-AsyncOperation / Location](https://learn.microsoft.com/en-us/azure/azure-resource-manager/management/async-operations) があれば追跡し、VM・ディスク・NIC・IPを照合する。共有リソースグループをまとめて削除しない。|
|Google Compute Engine|[instances.insert の requestId](https://cloud.google.com/compute/docs/reference/rest/v1/instances/insert) に非ゼロUUIDを用いる。プロジェクト・ゾーン・VM名、操作記録、ディスク、予約IPを照合する。|

### Azure・Google Cloud の残存照会（A09、2026-12-27）

[照会処理](../../experiments/cloud-contract/FleetInventory.cs) は設計検証用。認証情報の自動探索、起動、削除を行わない。専用の実アカウント ID と承認済みの対象、作成時に記録した資源 ID、作成処理の決着を管理側から受け取る前提。接続先別名だけでは利用できない。実証アカウントへの接続は未実施。

|対象|照会範囲と照合条件|
|---|---|
|Azure|[専用リソースグループの全資源](https://learn.microsoft.com/en-us/rest/api/resources/resources/list-by-resource-group?view=rest-resources-2021-04-01)。グループ名は `dg-{作成試行UUIDのハイフンなし表記}`。VM・ディスク・NIC・公開IP・スナップショットを ARM ID、地域、タグで照合。別ホスト・別グループの継続先や想定外の絞り込みは拒否する。|
|Google Cloud|専用プロジェクトで [VM](https://docs.cloud.google.com/compute/docs/reference/rest/v1/instances/aggregatedList)、[ディスク](https://docs.cloud.google.com/compute/docs/reference/rest/v1/disks/aggregatedList)、[予約IP](https://docs.cloud.google.com/compute/docs/reference/rest/v1/addresses/aggregatedList)、[グローバルスナップショット](https://docs.cloud.google.com/compute/docs/reference/rest/v1/snapshots/list) を照会。資源 ID は selfLink のパスに `#` と数値 ID を連結し、同名再作成を区別する。ゾーン、地域、ラベルも照合する。|

両社とも `dg_project`、`dg_run`、`dg_attempt` はハイフンなしの小文字 UUID、`dg_expires` は期限の Unix 秒。タグ欠落、未登録の資源、別試行、対象地域外は所有不明として残す。対象をタグ検索で先に除外しない。ページ上限64、資源上限256、応答上限4 MiB、照会全体30秒。照会失敗・未到達地域・不明な警告・継続ループ・重複 ID は不完全扱い。取得済みの残存情報を保持しても解放には使わない。

Azure では一覧が空の場合も、試行に割り当てた専用 VM を直接照会する。各回とも `404 ResourceNotFound` で再試行指示がない場合だけ空と数える。存在が確認された場合、アクセス拒否、照会の制限、別種の 404 や未割り当ては空確認を打ち切る。Google Cloud では操作履歴と資源一覧の各ページに `selfLink` があれば、ホストとプロジェクト・コレクションのパスを照合する。空ページや続きのページも照合対象に含める。

作成処理が決着した後、全ページが空の照会の終了と次の照会開始が、UTC と単調時計の双方で30秒以上離れたときだけ `ConfirmedAbsent` を返す。途中失敗、残存検出、照会オブジェクトの再生成で確認をやり直す。共通判定の `Reclaim` は回収の要否を示す。削除の実行には個別の再確認が必要。

[合成応答試験](../../experiments/cloud-contract/InventoryChecks.cs) は `dotnet run --project experiments/cloud-contract -c Release --no-restore` で実行。試験用の HTTP 応答と時計を使用。実アカウントの閲覧範囲、Azure の同名再作成、グループ外の派生資源、Google Cloud のリージョン限定・即時スナップショット、実際の操作完了判定・削除・請求は未検証。これらの資源を作る構成や共有先の解放判定には使わない。

### 作成結果の追跡と再送防止（A09、2026-12-27）

[送信台帳](../../experiments/cloud-contract/CreationJournal.cs) は、管理側が権限・承認・費用を照合した後、試行ごとに固定した台帳領域と、独立して保全する照合領域で使う。作成試行 ID ごとの排他を取り、送信より先に要求全体を一時ファイルに書き、フラッシュ後に置換する。内部の `TryMarkDispatch` が true を返しても管理側の受付を必要とする。false、排他競合、要求不一致、破損、保存失敗のどの場合も送信を止める。この戻り値だけでは起動を許可しない。

[結果照会](../../experiments/cloud-contract/CreationLookup.cs) は記録済みの試行について GET だけを発行する。作成処理側は受け取った操作参照と次回照会可能時刻を `RecordOperation` で保存する。台帳には認証トークン、応答本文、エラー本文を保存しない。送信直前に停止して送信されたかどうか分からない試行も同じ扱いとする。

- Azure は [Azure-AsyncOperation](https://learn.microsoft.com/en-us/azure/azure-resource-manager/management/async-operations) のうち、固定サブスクリプション、Microsoft.Compute、対象リージョン、UUID と日付版に一致する URL を扱う。参照がない場合は [VM 取得](https://learn.microsoft.com/en-us/rest/api/compute/virtual-machines/get?view=rest-compute-2025-04-01) で試行専用名 `dg-{作成試行UUIDのハイフンなし表記}`、登録済み ID、タグ、地域、provisioningState を照合する。404 だけでは未確定。照会専用の監視で登録済み VM が見つからない場合の履歴照合は次節に記す。Location のみの応答や別形式の操作 URL は直接追跡しない。
- Google Cloud は [作成要求](https://docs.cloud.google.com/compute/docs/reference/rest/v1/instances/insert) に作成試行 UUID を requestId として渡す前提。[操作名の照会](https://docs.cloud.google.com/compute/docs/reference/rest/v1/zoneOperations/get) または [ゾーン操作一覧](https://docs.cloud.google.com/compute/docs/reference/rest/v1/zoneOperations/list) で clientOperationId、insert、プロジェクト、ゾーン、試行専用 VM 名を確認する。一覧は最後まで照合し、一致なし、複数一致、途中失敗は未確定とする。DONE でもエラーがあれば失敗として扱う。予約 IP 一覧の型は [compute#addressAggregatedList](https://docs.cloud.google.com/compute/docs/reference/rest/v1/addresses/aggregatedList) と照合する。
- 操作照会の Retry-After は次回の操作照会まで保持する。作成の成功・失敗・取消の記録が確定しても、残存資源の照会は続ける。未確定のまま期限を迎えると警告する。再起動後も確定結果は再利用し、連続空確認は最初からやり直す。

[合成試験](../../experiments/cloud-contract/CreationChecks.cs) は4件の同時記録、応答消失、参照の範囲外、再照会待機、別の VM、重複した操作、残存ディスク、再読み込み、台帳破損、期限超過を含む。この試験の再起動は台帳と読取側の再生成で模擬する。

#### Google Cloud の操作履歴と同名 VM の識別（#53・A09）

目的は作成応答を失った試行の二重実行と、別世代の VM の回収を防ぐこと。操作名を受領した場合と、操作一覧しか使えない場合で同じ条件を適用する。[照合処理](../../experiments/cloud-contract/GoogleOperation.cs) と [合成試験](../../experiments/cloud-contract/GoogleOperationChecks.cs) の対応は以下のとおり。

| 条件 | 期待する判断 |
| --- | --- |
| G1 作成要求と操作の対応 | プロジェクト、ゾーン、要求 ID、操作の種類・名前・自己リンク、対象 VM が一致すること。後続ページの重複や取得失敗では保留する。 |
| G2 終了の根拠 | 成功には DONE と対象 ID が必要。明示的なエラーで終了した場合は対象未割当でも失敗として記録し、矛盾・不明な応答は保留する。 |
| G3 監視の再開 | 操作 ID・名前・割当済みの対象 ID を保存する。再起動後も別の操作への差し替えと再送を認めない。 |
| G4 資源の世代 | 操作の対象 ID と一致しない同名 VM は警告。残存ディスクも別に照合する。 |
| G5 予約の保全 | 旧台帳に成否しかなければ再照会。完了の根拠と連続した完全な空確認がそろうまで精算に進めない。 |

再現には Release ビルド後に `python -B -X utf8 ops/dispatch_restore_test.py --lookup-only --retained` を使う。操作履歴の保存期限を越えた照会や権限不足では確定できない。実プロジェクトでの応答の形、残存物と請求の照合は別途必要。

#### Azure の操作履歴による作成結果の照合（#52・A09）

[作成結果の照会](../../experiments/cloud-contract/CreationLookup.cs) で監視担当が照会専用の台帳を保持し、事前に割り当てた VM の取得に対して Azure が HTTP 404 と `ResourceNotFound` を返す場合に限り、[履歴照合](../../experiments/cloud-contract/AzureActivity.cs) を行う。送信元の受付結果が分からない場合、認可エラー、グループ自体の欠落、応答形式が不明な場合は履歴で代替しない。

[Activity Logs の一覧 API](https://learn.microsoft.com/en-us/rest/api/monitor/activity-logs/list?view=rest-monitor-2015-04-01) を参照し、対象のサブスクリプションと VM の資源 ID、試行期限の30分前から照会時点までに範囲を絞る。継続先は同じ HTTPS のホストとパスに限定し、変更された検索条件、重複した継続先、64ページまたは2,048行を超える結果、途中のエラーを拒否する。

[管理イベントの項目](https://learn.microsoft.com/en-us/azure/azure-monitor/platform/activity-log-schema#administrative-category) を使い、次の合成試験条件で照合する。

- 作成側が試行 UUID をクライアント要求 ID として送る想定。対象 VM への PUT による書き込みで、開始と終了の双方に同じ要求 ID、操作 ID、相関 ID があり、イベント ID は別々であることを確認する。開始が試行期限内で、終了は開始以降かつ照会時点以前であることも求める。
- 開始だけなら処理中。全ページを確認して成功・失敗・取消のいずれかを示す終了と一対になる場合だけ結果を確定する。開始と終了の掲載順は問わない。別の書き込み、要求 ID 欠落、重複、履歴なし、受付のみは確定に使わない。期限超過時は監視を続けて警告する。
- 照合した ID・発生時刻・結果だけを監視側の台帳に保持する。応答本文や IP アドレス、認証情報は残さない。引き継ぎデータにあらかじめ判定結果が含まれていたら拒否する。
- 作成が失敗してもディスク等の残存資源を検査する。完全な空確認が30秒以上離れて2回そろうまで回収済みとしない。監視再起動後は空確認を取り直す。作成要求の再送、削除要求、費用枠の直接解放はこの照合の対象外。

[合成試験](../../experiments/cloud-contract/AzureActivityChecks.cs) は `dotnet run --project experiments/cloud-contract -c Release --no-restore` で実行する。続けて `python -B -X utf8 ops/dispatch_restore_test.py --lookup-only --retained` で送信台帳を失った後と復元後の照会、残存報告、精算待ちへの遷移をローカルで検査する。実試行の申請や認証は行わない。

実環境で要求 ID が両イベントに残るか、処理中のステータスやページ継続の形式、履歴の反映遅延、監視者の閲覧権限は未確認。必要な項目が取得できなければ保留する。Windows 実機での操作・回収、同名再作成の識別と実費確認は引き続き必要。

[Azure のローカル通し試験](azure-rehearsal.md) では、同じ試行で合成 WPF の保存例外、録画の退避と未着、応答消失からの復帰、模擬回収、再見積と精算待ちまでを検証する。

#### 送信記録の保全と強制終了

初回は試行 ID ごとに `.once` を排他作成し、台帳 JSON、別ディレクトリの SHA-256 照合記録の順で保存する。各ファイルをフラッシュし、JSON と照合記録は個別に置換する。途中停止で片方が欠ける、または不一致になると読み取りも再送も拒否する。照合記録のない旧形式も同様に扱う。運用者は新しい試行を保留し、外部の操作履歴・残存資源・保全済み原本を突き合わせる。古い台帳から照合記録を自動生成しない。一致した記録一式を復元しても送信済み扱いを維持する。

[実プロセス試験](../../experiments/cloud-contract/DispatchChecks.cs) は Azure と Google Cloud ごとに、送信予定保存後と操作 ID 保存後のロック保持中に子プロセスを強制終了する。新しいプロセスで再送拒否と保存段階を照合する。片側の巻き戻し、照合記録だけ古い状態、片側消失、印だけ残った状態はファイル操作で再現する。実行は `dotnet run --project experiments/cloud-contract -c Release --no-restore`。

#### 端末側の全記録が失われたとき

Azure・Google Cloud の合成試行では、[管理側の予約](../../src/TrialReservations.cs) に対し `POST /api/projects/{project}/cloud/rehearsals/{attempt}` で `{"revision":1,"action":"dispatch","refresh":"再見積のUUID"}` を一度だけ送る。メンバー管理と実行の両権限が必要。予約中の試行と再見積・予算・期限を照合し、SilverHamu の同じトランザクションで submitted、操作の受領記録、監査イベント `cloud.rehearsal.dispatch` を保存する。成功は初回のみ。既存画面の submit は同じ要求で現在の状態を返せるため、送信可否の判定には使わない。

`TryDispatchRehearsalAsync` は端末記録を先に保存してから、認証済み・自動再試行なしの管理用 HTTPS クライアントで申請する。端末側の全記録が消えていても、管理側が受付済みなら 409 で止まる。予約自体がなければ 404。応答消失、競合、内容不一致は起動禁止のまま履歴を照会する。端末だけが保存済みで管理側が未受付の場合も自動再試行しない。成功しても模擬受付のみで、プロバイダーへの送信は行わない。

[クライアント試験](../../experiments/cloud-contract/DispatchLoss.cs) は合成応答で両領域消失・応答消失・別試行・実機扱いの応答を検査する。[API 試験](../../ops/trial_reservation_test.py) は Docker で競合、権限、境界、再起動後の拒否を検査する。実クライアントと Web の接続は次の復元試験で検査する。

#### 管理 DB を送信前に戻したとき

正式なアーカイブ復元では Web 起動時に `restore.pending` を確認し、スナップショット検証後、キューを凍結するトランザクション内で Azure・Google Cloud の模擬試行を保全する。通常の再起動ではこの処理を行わない。

- 予約中・送信済み・結果不明の占有中スロットは回収未確認（blocked）に移し、版を進める。実行枠と予約額は保持し、監査に `cloud.rehearsal.restore.blocked` と旧状態を残す。既に blocked なら重複記録しない。
- 復元時刻以前に管理側で作成した見積は、未使用でも新規予約に使えない。復元後に料金を取り直す。
- 運用者は試行 ID・操作履歴・残存資源を確認する。模擬試行の回収確認後は精算待ちへ移す。

[復元試験](../../ops/dispatch_restore_test.py) はリポジトリ直下で `dotnet run --project experiments/cloud-contract -c Release --no-restore` の後に `python -X utf8 ops/dispatch_restore_test.py` を実行する。合成予約を暗号化保存してから [C# クライアント](../../experiments/cloud-contract/DispatchLoopback.cs) でローカル Web の模擬受付を呼ぶ。毎回空の端末領域を使い、初回受付と再送拒否を区別する。別の Compose プロジェクトに受付前の状態を戻し、凍結、予算、再起動、監査専任者による履歴照合、旧見積の失効と再見積を検査する。クライアントには標準入力で試験用の認証情報を渡し、試験用証明書を照合したループバックにのみ接続する。

#### 模擬送信後の巻き戻し検出

[送信履歴の照合](../../src/TrialDispatchGuard.cs) は、模擬受付の `submit` と `dispatch` で直前の照合値、送信イベントのハッシュ、一意の乱数から次の照合値を生成する。SilverHamu のトランザクションと、別ボリュームの `/vault/rehearsal.head` に同じ値を保存する。保管庫には32バイトの照合値のみを書き、個人キー・送信内容・見積を複製しない。ファイルを同期して同一ディレクトリで置き換えてから DB を確定する。間で停止すると不一致で停止する。

- 3社と全プロジェクトの実行枠・予算が共通のため、片方だけの欠損、読出し不能、長さ違い、値の相違では新規予約と手動変更を全案件で拒否する（409）。実行枠そのものの占有を表す `busy` と、履歴不一致の `dispatchBlocked` は別に返す。監視報告の受付と履歴閲覧は続ける。
- 管理者は試験予算の警告を確認し、試行 ID、送信履歴、残存資源と保存済み原本を照合する。照合値を削除したり片方から作り直したりしない。正規の暗号化バックアップは存在する照合ファイルを含む。送信前の正規バックアップを戻す場合は従来の復元時の凍結と見積期限の検査も適用する。
- [巻き戻し試験](../../ops/dispatch_rollback_test.py) は `python -X utf8 ops/dispatch_rollback_test.py` で実行する。試験専用の Compose を停止し、DBを模擬送信直前の実ファイルに差し戻し、続いて保管庫の照合値も同時点に戻す。Azure と Google Cloud で新しいクライアントからの再送、手動送信、取消、新規予約を拒否し、予約額の保持を確認する。一致する DB に戻した後に精算できること、空き枠でも照合値の欠損・破損時は新規予約できないことを検査する。

専用の Docker ボリューム `dispatch_log` は、送信イベントのハッシュと照合値を1件64バイトで `/dispatch-log/accepted.bin` に追記する。履歴のバイト数と全体の SHA-256 を DB に保存する。全案件で履歴を共有し、単一の Web が排他制御する。DB と保管庫を送信前に同時に戻しても、送信後の履歴とは一致しない。空き枠がある状態での消失、空ファイル、古い履歴、先頭だけの改変、余分な追記も検査する。照合時の読取り量は履歴の長さに比例する。

正規の暗号化バックアップでは、この履歴を読み取り専用で参照し、ファイル本体は収録せずハッシュだけをマニフェストに保存する。検証済みアーカイブを空の別プロジェクトへ復元する場合、復元元のハッシュと DB の値、保管庫の照合値が整合するときだけ新しい模擬履歴を開始する。旧版で未記録の場合も許可する。履歴の不一致があれば停止状態を DB に残す。[不一致時の復元試験](../../ops/dispatch_archive_test.py) は `python -X utf8 ops/dispatch_archive_test.py` で実行する。

標準構成の履歴は同じホストの別ボリュームにある。3ボリュームを送信前の状態へ同時に戻すと、ローカルの照合だけでは検出できない。

#### Docker 外の模擬送信履歴との照合

新規の隔離試験環境では、Web と別に照合サービスを用意できる。1環境に1つの専用 DB を使う。既存の送信履歴がある環境の移行には対応していない。

1. リポジトリ外にサーバー用と Web 用の専用ディレクトリを分け、それぞれの実行主体だけにアクセスを許可する。各側の `identity.pem` に自分の証明書と秘密鍵、`peer.pem` に相手の公開証明書だけを置く。サーバー証明書の SAN は接続名に合わせる。
2. 初回に限り `python ops/dispatch_witness.py init <サーバー用ディレクトリ>` を実行し、以後は `python ops/dispatch_witness.py serve <サーバー用ディレクトリ>` で起動する。既定は 127.0.0.1:9444。history.db がなければ起動しない。
3. Web 用の `endpoint` に HTTPS 接続先を記入する。Docker Desktop の試験例は `https://host.docker.internal:9444`。Web 用の絶対パスを環境変数 `DG_DISPATCH_CLIENT` に指定し、専用の空のプロジェクトで `docker compose -p dg-witness-lab -f compose.yaml -f compose.dispatch-witness.yaml up -d --build` を実行する。Web のみに読み取り専用でマウントされる。

相互 TLS で相手の証明書を固定する。Web は現在の履歴末尾を GET /v1/head で照合し、模擬送信時には旧・新のハッシュだけを POST /v1/advance で渡す。照合側は旧値が現在値と一致し、新値が未使用の場合に限り SQLite に追記する。同じ旧値からの更新は1件しか成立しない。照合側の確定後にローカルを更新するため、応答が失われても古い値から再送できない。接続不能、証明書の不一致、履歴の不一致では予約と変更を停止する。必須設定は予約または送信時に DB にも記録する。

`python -X utf8 ops/dispatch_witness_boundary_test.py` で相手と入力の拒否、応答喪失を確認する。`python -X utf8 ops/dispatch_witness_test.py` は Docker Desktop とビルド済みの cloud-contract を使い、Azure と Google Cloud の模擬送信後に DB・保管庫の末尾・送信履歴をまとめて戻す。再送拒否、一致する状態への復旧、照合サービスの停止と再起動を検査する。

ホスト上のループバック試験であり、別物理機での可用性は未確認。照合 DB も同時に戻された場合、必須設定の記録前まで戻して接続設定も外された場合、送信をまたがない精算の差し戻しは検出できない。クラウド事業者の操作履歴との照合、電源断、実送信・実削除は未検証。

#### Azure・Google Cloud の独立監視付き模擬予約

[監視設定と報告](../../src/RecoveryAlerts.cs) は `provider` に `azure` または `gcp` を明記する。省略時は従来の AWS として扱う。設定には試行・実行・リージョン・プロジェクト・通知先・課題・期限・トークンハッシュに加えて元見積 ID（`rehearsalQuote`）が必要。予約には `monitorRun`、実験クライアントの dispatch には同一の `run` を指定する。人間の手動解放はできない。

[回収完了報告の生成](../../experiments/cloud-contract/CreationJournal.cs) には、作成結果の確定と完全な残存照会による空確認が必要。監視側で時刻と単調時計の両方を計測する。Web は認証済みの監視者から `closed`、`creationSettled=true`、空の `remaining`、30 秒以上離れた `firstEmpty` と `observed` を受け取る。最終観測から報告作成と Web の初回受理までをそれぞれ 30 秒未満に限る。報告の遅延で拒否された場合は予約と実行枠を維持し、新しい観測で確認をやり直す。すでに受理した完了報告への応答を失ったときは、再送しても精算待ちに二重計上しない。Web 自身が各社の資源を照会する構成ではない。失敗報告では実行枠と予約額を保持し、管理者通知に対象会社を表示する。

復元先では同じ試行・実行を指す監視設定を用意し直す。復元日時より前の観測は無効。予約中のバックアップに送信時刻がない場合も復元後の観測から数える。設定がなければ監視報告は受け付けず、手動解放も引き続き禁止する。

[回収報告の送信](../../experiments/cloud-contract/RecoveryDelivery.cs) は `ReconcileAndReportAsync` で作成状態と残存資源を再照会する。回収完了の `POST /api/projects/recovery-alerts` が 204 を返したときだけ true を返す。通信エラーや 204 以外は呼び出し側に失敗を返す。監視用 HTTPS クライアントは専用の認証を用い、自動リダイレクトや自動再送を無効にする。

監視の途絶を検知する設定（`watchSilence`）を有効にした試行では、初回の完全な空確認と以後の中間観測を `POST /api/projects/recovery-progress` に送る。Web に保存した初回時刻と一致しない完了報告は拒否される。初回の空確認後に残存資源や照会の不備を検出した場合は、その旨を Web に知らせてから空確認をやり直す。Azure と Google Cloud の演習でディスクなどの残存を確認した場合は `resources-present`、照会が不完全で分からない場合は `invalid-input`、回収操作の失敗は `cleanup-failed` と記録する。残存の通知には確認できた資源の種類が必要で、空の一覧や `Unknown` だけの報告は受け付けない。進捗の受領確認を失った場合も、確認を失効させる報告を先に届ける。完了の応答だけを失ったときは新しく照会し直して、同じ試行に対する完了を再度報告できる。監視の途絶を検知しない従来の試行は、回収完了だけを報告する。いずれも実課金の精算や次の起動は行わない。

[合成試験](../../experiments/cloud-contract/RecoveryDeliveryChecks.cs) で通知の応答消失・矛盾・再同期を、[使い捨て環境の試験](../../ops/dispatch_restore_test.py) で Web 上の予約保持と精算待ちへの遷移を確認する。`--lookup-only --late-closure` を指定すると、通常時と復元後の両方で遅延した完了報告を送る。予約が維持され、新しい空確認で一度だけ精算待ちに進むことを確認する。

共通契約の Release ビルド後に `python -X utf8 ops/dispatch_restore_test.py --monitored` を実行する。[照会側の試験](../../experiments/cloud-contract/RecoveryLoopback.cs) は試行に対応する操作応答と資源一覧を合成する。作成中、作成確定直後、短い間隔での再照会では送信せず、実時間で30秒以上後の再照会で C# が報告を組み立てる。専用の認証と証明書照合でローカル Docker の Web に送信し、精算待ちへの遷移と確認日時を検査する。異常報告と重複確認は Python 側から送る。クライアントの合成試験では受領失敗、再照会でディスクが見つかる場合、再び空確認が揃った場合も検査する。

#### 作成側から独立監視への引き継ぎ

[通常の引き継ぎ処理](../../experiments/cloud-contract/MonitorHandoff.cs) は作成側の模擬受付が成功し、再見積 ID と操作参照を記録した時点で使う。引き継ぎ内容には試行、実行、元見積、再見積、対象環境、費用枠、操作参照を含む。運用者キーや監視用トークンは含めない。操作参照を失った場合は、下記の照会専用の条件を満たすときに限り復旧できる。

1. [試験用の親プロセス](../../ops/handoff_supervisor.py) はプロジェクト・試行・実行・元見積・再見積・会社・予約額・基準日時・保存先 ID だけを記録し、別ディレクトリに SHA-256 を保存する。作成側は Web の応答を照合し、受付済みの再見積 ID と合成操作参照を専用の送信台帳に書き込む。
2. 親プロセスが終了した場合、保存先 ID と独立監視の設定を使って復旧する。新しいプロセスの `--recover-handoff` は運用者の認証情報を使わず、既存台帳と照合記録を読み直す。要求全体、元見積、受付済みの再見積、操作参照が揃った場合だけ引き継ぎ用バイト列を出力する。送信意図だけの記録や受付応答消失時は再送せず要確認とする。
3. 監視側は期待するダイジェスト、要求全体、再見積、操作参照の形式を検査してから専用台帳を初期化する。初回の送信権は生じない。照会には受信した操作参照を使う。同じ内容の再受信では監視側の待機期限や確定結果を維持し、別の操作参照や台帳の片側消失では中断する。
4. Web 復元後はディスクから再取得した同じ記録を新しい監視プロセスに渡して再照会する。前の空確認時刻や回収完了結果は転送しない。

[隔離試験](../../ops/dispatch_restore_test.py) の `--monitored` は親を要求保存中（照合記録の保存前）と操作参照の保存後（監視への転送前）に強制終了する。試験を制御する上位プロセスは保存先 ID と監視設定を保持する。[欠損試験](../../ops/handoff_recovery_test.py) は `python -X utf8 ops/handoff_recovery_test.py <保存先ID>` で試験中の台帳のコピーを使い、5ファイルの個別消失・2ファイルの改変・復旧の再現性を検査する。試験終了後は専用ディレクトリを撤去する。

[単体試験](../../experiments/cloud-contract/HandoffChecks.cs) と隔離試験は同じ端末の保護された保存領域を前提とする。ダイジェストは送信者の認証を保証しない。保存先 ID や監視設定を含む全面消失、電源断、別ホスト間での認証済み転送、実クラウドの操作応答・回収、常駐監視と設定更新は未検証。

#### C06　作成応答を失った後の照会専用の引き継ぎ（#56）

Web の受付とクラウド事業者の作成操作は別々に確認する。監視に引き継ぐときは、送信側を停止させて台帳と別領域の照合記録を保全する。

| 保全された記録 | 選べる処理 |
|---|---|
| Web の受付結果が不明、試行・再見積・監視実行 ID が不一致、台帳の欠損・破損 | 作成の再送と引き継ぎを禁止し、費用枠を保持したまま要確認 |
| 受付済みで操作参照が記録済み、まだ照会前 | 通常経路で記録済みの操作参照を引き継ぐ |
| Web 応答の `monitorRun` が実行 ID と一致し、受付済みで操作参照も照会結果も待機期限も未記録 | `RecoverLookupHandoff` で照会専用に固定する。旧形式で監視実行 ID の照合記録がなければ保留する |

照会専用への切替と操作参照の保存は同じ試行のロックで直列化する。切替後は遅着した操作参照の書き込みを拒否する。受信側は独立して指定した `lookupOnly` と記録上の区分、監視実行 ID、受付済みの再見積 ID を確認し、`ImportLookupHandoff` で送信済みの台帳を作る。再受信時は監視側の待機期限や確定状態を巻き戻さない。通常経路との相互代用はできない。

- Azure は専用サブスクリプション、試行別グループ、決定済みの VM 資源 ID と所有タグを確認する。対象 VM の 404 単独や所有不明の応答では作成結果を確定しない。対象 VM の不在時には上記 #52 の条件で操作履歴も確認する。
- Google Cloud は専用プロジェクトとゾーンの操作一覧を最後まで照会し、作成試行 UUID と対象 VM の両方に一致する一意の作成操作を確認する。該当なし、重複、取得不能範囲、空を示す警告と項目の併存では保留する。
- 作成結果の確定後、完全な残存照会で30秒以上離れた空確認が2回そろうまで精算待ちに進めない。これらの照会は再作成、資源削除、予算の手動解放を許可しない。

Release ビルド後に `python -X utf8 ops/dispatch_restore_test.py --lookup-only --transport` で Azure と Google Cloud の模擬受付直後に親を停止し、相互認証で引き継ぐ。送信前の暗号化バックアップを隔離復元した後も再送拒否と空確認を検査する。事業者の応答は合成で、Web、SilverHamu、プロセス停止、バックアップ、転送にはローカルの実装を使う。台帳のコピーを検査するときは `ops/handoff_recovery_test.py <保存先ID> --lookup-only` を使う。

#### C06 相互認証による台帳の引き継ぎ

`python -X utf8 ops/dispatch_restore_test.py --transport` は上記の親停止・復元試験に[転送試験](../../ops/handoff_transport_test.py)を加える。Release 版の Contract.dll、Python の cryptography、ローカルの python:3.12-slim-bookworm イメージが必要。試験用の送受信コンテナを専用の内部ネットワークに置き、ホストのポートは公開しない。外部クラウドに接続しない。

1. 上位の試験プロセスが一時証明書を個別に発行し、相手の公開証明書と照合用の設定を別経路で配布する。試験では上位プロセスが復旧済みの台帳から得たダイジェストを信頼する。Web の個人キーと監視通知用トークンは両コンテナに渡さない。
2. [転送プログラム](../../ops/handoff_transport.py) は TLS で双方の証明書を検証し、設定された相手と一致する場合に限り、4バイトの長さと最大64 KiBの台帳を送る。受信側も期限、ダイジェスト、会社、試験用別名、リージョン、案件、試行、実行、見積、再見積と受付状態を照合する。
3. 受信側は同一ディレクトリ内に一時保存し、同期後にハードリンクで確定する。既存の同名ファイルが異なる場合は上書きしない。保存確認はデータの受領だけを表し、資源の回収完了や再送信の許可を意味しない。
4. 受信コンテナを強制再起動し、保管した台帳を再検査する。復元した内容を上位プロセス経由で C# 監視処理に渡す。監視処理は要求全体と操作参照を再照合し、従来の2回の空確認を行う。Web 復元後も別の受信コンテナで同じ手順を実施する。

`python -X utf8 ops/handoff_boundary_test.py -v` は項目不一致、期限、重複フィールド、サイズ超過、同時保存、破損時の上書き拒否、応答消失・部分応答・異なる受領ダイジェストで成功としないことを検査する。`--transport` の受信領域は試験用コンテナの書込み層にあり、コンテナの削除、物理ホストの喪失や電源断からの復旧は対象外。運用には独立した設定配布、証明書の保管・失効、別マシンでの常駐と回収の実証が必要。

#### C06　送信元と受信コンテナを失った場合の復旧（#56）

[転送処理](../../ops/handoff_transport.py) は、試行専用の受領領域を別途確保し、信頼した設定に `transferUntil` を指定したときに受領記録を残す。送受信側で同じ試行・実行・見積・再見積・対象範囲・区分・台帳ダイジェスト・時刻を固定する。操作参照の有無にかかわらず、台帳に記録された監視実行 ID の一致が必要。

| 時間帯 | 新規受信・再送の受領 | 保存した台帳の読出し |
|---|---|---|
| `issuedAt` より前 | 拒否 | 拒否 |
| `issuedAt` 以上、`transferUntil` 未満 | 許可。同じ内容の再送は1件に集約 | 許可 |
| `transferUntil` 以上、監視権限の `until` 未満 | 拒否 | 許可 |
| `until` 以降 | 拒否 | 拒否 |

- `issuedAt < transferUntil <= until` が条件。転送の先頭と受領確認に、形式識別子と設定全体から計算した照合値を使う。異なる条件や従来の形式を保存前に拒否する。設定の照合値は、相互 TLS の相手確認や設定原本の保護を代替しない。
- 専用ディレクトリに `accepted.receipt` を1件だけ確定する。異なる台帳、破損した既存ファイルは上書きしない。読出しには、独立に保管した元の設定と受領記録を使う。期限の書き換え、欠損、改変、監視権限の期限切れで復旧できない場合は、費用枠を保持して運用者が確認する。再作成や手動解放には進まない。
- [ローカル試験](../../ops/handoff_retained_test.py) では試行ごとに Docker の名前付きボリュームを確保する。受信コンテナはネットワークなし、UID 1654、読み取り専用ルートで、短期の相互認証鍵はコンテナ内の共有メモリに置く。受信後に送信元の台帳と照合ファイル、両端の試験用鍵、受信コンテナを撤去する。後続のコンテナは認証鍵を受け取らず、ボリュームを読み取り専用で使用する。

Release ビルド後に次の2通りを実行する。前者は操作参照あり、後者は操作応答の喪失を想定する。

```powershell
python -B -X utf8 ops/dispatch_restore_test.py --retained
python -B -X utf8 ops/dispatch_restore_test.py --retained --lookup-only
```

模擬受付前に取得した Web と SilverHamu のバックアップを復元し、転送期限（試験では45秒）を過ぎた後に別の読出しプロセスから同じ台帳を取得する。監視側で作成結果と残存資源を改めて照会する。受領記録だけで費用枠を解放しない。試験用ボリュームは終了時に撤去する。同一 Docker ホストの保持領域と管理側の照合設定が残ることが前提で、ホストの喪失、電源断、実クラウドの回収は未検証。

[保存中断の試験](../../ops/handoff_storage_test.py) は確定する瞬間の前後で子プロセスを終了させる。同期済みでも未確定の一時ファイルは読出し対象にしない。確定後に応答が届かなかった場合、同じ設定で読み戻し、同じ台帳の再受信でも確定済みの1件を維持する。中断で残る一時ファイルも台帳と同じ保護対象とし、試験では専用領域ごと撤去する。

受領記録を個別に読み出す場合は、実行中の監視処理だけに次のコマンドの標準出力を渡す。設定と受領領域は読み取り専用とし、台帳原本や操作参照はログに出さない。

```text
python -I -B handoff_transport.py read --config <照合設定のディレクトリ> --inbox <試行専用の受領領域>
```

照合設定は管理側で保管した `expected.json`。項目は `project`、`attempt`、`run`、`provider`、`region`、`quote`、`refresh`、`lookupOnly`、`digest`、`issuedAt`、`transferUntil`、`until`。時刻はタイムゾーン付きの ISO 8601 形式を使う。項目の並びは問わない。原本が失われた場合は受領側のファイルから再構成しない。

#### C06 ポートを公開しない転送

`python -X utf8 ops/dispatch_restore_test.py --peer local` は [標準入出力による転送](../../ops/handoff_peer_test.py) に切り替える。`--peer wsl` は手元の Ubuntu の rootless Podman、`--peer ssh` は A09 と同じ許可済み SSH 接続先の Docker が受信する。SSHの場合はホスト鍵を照合する。送信前に Docker エンジン ID の相違を確認し、接続できなければ停止する。ホスト鍵の自動登録や別ホストへの切り替えは行わない。

- 遠隔または WSL の受信先には、手元の Python ランタイムを一時タグで転送し、イメージ設定の SHA-256 と全レイヤーの順序を照合する。従来の Docker が設定 ID を返し、別 PC が OCI マニフェスト ID を返す場合がある。後者は一時タグを再出力し、検査対象の ID に一致するマニフェストと参照先の設定をアーカイブ内で順にハッシュ照合する。設定内のレイヤー列も Docker の検査結果と一致することを求める。差し替えと順序違いの回帰検査は `python -X utf8 ops/handoff_runtime_test.py` で行う。Web、クラウド、通知の認証情報は渡さない。受信側の設定は試行ごとに作り、専用の短期証明書と鍵を使う。
- 受信コンテナはネットワークなし、ホストマウントなし、UID 1654 で起動する。TLS のフレームは対話端末を割り当てずに `docker exec -i` の標準入出力で運ぶ。送受信の証明書を照合してから、通常の転送と同じ検査と保存を行う。
- 信頼しない送信元を拒否し、受領後にコンテナを強制再起動する。読み戻した台帳が元データと一致すること、重複受信後も1件だけ残ることを確認し、読み戻した内容を手元の C# 監視処理に渡す。クラウド操作の再実行は行わない。
- 受信コンテナは試行終了時に削除し、転送した一時タグを試験終了時に解除する。SSH が途絶した場合は撤去成功とみなさず、再接続時に試験ログの Temporary receiver と Temporary runtime の個別名を照合する。手元の Docker と WSL 間の結果から物理マシン間での成功は判定しない。

転送経路だけを先に検査する場合は `python -X utf8 ops/handoff_peer_test.py --target local` を使う。対象は local、wsl、ssh から選べる。Azure と Google Cloud の合成データについて、受信を拒否したプロセスの終了コードとエラーを照合する。SSH 切断やタイムアウトは認証拒否の成功として扱わない。この短い検査では Web の予約・復元、操作参照の有効性と C# による回収判定は検査しない。

#### 別物理機での合成台帳引き継ぎ（2026-12-28）

保存済みのホスト鍵を照合し、別 PC の WSL Ubuntu で Docker Engine 29.10.2 を使用した。初回は異なる種類のイメージ ID を比較して停止。設定ダイジェストと全レイヤーの照合に変更後、転送単体（`--target ssh`）と復元結合（`--peer ssh`）がそれぞれ終了コード 0。Azure と Google Cloud の合成試行で、送信前バックアップに戻した後の予算凍結、重複送信の拒否、受信側再起動後の原本照合、監査記録、二度の空確認後の枠解放を検査した。復元した Web と C# 監視処理は手元で動作し、別 PC が担当したのは台帳の受領・保存・読み戻し。実クラウドの回収や別 PC での監視常駐は対象外。

試験用タグ4件と受信コンテナ6件は両ホストで残存なし。SSH 制御接続と一時ディレクトリを撤去した。ローカル証跡は `artifacts/c06-runtime.log`、`artifacts/c06-physical-config.log`、`artifacts/c06-physical-restore.log`、`artifacts/c06-peer-cleanup.log`。

### 停止・証跡・費用

1. 完了、取消、異常、通信断で新しい操作を止める。許可と期限の範囲内でログ・MP4・手順時刻を試行別に退避し、保存先で長さとハッシュを確認する。映像だけが判定根拠で欠落すれば判定不能。VM消失後の視聴で再起動しない。
2. 期限到達、許可失効、回収開始後は操作に戻らない。転送未完でも無断延長せず回収を優先。実行結果、証跡状態、資源回収を独立記録し、Closed は資源側だけの完了を示す。
3. 独立した監視処理が再起動時と定期的に未完了の台帳とクラウド側の期限タグを突合する。未決着、照会不能、所有権不明、複数VM、未知資源、回収期限超過は自動作成を凍結。Alert は通知して監視を継続し、権限と所有権の確認後に再回収する。停止・休止や単独の404では完了にしない。
4. Closed は作成処理が決着し、同一範囲の全資源を照会して残存ゼロを確認した場合のみ。見積、選択理由、操作主体、時刻、失敗理由、証跡ID、削除確認を監査に残す。生の認証情報と操作URLは出力しない。請求確定は別に追う。

## 3　持ち込み条件と次の判定

元リポジトリの LICENSE は MIT、Copyright (c) 2021 dhq_boiler。転用時は著作権表示と許諾文を残す。手元の復元済みNuGetメタデータでは FlaUI.Core/UIA3 4.0.0、Vortice.Direct3D11/DXGI 3.6.2、Microsoft.Diagnostics.Runtime 4.2.751201 は MIT。後者のプロジェクト指定はワイルドカードなので採用時に版と推移依存を固定する。SixLabors.ImageSharp 3.1.12 の同梱 LICENSE は Six Labors Split License 1.0。[適用条件](https://sixlabors.com/pricing/) の確認が済むまで同梱しない。Windows、VS、ドライバー、リモート画面関連の権利は各社・契約ごとに別途確認する。

[判定テスト](../../experiments/cloud-contract/Program.cs) を `dotnet run --project experiments/cloud-contract` で実行。2026-12-27 に83チェック通過。3社の識別子を変えた同一の状態判定25件ずつと、診断の対象制限・経路8件。実際のSDK、永続化、MCP登録、ゲスト通信、費用、Windows実機の試験は含まない。

[3社の実証条件とA08の結果](cloud-trial.md) に予算、地域、試験専用の別名と未確認事項を記録。各社の実証では A07 の画面・操作・例外、A09 の応答消失・中断・再起動・残存資源、A13 の破棄後の再生を確認し、通過した環境だけを選択対象にする。
