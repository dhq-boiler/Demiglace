# Windows 試験機の操作経路

## Windows Kit の署名付き配布台帳（ローカル試験）

[作成ツール](../../ops/windows_kit_portable.py) は起動用 EXE と配布 ZIP を生成し、両方の SHA-256 を表示する。署名鍵、台帳、信頼設定には触れない。[署名ツール](../../ops/Sign-WindowsKit.ps1) が ASCII の `Demiglace.WindowsKit.x64.v1`、NUL 1バイト、EXE と ZIP のダイジェスト各32バイトの順に署名する。末尾に ECDSA P-256 / SHA-256 の署名64バイト（IEEE P1363）を付けた156バイトを版ごとの新しいファイルに出力する。

### 署名担当と配布担当の手順

1. ビルド担当が `python -X utf8 ops/windows_kit_portable.py` を実行する。署名担当は審査対象の EXE と ZIP を受け取り、承認済みの2つのハッシュを別途確認する。配布元から届いたハッシュをそのまま承認値にしない。
2. 署名担当はビルド担当が利用できない Windows ユーザーで PowerShell 7.4 以上を使用する。初回だけ `./ops/Sign-WindowsKit.ps1 -Initialize -PublicKeyFile $publicPath` を実行する。出力先は既存の専用ディレクトリ内の未使用ファイルとする。返された KeyId と SignerHash を控える。ユーザーの Microsoft Software Key Storage Provider に署名専用・エクスポート不可の鍵が残る。同じユーザーで動くプロセスは利用できるため、実運用ではアカウント分離が必要。
3. 配布担当は公開鍵の SHA-256 を別経路で受け取った SignerHash と照合し、ビルド担当の書き込み権限がない場所へ固定する。秘密鍵は Web に渡さない。
4. 署名担当が以下を実行し、発行した台帳を配布担当に渡す。出力先ファイルの上書きは拒否される。更新時は承認値と出力先を更新し、鍵を変更しない。

```powershell
./ops/Sign-WindowsKit.ps1 -KeyId $keyId -SignerHash $signerHash -Distribution $reviewedFolder -StarterHash $approvedExeHash -ArchiveHash $approvedZipHash -ReleaseFile $newReleaseFile
```

[Compose の追加設定](../../compose.windows-kit.yaml) は台帳の絶対パス `DG_KIT_RELEASE` と固定した公開鍵の絶対パス `DG_KIT_TRUST` が両方必要。以前のビルド出力にある台帳や公開鍵を自動採用しない。配布担当は承認済み EXE と ZIP の絶対パスを `DG_KIT_STARTER` と `DG_KIT_SOURCE` に指定して試験用 Web を再作成する。端末には鍵の設定や Python のインストールは不要。

### 配布用署名鍵の失効・交代

配布先の全プロジェクトに影響するため、システム管理者だけが操作できる。プロジェクト内の環境管理権限だけでは失効できない。対象は Windows Kit の新規配布と取得済みの登録コード。登録済みの端末や既に転送を開始したデータは別途調査し、必要ならプロジェクトで端末を失効させる。

1. システム管理者として `GET /api/projects/kit-signers` で現在の署名鍵の指紋 `current` と失効履歴 `revoked` を取得する。指紋は DER 形式の公開鍵（SubjectPublicKeyInfo）の SHA-256。台帳と起動用 EXE の照合が成立しない場合は current が null になる。失効済みの鍵でも現在の配布設定に残っていれば指紋を表示する。
2. 署名担当から別経路で得た指紋と照合する。失効を決定した場合だけ `POST /api/projects/kit-signers/revoke` に JSON で `fingerprint` を渡す。値は英数字の16進64桁。交換済みの旧鍵も指定できる。**失効の解除はできない**。同じ指紋での再操作は最初の操作者 ID と失効時刻を返す。返却記録を DB とは別の管理記録にも保管する。
3. 失効済みの鍵では登録画面の取得ボタンが消え、起動用 ZIP と本体の新たな取得は 403 になる。取得済みで未登録のコードも登録時に 403 になる。旧版で本体を取得し署名鍵の記録がない場合は新しいコードを発行する。通常の端末登録用コードは引き続き発行できる。
4. 署名担当が新しい鍵を作成し、承認済みファイルの新しい台帳を発行する。配布担当が新しい公開鍵の指紋を照合したうえで、公開鍵と台帳の設定を同時に変更し、試験用 Web を再作成する。current が新しい指紋であり、旧鍵が revoked に残ることを確認する。秘密鍵自体の使用停止や破棄は署名側で別途行う。

失効記録は SilverHamu 内で維持する。配布物や Web コンテナだけの差し戻しでは失効は解除されない。**失効前の DB に戻す場合**は [復元時の確認](../recovery.md#windows-kit-の配布を再開する場合)を先に行う。

[失効の結合試験](../../ops/windows_kit_revocation_test.py) を下記の署名・導入試験に追加した。2026-12-27 に非管理者拒否、無効な指紋、重複失効、取得直後の登録拒否、Web 再作成、交代鍵による端末登録、旧配布物への差し戻し拒否、失効後のスナップショット検査を確認。署名・導入全体で21 PASS行、終了コード0。記録は `artifacts/kit-revoke-final.log`。失効前の DB からの復元は含まない。

[失効前の復元試験](../../ops/windows_kit_restore_test.py) は `python -X utf8 ops/windows_kit_restore_test.py` で実行する。配布物のビルド後、独立した使い捨て Docker プロジェクト2つと合成鍵を使う。失効前の暗号化バックアップ取得、取得後の失効、復元後の起動用 ZIP と本体の拒否、再起動時の停止維持、照合不備の拒否、正しい鍵への交代と照合、同じコードによる1回だけの本体取得、再起動後の確認記録を検証した。2026-12-27 に5 PASS行、終了コード0。記録は `artifacts/kit-recovery-final.log`。元環境の失効履歴を試験中に別途保持して照合した。同一 PC での試験であり、外部記録の保管サービスには接続しない。

### 鍵の分離を確認する試験

`pwsh -NoProfile -File ops/Test-WindowsKitSigning.ps1 -Install` は現在のユーザーに専用の一時鍵を新規作成し、公開鍵の指紋と承認ハッシュの照合、秘密鍵の書き出し拒否、上書き禁止、Web・端末の導入を検査する。終了時は今回作成した鍵だけを削除して照合する。2026-12-27 の結果は16 PASS行、終了コード0。記録は `artifacts/kit-separated-sign.log`。同一ユーザーでの機能確認であり、別アカウント間の権限分離、物理端末間の移送、署名鍵の紛失・失効時の運用は未検証。

隔離用の `ops/windows_kit_queue_test.py` に限り、台帳と公開鍵の両方が未指定なら試験用の一時鍵と合成台帳を一時フォルダーに生成する。片方だけ指定した場合は起動前に停止する。通常の追加 Compose 設定では自動生成を行わない。

### 配布時の検査

1. [Web の検証処理](../../src/KitRelease.cs) は管理者の起動用 ZIP 取得時に台帳の長さ、用途、署名と EXE の一致を検証し、確認したバイト列を返す。
2. 配布 ZIP 取得時は登録コード・発行者権限の確認後、台帳と EXE を再検証する。ZIP のハッシュも一致した場合に限り取得済みにして、照合に使ったストリームから配信する。構成不足は 404、不一致は 409。拒否時は取得権を消費しない。
3. 起動アプリは埋め込まれた長さとハッシュを照合する。署名担当が別版の ZIP を誤って組み合わせた場合も、端末は展開しない。この場合は配信済みなので再取得に新しいコードが必要になる。

この試験は Web に配置した検証鍵と起動用 ZIP の HTTPS 配信経路を信頼する。配布ファイルに加えて検証鍵も差し替えられる管理者、過去の一式への差し戻し、ダウンロード後の EXE 改変は対象外。外部配布には独立した鍵管理と発行者確認、Authenticode 署名、更新・失効管理が残る。

2026-12-27 に下記の初回導入と同じ設定で [配布試験](../../ops/windows_kit_bootstrap_test.py) を実行。別鍵・不正鍵・台帳の切り詰めと余剰・ハッシュ変更・署名変更・EXE 差し替え・ZIP 改変の拒否、復元後の同一コードでの成功、署名済み誤版の端末拒否、端末登録前後の再取得禁止を確認。隔離環境で12 PASS行、終了コード0。記録は `artifacts/kit-signed-install.log`。

## Windows Kit 初回導入の事前検査

登録コードを入力する前に、起動したユーザーの導入先で次の条件を確認する。失敗した起動からはダウンロード要求を送らない。原因を解消後、有効期限内で未使用のコードを使える。

- `%LOCALAPPDATA%\Demiglace\kit-install.lock` を排他オープンし、登録と配置が終わるまで保持する。空ファイルは終了後も残る。並行起動を検出した場合は先に開いた画面に戻る。導入済みなら WindowsKit 内の Run.exe を使う。
- System32 に Windows 標準の curl.exe と tar.exe があること。欠落時は対象名を表示する。この2つは初回取得に必要なため、同梱パッケージだけでは補えない。
- 導入先のユーザーが使用できる空き容量が、ZIP サイズ＋展開ファイルの合計＋再生用 1 GiB 以上であること。今回の配布物では 233,011,910＋257,896,459＋1,073,741,824 バイトで、必要量の表示は 1,493 MiB。容量の予約は行わない。取得後の空き容量変動やツールの破損による失敗には新しいコードが必要になることがある。

2026-12-27 に `python -X utf8 ops/windows_kit_portable.py` でビルドし、`DG_KIT_BOOTSTRAP=1`、`DG_INSTALL_ONLY=1`、`DG_KIT_TRANSPORT=native` で `python -X utf8 ops/windows_kit_queue_test.py` を実行。専用プロファイルで排他競合とツール欠落を再現し、同じコードで登録成功。署名付き端末検査、同梱ツール、残置回収を含め9 PASS行。Rust 単体試験で下限一致、1バイト不足、加算オーバーフローを確認。別ビルドで KIT_EXPANDED を 2 の60乗にして実際の導入先の空き容量を上回らせ、入力なしで拒否されることも確認した。実ディスクの枯渇、別物理機、録画の再試験は含まない。記録は `artifacts/kit-preflight-{build,install,unit,quota}.log`。

2026-12-27 ｜ [AWS実証](aws-poc.md) ｜ [回収条件](aws-recovery.md) ｜ WBS aws-poc

**合成WPF検体でローカル結合試験まで。** 既存の WinDesktopAppOnCloud から SandboxAgent と DesktopHelper の操作APIを転用する案。デミグラスの試行ごとに限定する。EC2上の通信、既存サービスの別セッション間通信、一般アプリの録画分離は未検証。実行先の自動選択には含めない。

## 操作と証跡の経路

1. 試行管理側で、承認したアカウント・試行・VM・主NIC・プライベートIPと、同一AZの専用 [EC2 Instance Connect Endpoint](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/connect-with-ec2-instance-connect-endpoint.html) を照合する。共有エンドポイントを勝手に使わない。
2. [トンネルの権限案](../../ops/aws_desktop.py) は確定したエンドポイントARN、宛先IPv4の /32、TCP 8443、最長60秒に限定する。既存の照会・起動・回収ロールには追加しない。[IAMの接続条件](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/permissions-for-ec2-instance-connect-endpoint.html)に従って [open-tunnel](https://docs.aws.amazon.com/cli/latest/reference/ec2-instance-connect/open-tunnel.html) で最大時間を明示する想定。認証の失効だけでは接続が切れないため、回収開始から最大接続時間を引いた時点で新規接続を止める。30分のうち末尾5分は回収用。引数の構文検査だけではAWS上の所有権を確認できない。
3. 試行専用中継はループバックの実験版まで。8443のみを専用エンドポイントから許可し、相互TLSで試行とゲストを確認する案。外部から任意URL・実行パス・引数・入力文字列を受け取らない。既存の SandboxAgent REST 5196、gRPC 5296、DesktopHelper 5197 はゲスト内に限定する。既定の全インターフェイス待受、SharedSecret未設定時の認証無効は使用不可。ゲスト内で認証を設定し、管理用AWS認証情報を渡さない。
4. 管理通信には限定した指示と判定だけを流す。専用バイナリ、許可済み画像、MP4は同一地域のS3経路に分離。実機前にゲスト内の中継、証明書の配布・失効、SG、通信量制限、管理処理が停止しても働く回収を検証する。

## 既存実装との対応

調査先は隣接する WinDesktopAppOnCloud の SandboxAgent/Controllers/DesktopController.cs、EventLogController.cs、DesktopHelper/Services/DesktopSessionService.cs、SandboxAgent/Services/CrashWatcher.cs。既存リポジトリには変更を加えていない。

|順番|ゲスト内のAPI|判定|
|---|---|---|
|1|POST /api/desktop/session/init|専用の C:\Work\Demiglace\Fixture.exe と試行IDを固定。既存セッションの再利用を拒否する。|
|2|GET /api/desktop/ui-tree|ウィンドウ名と、表示・有効・Invoke可能な保存ボタン SaveFixture が取得範囲内で1件かを照合する。|
|3|POST /api/desktop/input/invoke|固定したボタンだけを1回操作。応答消失時も入力を繰り返さない。|
|4|GET /api/eventlog/crashes|収集周期5秒を考慮し最大3回照会。PID・日時・プロバイダー・例外・メソッドを照合し、元のイベント本文やマシン名を返さない。|

[模擬テスト](../../ops/aws_desktop_test.py) は通信関数と時計を差し替えている。実際は例外でInvoke応答が途切れたり、イベントの記録元PIDと対象PIDが異なったりする。照合不能は未判定。実装時は操作前後のプロセス生成時刻とウィンドウハンドルをゲストで固定し、呼び出しごとの通信期限と試行台帳による再送防止を設ける。

**画像取得の保留理由**　既存の CaptureCompositeBitmap はタイトル不一致時にメインウィンドウを代用し、ハンドルが取れない場合に画面領域をコピーする。UIツリーとInvokeもタイトルだけでは対象を保証できない。対象を直接取得できない場合は収録を停止し、別ウィンドウの重なり・切替・終了時に対象外の画素が入らないことを検証してからA07・A13に進む。

## ローカル中継と録画の実験

2026-12-27 ｜ [中継](../../ops/aws_guest.py) ｜ [検体内の操作と描画](../../experiments/aws-guest/Guest.cs) ｜ [結合試験](../../ops/aws_guest_test.py)

Windowsの対話セッション、.NET 10 SDK、Python 3.11以降、requests、cryptography、FFmpegとffprobe（PATH）を使用。合成検体と同名のマゼンタ色の検査窓が短時間表示される。

```powershell
python -X utf8 ops/aws_guest_test.py --keep
```

既定では試験終了時に一時証明書と出力を破棄する。`--keep` で検証に成功したMP4と操作時刻だけを `artifacts/aws-guest/<試行ID>/` に保存する。AWS認証、外部送信、公開待受は行わない。

1. ホストが試行ID、期限、クライアント証明書の指紋、保存先を固定する。127.0.0.1の一時ポートで相互TLSを使い、本文なしの `POST /attempts/<試行ID>/replay` だけが起動につながる。証明書なし・別証明書・別ID・追加引数・本文・残り20秒未満を拒否した。
2. 試行ディレクトリを排他的に作成してから固定プログラムを起動する。中継の再起動後も同じ保存先とIDなら409を返す。収録失敗を注入すると500で証跡を公開せず、再送も拒否した。新しい試行には新しいIDが必要。ローカル保存先を失った場合の重複防止は未実証。
3. 検査した合成検体のソースを実験用Guestにリンクし、元のMainをSTAで実行する。対象のWindow参照、ハンドル、ボタン実体、タイトル、AutomationIdを確認し、WPFのInvokeパターンで保存を1回実行した。Dispatcherで例外型、メッセージ、SaveDraftのスタックを確認した。例外は実験側で処理するので実クラッシュやWindowsイベントログの検証は別途必要。
4. 許可した保存ボタンだけを元のサイズで描画する。デスクトップや別窓への代替取得は行わない。同名の検査窓を重ねる前後で字幕を除く全画素が一致し、タイトル変更後は追加フレームを拒否した。無音H.264をデコードし、全フレームで検査色の混入と空白を検査した。検査色の検出はこの実験専用で、一般的な機密情報検出には使えない。
5. 映像は検体起動、重なり、保存直前、例外検出時の4時点に検査用字幕を添えたもの。手順時刻は検体内の単調時計による経過ミリ秒。末尾に約1秒の静止区間を追加する。連続録画、カーソルや押下アニメーションの記録は未検証。

この検体内方式はソースを組み込める場合に限定する。既存の5ファイルの配布検体と実験用Guestは別成果物。Guestの配布審査、既存エージェントとの連携、証明書の運用、操作中の失効・取消、証跡転送・VM破棄後の閲覧は未完。A07・A13の合格には含めない。

## 別プロセスからのウィンドウ連続録画

2026-12-27 ｜ [録画](../../experiments/aws-recorder/Capture.cs) ｜ [操作と検査窓](../../experiments/aws-recorder/Program.cs) ｜ [MP4化](../../ops/aws_recorder.py) ｜ [結合試験](../../ops/aws_recorder_test.py)

**合成WPFアプリの外部収録には Windows.Graphics.Capture を採用候補とする。** 前節の検体内描画とは独立した実験。既存の [再現試験用アプリ](../../experiments/replay-poc/Fixture/Program.cs) を無変更で発行し、録画機能を組み込まず保存処理を実行した。実データや利用者の既存プロセスは対象にしない。

### 再試験

上記のローカル中継の前提に加えて、Windows.Graphics.Capture が使える対話デスクトップ、Pillow、Vortice.Direct3D11 3.6.2 を使用する。試験中に検体とマゼンタ色の検査窓が3回開く。ウィンドウを移動したり最小化したりしない。

```powershell
python -X utf8 ops/aws_recorder_test.py --keep
python -X utf8 ops/aws_guest_test.py
```

1. 相互TLS中継のホスト側で試行と検体を固定する。リクエストからプロセスやパスを指定できない。試行専用フォルダーで起動した検体の実行パス・PID・タイトルを照合して、録画対象のウィンドウハンドルを一度だけ指定する。以降は再検索せず、画面全体の取り込みや別窓への代替取得を行わない。
2. UI Automation による初期化と保存を録画タスクから分離する。同じタイトルの検査窓を最前面に重ね、保存前・処理中・終了後に対象中央を覆っていることを調べる。観測した画面サイズの変化では試行を拒否する。対象の終了・最小化・非表示・所有PID不一致では取得を止める。正常系では結果ファイル、異常終了では起動元が終了コード73と結果ファイルの欠落を確認する。
3. 無音H.264に変換し、復号した全フレームで検査色と空白を検査する。固定検体の進捗バー領域で緑青色の面積が増えた回数も検査する。検査色と進捗の閾値はこの検体専用。成功時の保存物は `artifacts/aws-recorder/<試行ID>/capture.mp4` と `steps.json`。後者には初回取得を起点とする操作・観測・フレーム時刻（ms）、終了コード、実行ファイル群と映像のSHA-256を記録する。既定では試験後に破棄する。

|最終試行|取得画像数|復号後に確認した進捗の増加|初回取得から終了確認まで|
|---|---:|---:|---:|
|Original・保存失敗|13|10回|2,590 ms|
|Fixed・保存成功|13|10回|2,565 ms|
|Exit・意図的な異常終了|12|9回|1,850 ms|

初回は録画側で終了コードを取得できず、異常終了の試験を棄却した。起動元で確認するよう変更後、3条件で合格。重複要求は409。検査用の単色画像も拒否した。

### 残る制限

録画セッションは連続しているが、静止中は新規フレームが届かない場合がある。取得時刻から可変フレームレートで直前の画像を保持する。最終画像の複製を含み、固定fpsやフレーム欠落ゼロは保証しない。カーソルは収録しない。短時間の試験専用で、一時領域に非圧縮フレームを置く。実用化には容量制限と異常停止時の回収が必要。

Exitは合成した終了であり未処理例外のダンプ検証ではない。対象内の機密情報、所有ダイアログ、別の描画方式、実製品、Windows Server上の対話セッションは未検証。DesktopHelperの常駐構成、EC2、VM破棄後の証跡閲覧は未完。別プロセス版の配布・アップロードは行わず、A07・A13は未判定のままとする。

## WinDesktopAppOnCloud の既存クラスと録画の結合

2026-12-27 ｜ [試験ホスト](../../experiments/aws-agent/Agent.cs) ｜ [プロセス回収](../../experiments/aws-agent/Job.cs) ｜ [試験](../../ops/aws_recorder_test.py)

**既存クラスの転用はローカルで成立した。** 隣接する WinDesktopAppOnCloud（検証時のHEADは 0c27efa）のソースを [Agent.csproj](../../experiments/aws-agent/Agent.csproj) から参照する。参照元の変更は不要。ビルド時の既存警告は DesktopSessionService.cs の未使用変数 method（CS0219）。

上記の別プロセス録画と同じ環境で次を実行する。既定の配置は両リポジトリが同じ親ディレクトリにある構成。別配置なら WindowsAgentRoot 環境変数に参照元の絶対パスを指定する。

```powershell
python -X utf8 ops/aws_recorder_test.py --agent --keep
```

1. ループバックの相互TLS中継で試行を予約し、固定した試験ホストを起動。初回は ASP.NET Core TestServer を2個使用した。現在の --agent は後述の名前付きパイプを使用する。SandboxAgent の SharedSecretAuthMiddleware と DesktopController を経由し、DesktopHelper 側は試験用の限定ルートから既存 DesktopSessionService と FlaUI を呼ぶ。認証なし・誤ったBearerは401、別の試行IDは403を確認した。試験用ルートはアプリ側の変更を必要としない。
2. 起動ディレクトリを試行ごとに限定し、実行ファイル、試行ID、プロセスの所属、PIDとウィンドウを照合する。初期化と保存の直前にUIツリーのボタンを1件に絞り、Invokeを各1回だけ送る。直接操作への代替はしない。録画は前節と同じ別プロセスで行い、結果ファイルまたは終了コードを照合してからセッションを閉じる。
3. ホストと子を専用のWindowsジョブオブジェクトに含めた。検体の起動後にホストを強制終了し、3秒以内に対象プロセスが終了して成功記録がないことを確認した。外側のPython中継やマシンの停止は別の障害条件。
4. 出力は前節と同じ。steps.json の agent に試行ID、操作順序、APIごとの所要時間、終了コードを記録する。試行ごとのBearerやUIツリーは出力しない。

|最終試行|録画時間の基準値|進捗更新|終了コード|
|---|---:|---:|---:|
|保存失敗|2,854 ms|10回|0|
|保存成功|2,844 ms|10回|0|
|異常終了|2,196 ms|9回|73|

時間は初回フレームから終了確認まで。保存失敗と成功はアプリの結果で区別する。途中の再試験で異常終了の1回が録画上限8秒で失敗した。原因は未確定。計測追加後の別試行でUIツリー取得1,621 msを観測した。取得後に対象と録画継続を再確認し、残り1.8秒未満では入力を見送る。上限は延長していない。計測追加後は3条件を2回ずつ通過したが、安定性は未判定。

試験では解像度の変更やインストール処理を伴う既存サービスの起動処理を呼ばない。実サービスのSession 0と対話セッションの分離、ネットワーク通信、実機の例外ログ収集、VM回収後の再生は未検証。既存サービスの動作全体やA07・A09・A13の合格は示さない。

## 名前付きパイプと録画転送

2026-12-27 ｜ [子プロセス管理](../../experiments/aws-agent/HelperProcess.cs) ｜ [試験用転送処理](../../ops/aws_transfer.py) ｜ [結合試験](../../ops/aws_transfer_test.py)

既存クラスの結合試験と同じ前提に加え、Docker Composeを使用する。実行中の通常環境と異なるComposeプロジェクトを作成し、検証後に専用ボリュームも撤去する。試験用のWPF窓が3回開く。

```powershell
python -X utf8 ops/aws_recorder_test.py --agent
python -X utf8 ops/aws_transfer_test.py
```

### 操作経路

SandboxAgent側の試験ホストから、DesktopSessionServiceを読み込んだKestrel子プロセスにHTTPで接続する。試行ごとに作った名前付きパイプは現在のWindows利用者に限定し、試行専用のBearerとパイプ名を標準入力で渡す。子プロセスの強制終了を伴う障害試験では、親を止めると子とWPF検体の両方が3秒以内に終了し、成功記録がないことを確認した。

これは同じ対話セッション内で試行ごとに起動する構成。親側のAPI受付は引き続きTestServer。常駐サービスの登録、別アカウントのSession 0と対話セッション間のACL、EC2接続は未検証。

### 回収の順序

1. 隔離したWebで課題・手順・実行を作成し、実行IDを合成試行に1対1で割り当てる。試験用管理側だけがWebコンテナ内のdispatchを使用する。ゲストにはDocker権限やプロジェクトの認証情報を渡さない。
2. [ローカル中継](../../ops/aws_guest.py) で、期限内の登録済みクライアント証明書に限り、試行単位の steps.json と capture.mp4 を取得できる。管理側は試行・操作順・検体7ファイルのハッシュ・判定結果・終了コード・手順時刻・録画SHA-256を照合。既存APIの上限は1 MiB、30秒。クラウド向けの大容量転送は未対応。
3. 手順の実測と動画を既存の実行キューに登録する。正常に観測できた保存失敗は再現、保存成功は未再現、終了コード73は中断映像付き判定不能として扱う。実行中の各段階は事後登録であり、リアルタイム進捗の試験には含めない。
4. 同じ送信の再受領と変更を加えた再送の拒否を確認。容量不足でも登録応答が成功し得るため、管理側で映像を読み戻してSHA-256、手順位置、時間、公開状態を確認する。確認失敗時には回収成功を記録しない。試験用一時領域は異常時にも撤去する。実運用での再送待ち保管と期限時の処置は別途必要。
5. ゲストを模した試行フォルダーと鍵を破棄してから解放を記録する。Webコンテナを再作成し、同じSilverHamuと保管ボリュームから動画を読み戻す。閲覧権限、HTTP Range、全体のハッシュとFFmpeg復号、手順位置、閲覧前後の実行履歴一致を検査する。

### 録画終了の扱い

異常終了の試験で、検体が終了しても録画の後片付けが完了せず、8秒の制限に達した。観測例では検体は開始後3,203 msで終了しており、録画終了処理の内部で待機した箇所までは未確定。フレームの書き込みとファイルの同期・クローズが完了した後に限り、描画資源の解放が1秒を超える場合は専用プロセスの終了に委ねる。管理側はプロセス終了後に映像を検査する。終了待ちを映像の長さに加えない。試行単位のプロセスに限る方針で、常駐化前に再検証する。

### 実測結果と未確認事項

名前付きパイプ構成で3条件の録画を隔離したDocker環境へ登録した。ゲストの一時領域を撤去し、Webコンテナを再作成した後も3件ともハッシュが一致し、全体の復号と部分取得が成功した。動画権限なしの利用者は403。再生前後で実行履歴は変化しなかった。試行ID不一致、破損データ、不正な手順位置を拒否し、読み戻し失敗を模擬した場合に回収完了へ進まないことも確認した。

最初の転送試験で一度、中継から成功応答が返らず原因を記録できなかった。以降は試験内で例外を追跡する。名前付きパイプ導入後に観測した終了処理のタイムアウトとは同一原因と断定できない。変更後に実際の解放遅延が再発した場合の安定性は未判定。証明書なしの試験では接続切断で返る場合もあるため、サーバーが証明書未提示を記録したことを確認する。

実際のVM削除、実S3、長時間の映像、サービス再配置、ブラウザーでの再生は今回の対象外。試験環境は使い捨てであり、運用中のデミグラスに試験課題や動画は登録しない。

## 新規 Windows への試験ツール配置（F10・A07、2026-12-27）

制御側で `python -X utf8 ops/windows_kit.py` を実行する。ビルド済みの合成検体と Agent、CPython 3.11 x64、Pillow、静的 FFmpeg・ffprobe、.NET の host/fxr 11.0.1 と共有ランタイム 10.0.16 をローカルからまとめる。制御側の版と配布元はこの実験機を前提とする。生成した ZIP を検査してから artifacts に残す。

受け側は x64 Windows PowerShell 5.1、対話デスクトップ、本人用の一時領域を必要とする。信頼済みの起動スクリプトと制御側で記録した SHA-256 を使用する。受信した ZIP から期待値を作らない。

```powershell
powershell.exe -NoProfile -NonInteractive -File .\ops\windows_kit.ps1 -Archive $zip -ExpectedDigest $digest -Smoke
```

既定は事前検査。任意の -Smoke は同一デスクトップの合成録画を検査して破棄する。Ready は Session 0 の前提が揃ったかを示す。録画成功だけで Ready にはしない。登録用スクリプトは同梱せず、昇格・タスク登録・端末全体へのインストールは行わない。ZIP を読み取りロックして照合し、試行ごとに展開後、全ファイルを台帳と照合する。実行プロセスに限ってツールの探索先を変更し、終了処理で元に戻して展開先を削除する。

**実測**　ZIP 217,638,430 バイト、展開時 521,297,751 バイト、台帳込み 1,604 件。SHA-256 は `693db68bb7d105738cc6a83367fe8dcaafceab423c83da71e03ff8b0e59e123f`。開発ツールを PATH から除外し、保存操作、H.264 録画、復号と進捗検査に成功。外側のハッシュ不一致、ファイル欠損、内容不一致の3条件で拒否し、展開先の残存なし。管理者所属のため StandardUser と Ready は false。

**残件**　開発ツール未導入の別端末での証明、非管理者での Session 0、強制終了後の残置回収、管理画面からの自動転送は未実証。実配布にはレシピ・CPU 別の版固定、配布元とライセンスの確認、署名済み台帳、空き容量の事前判定、通信中断時の回収を組み込む。現物はスクリプトを含むローカル専用で、クラウドへの送信対象外。

### 指定した別の物理機への配置（A07・A13、2026-12-27）

[送信側](../../ops/windows_kit_send.py) は A01 の既知ホスト鍵と [A09 の SSH 設定](../../ops/aws_pulse.py) を使う。対象は指定済みの LAN 内の WSL Ubuntu に固定。事前に確立した一時接続を使う場合は DG_OBSERVER_SOCKET を設定する。端末の Windows PowerShell 実行ポリシーは Restricted を維持。WSL 側に Python 3.11 以降と Windows 相互運用が必要。Windows 側の Python、FFmpeg、PowerShell 7 は不要。

```powershell
python -X utf8 ops/windows_kit_transfer_test.py
python -X utf8 ops/windows_kit_send.py --test-interruption
python -X utf8 ops/windows_kit_send.py
```

[受信側](../../ops/windows_kit_receive.py) が対話デスクトップの所有者、x64、空き 1 GiB 以上を確認。試行ごとに本人用 TEMP 配下に展開し、既知の ZIP サイズ・SHA-256 と台帳を照合する。別版は再ビルド後に試験結果と中身を確認し、受信側の DIGEST と SIZE を更新するまで拒否する。事前検査の子プロセスには標準入力を渡さない。検査時に転送用のバイト列を消費しないため。

初回の合成録画は現地で復号に成功。回収を追加した試行では映像時間の照合で失敗し、成果に含めなかった。再試験では libx264 の B フレームを無効化し、許容差は 150 ms を維持。初回失敗の原因は未確定。64 KiB で EOF を送った試験では展開を拒否し、試行ディレクトリを撤去。プロセス強制終了や電源断時の残置回収は別途必要。

再試験の ZIP は 217,638,488 バイト、SHA-256 は `e1c317586b073c0b6169fa1571dfe3920e0bfb7cf7630ba5727ddc3cdfebbd96`。1,603 ファイルの照合後、実機の同一対話セッションで合成アプリの ResetFixture、SaveFixture を実行。回収した `artifacts/kit-evidence-4dd76a4f32094b0d86bc4c214dac1198` の steps.json と capture.mp4 を照合し、撤去後も手元で全編復号できた。映像 SHA-256 は `b34ba25ca1c3da98ba364374dd14dcf99c6982bd17019bc0e1cc72bf3776a830`。H.264、3,280 ms、操作記録 3,258 ms、差 22 ms、復号 20 フレーム、進捗変化 10 回。試行ディレクトリ残存 0。単発の合格で安定性は未確定。管理者所属のため Session 0 は実行していない。Web からの起動、証拠保管庫への登録、クラウド配布は対象外。

### 端末署名付きの Web 予約と証拠保管庫（A07・A13、2026-12-27）

[Windows Kit ランナー](../../ops/windows_kit_runner.py) は端末登録済みの Windows 上で固定 ZIP を検査・展開する。LAN 試験の SSH や WSL は使わない。端末の Python と固定 ZIP は事前配置が必要。ZIP は 217,638,488 バイト、SHA-256 は上記の再試験版。再生成時は ZIP の日時等でハッシュが変わるため、配布版を確認してから [レシピ](../../src/Fixture.cs) と [受信側](../../ops/windows_kit_receive.py) を同時に更新する。実データ・外部クラウドへの配布対象外。

端末の指定、端末署名、専用の取得要求、確定済みテンプレートの完全一致が揃った場合に実行。キューで発行した試行 ID を Agent と観測結果に使用し、検体ハッシュ、操作順、経過時間、動画ハッシュを照合する。動画は既存の暗号化保管庫に収め、観測は試行記録に登録する。steps.json 原本は別添しない。録画を保存できないと回収済みに遷移しない。取消は実行前と録画終了後にも確認し、実行中の固定操作を即時停止する機能は未検証。

`python -X utf8 ops/windows_kit_queue_test.py` はローカル Docker、Chrome、実デスクトップ、手元の FFmpeg を使用。画面からテンプレートを確定し、端末未指定の予約、別端末・従来ランナーによる取得を拒否。2 回の予約で試行 18e316c4 と 9af4ec61 を実行し、Web 再作成後も個別の動画を取得して全編復号した。動画権限なしの 403、Range 206、閲覧後に再実行されないことを確認。試験用ボリュームは終了時に削除。別物理機経由での Web 予約、Session 0、配布用 ZIP の自動取得、本番反映は未実施。

### 端末の初期導入と配布試験（F10、2026-12-27）

[起動アプリ](../../ops/kit-starter/src/main.rs) と [配布物](../../ops/windows_kit_portable.py) を対にして作成する。ローカルの追加 Compose 設定を有効にすると、環境管理者が登録コードを発行した画面で起動用 ZIP を取得できる。内容は EXE、公開証明書、ポート番号の3点。接続先は 127.0.0.1 の HTTPS に限定。登録コードはコマンドラインやファイルに保存せず、標準入力から渡す。配布受付時にコード発行者の権限と有効期限を再確認し、同一コードの再取得を拒否する。端末登録の成功時にコードを失効させる。

初版の未署名 PowerShell スクリプトはブラウザーから保存すると実行ポリシーで拒否された。ポリシーを変更せず、ネイティブ版に移行した。Windows 付属の curl.exe と tar.exe でダウンロードと展開を行う。配布 ZIP は起動アプリに埋め込んだ長さと SHA-256 に一致する場合のみ展開。本人用の一時領域で登録・DPAPI 保護した後に配置し、既存の登録先は上書きしない。配布物更新時は起動アプリも再生成する。外部配布には起動アプリ自体の署名、使用許諾、更新と撤去方法の検討が残る。

```powershell
$env:DG_KIT_BOOTSTRAP='1'
$env:DG_INSTALL_ONLY='1'
python -X utf8 ops/windows_kit_queue_test.py
```

[初期導入試験](../../ops/windows_kit_bootstrap_test.py) は Chrome で保存した ZIP を検査し、空の LOCALAPPDATA と OS 標準の PATH で起動。配布 ZIP 233,008,153 バイト。閲覧者の取得拒否、再発行前のコード、配布物の1バイト変更、同一コードの再取得、既存登録先の上書き拒否に成功。登録キーを読み戻して署名付きの事前照会に成功。内側の1,603ファイルを照合し、Python・Pillow、.NET 3ランタイム、合成色のH.264符号化とffprobe検査に合格。試験後に一時環境とDockerボリュームを削除。

初回は対話画面の保護チェックで録画前に停止した。再試験は次節に記録。実際の未導入OS、SmartScreenを含む手動起動、別端末は未証明。

### 初期導入後の接続断と操作不可時の保全（2026-12-27）

[配布結合試験](../../ops/windows_kit_queue_test.py) は配布元と受信側を分けて動かせる。新しい [試験用中継](../../ops/windows_kit_remote.py) はブラウザーが取得した起動 ZIP のファイル構成、EXE の内容、証明書、ポートを照合し、一時領域を受信側の本人用 TEMP に作る。端末登録コードは標準入力で渡す。受信側の WSL は試験を制御し、配布版自体は Windows 上で動く。既存の端末登録先を変更しない。

- `DG_KIT_BOOTSTRAP=1` と `DG_KIT_TRANSPORT=wsl`、`DG_INSTALL_ONLY=1` を指定して、ローカル WSL から Windows への登録と検査を実行。端末署名、1,603ファイル、H.264検査が成功。停止後の試行フォルダは0件。
- 上の条件に `DG_KIT_DISCONNECT=1` を加え、受信側の準備完了後、再生を指示せずに制御入力を閉じた。受信側の切断検知・撤去完了を照合し、フォルダの残存は0件。転送中の強制終了・電源断では同じ結果を保証しない。
- `DG_KIT_BOOTSTRAP=1` と `DG_KIT_LOCKED=1` だけを指定し、操作できないデスクトップでネイティブ起動を確認。Chromeから2回の予約を作成した後、Run.exe は実行権を取得する前に終了コード20で停止した。予約の内容と待機状態が不変、試行・録画とも0件で、利用者の取消が成功した。試験版 ZIP は233,008,358バイト、SHA-256 は `ca7981282475e71f5e45a3f16ed3b85523173c00c522cec536a67dcb6c6b1c9a`。
- 物理機向けは `DG_KIT_BOOTSTRAP=1` と `DG_KIT_TRANSPORT=ssh`。許可済みの接続先・ホスト鍵に紐づく A09 の一時 SSH 制御接続を `DG_OBSERVER_SOCKET` で指定する。制御接続ではループバック限定のリモートポート転送を許可し、実行後に転送を解除する。両側の WSL と Windows 間で localhost が使えることが前提。LAN 向けのリスナーやファイアウォール設定は追加しない。受信側からの試行 ID と SHA-256、撤去完了を検査し、Web 再作成後の動画と照合する。この経路での実機試験は未実施。

各条件は別のプロセスで `python -X utf8 ops/windows_kit_queue_test.py` を実行する。待機中の保全試験と、操作可能な画面での録画成功は別の判定とする。

### 操作可否の診断と実画面の再試験（2026-12-27）

前回の判定値 false はロックの証明にならない。再確認時はプロセスとアクティブなコンソールがともに Session 2、WinSta0 の Default に対する入力デスクトップ取得と前面ウィンドウの確認に成功。以前の失敗時に個別の戻り値を取得していないため、その原因は不明。[診断処理](../../runner/windows_probe.py) は入力デスクトップの取得、名前の読取、入力先の不一致、セッション番号の取得、Session 0、前面ウィンドウの取得を区別する。ウィンドウ名や画面内容は診断に含めない。

`DG_KIT_BOOTSTRAP=1` のみを設定して `python -X utf8 ops/windows_kit_queue_test.py` を実行。配布版で2件の実画面録画が成功。診断修正後も再ビルドして再度2件成功。後者の ZIP は233,008,668バイト、SHA-256 は `97d823a51725df9586ebea5e5dbd62ee11537dd76ef6ef0b6047c22fdbff93cc`。試行 1f7e406b と 2eee6630 について端末出力と Web 再作成後の保管庫の動画 SHA-256 が一致。全編復号、権限拒否、Range 取得、閲覧後の試行不変を確認。ログは `artifacts/kit-native-diagnosis.log`。別マシンの新規配布は SSH 認証未成立のため未実施。

### 強制終了後の試行フォルダ回収（F10、2026-12-27）

[試行領域の管理](../../ops/windows_kit_workspace.py) を配布ランナーの録画と同梱ツール検査に適用。展開先は `%LOCALAPPDATA%\Demiglace\Trials\<ランダムな32桁のID>`。隣接する .lease ファイルを排他オープンし、試行領域の名前、ボリューム、ファイル ID、作成時刻を記録してから展開を開始する。直接起動する子プロセスにも排他ハンドルを継承する。通常終了時は即時撤去し、異常終了時は次のランナー起動または同梱ツール検査で再照合する。既存の端末登録と配布用 ZIP は対象外。

管理記録が存在しない、内容が異なる、使用中、再解析ポイントがある場合は削除しない。旧版の TEMP 内の試行、起動アプリのインストール途中、配布元 VM 自体の回収は別の管理範囲。OS 電源断や同一ユーザーによる検査中のファイル差し替えに対する保証は未検証。次回起動時の回収はサーバーの過去の判定や回収失敗を変更しない。

`python -X utf8 ops/windows_kit_workspace_test.py -v` で実プロセスの強制停止、直接の子が残った状態、別フォルダへの置換、台帳破損、ジャンクション、例外終了を5試験で検証した。既存の管理外ファイルを維持し、排他ハンドルを保持した子の終了後に回収した。

配布結合試験 `DG_KIT_BOOTSTRAP=1` は、空のユーザー用フォルダに導入した同梱 Python で試行領域と合成ファイルを作り、そのプロセスを強制停止した。次の検査で1件回収し、端末署名、Chrome からの2回予約、実画面録画、Web 再作成後の SHA-256 一致と復号に成功。各回の終了後に Trials が空であることを確認。試行 a43c4e97 と c82faf7b、ログ `artifacts/kit-workspace.log`。試験用配布 ZIP は233,010,672バイト、SHA-256 は `48f7d53d22e1357a30bc12d42569735ce67a28f8a5deb1c31fc5474192b5c987`。録画処理そのものを途中で強制停止した結果は未確認。

### 録画中にランナーが終了した場合（F10、2026-12-27）

[起動アプリ](../../ops/kit-starter/src/main.rs) は再生前に自プロセスを Windows Job に所属させる。最後のハンドルが閉じると配下の録画処理と合成アプリも終了する。Job を構成できない場合は予約を取得しない。

[端末ランナー](../../ops/windows_kit_runner.py) は取得した試行 ID を作業フォルダ名に使う。展開前にサーバー、端末、予約、試行、実行権を Windows DPAPI で保護し、端末ごとの排他ファイルに保存する。次回の予約取得前に残置を回収する。フォルダと管理ファイルの消失を確認し、署名付きの状態照会で同じ試行と確認できた場合に限り後処理を報告する。実行中なら失敗、取消中なら停止、期限切れなら失効を維持する。解放済みなら二重送信しない。照合不能なら保護ファイルを保持し、新規取得を止める。

- [復旧試験](../../ops/windows_kit_recovery_test.py) 4件で作業中の保護、接続先と予約の不一致、期限前の中断と取消、解放応答の欠落を確認。
- 再現には `python -X utf8 ops/windows_kit_portable.py` で配布物を作成し、`DG_KIT_BOOTSTRAP=1` と `DG_KIT_INTERRUPT=1` を指定して `python -X utf8 ops/windows_kit_queue_test.py` を実行する。試験専用の対話画面とローカル Docker を使う。
- 保証範囲は実行権の保存後に起動アプリが終了し、同じ端末登録と本人プロファイルを使える場合。取得応答から保存までの中断、電源断、登録情報の喪失は未検証。手動で保護ファイルを削除してもサーバー側の後処理は完了しない。

実測ログは `artifacts/kit-interrupt.log`。配布 ZIP の SHA-256 は `e881a55357d7b120e8458d9d91abf82927735c99c0e7dccfdfcefcb59680f999`。試行 0213d738 のフレームファイル生成中に Run.exe を強制終了。子プロセスの終了と予約の blocked を確認。再起動で残置1件を回収し、expired を維持して failed / released になった。録画イベントと自動再試行は0件。新規予約の a884516d と eed1c80b は録画に成功し、Web 再作成後も動画の SHA-256 一致、全編復号、Range 取得、閲覧権限の分離を確認した。

### 予約取得中に応答を失った場合（F10、2026-12-27）

Windows Kit は署名付きの取得要求を送る前に、サーバー、端末、取得用の一意な実行権、継続対象の予約 ID を DPAPI で暗号化して保存する。書込み、同期、同一ディレクトリ内の名前変更まで成功してから送信する。取得できた場合は予約 ID と試行 ID を含む記録に置き換えてから展開する。待機対象がなければ記録を消す。同じ端末の並行起動はファイルの排他ハンドルで防ぐ。空の `.lock` はプロセス終了後も残るが、ロックの有無はファイルの存在では判定しない。

次回起動時に取得前の記録が残っていれば [署名付き resolveClaim](../../src/Dispatch.cs) を使う。新たな予約の取得や再生はこの照合では行わない。

| サーバーの記録 | 復旧動作 |
| --- | --- |
| 未取得 | 実行権を使用済みとして保存。後着した同じ実行権での取得は 409。再照合は同じ結果を返す。 |
| 取得済み | 当該端末の試行を返し、継続先と作業領域を照合して中断後の後処理に合流する。 |
| 別端末、応答不明、継続先不一致 | 保護記録を維持し、次の取得を停止する。 |

サーバーを先に更新する。旧サーバーで新しい照合操作が拒否される場合は、記録を残して更新後に再開する。電源断時のストレージ書込み保証、サーバーと端末を別時点に復元した場合、登録の喪失は検証範囲外。未取得記録は復旧照会時にのみサーバーへ追加し、通常の空振りでは追加しない。記録の自動削除は未実装。

[結合試験](../../ops/windows_kit_queue_test.py) は `DG_KIT_BOOTSTRAP=1`、`DG_KIT_INTERRUPT=1`、`DG_KIT_CLAIM_LOSS=1` で実行。未到達と応答消失をテストクライアントで模擬し、実際の署名付き API と SilverHamu で結果を照合した。未到達は予約不変で遅延取得 409、別端末の照会 403。受付済みの試行 5636eb95 は claim、failed、released の3イベントだけで終了した。録画中断 d7664e63 の回収後に d781956e と c4fb4c15 の動画を保管庫から取得し、端末側の SHA-256 と一致した。ログは `artifacts/kit-claim.log`。配布 ZIP は233,011,910バイト、SHA-256 は `66709e33bfa9b1726449698f175cad071a807bacad3c3b939878264a48da1c6a`。復旧試験は8件に拡張し、同期失敗、置換失敗、継続先不一致、並行起動を追加確認した。

## Session 0 から対話セッションへの再生指示（2026-12-27）

[試験用ブリッジ](../../experiments/aws-agent/SessionBridge.cs) は同じ Windows ユーザーの試行別の名前付きパイプを使う。制御側は Session 0 かつ管理者権限が無効、対話側は Session 0 以外を要求する。両側が OS のパイプ API で相手のセッションを照合する。対話側は事前配置した試行 ID が一致した場合に固定の合成検体だけを再生する。制御側は操作記録の SHA-256 を受け取り、その値を返す。これは通信確認用で、記録の内容やプロセスの真正性を独立に保証しない。

**今回の判定は保留。** 本人の通常権限での S4U 登録は 0x80070005。許可を得て登録・削除用スクリプトを昇格し、本人、S4U、RunLevel 0 で2回試行した。初回はパイプ接続待ちでタイムアウト。終了コード取得を追加した2回目は Session 0 の確認後、管理者ロールが有効だったためコード17で停止。再生には進まず、試験後の一時タスクは0件。両セッションを通した成功、別ユーザー間の ACL、実 EC2 は未検証。次は管理者グループに属さない試験専用ユーザーが利用できる隔離環境で確認する。

- [拒否試験](../../ops/aws_session_guard_test.ps1) で対話側からの制御起動、不一致の試行 ID、同一セッションの疑似サーバーを拒否し、Helper の起動前に停止した。
- [録画回帰](../../ops/aws_recorder_test.py) の `--agent` で同一セッションの3試験が合格。保存失敗・成功・異常終了、重畳検査、強制終了時の回収を含む。
- [分離試験](../../ops/aws_session_test.ps1) は 標準ユーザー本人による手動試験。[登録・削除](../../ops/aws_session_task.ps1) と [合成検体の実行](../../ops/aws_session_test.py) を分離する。パスワードの保存、権限付与、サービス登録は行わない。

### 非管理者環境の準備と実行主体の照合

#### 開発ツールのない隔離端末向け検証パッケージ（2026-12-28）

**ZIP 転送前の確認（#50）**　標準ユーザーの対話デスクトップで、まず検査スクリプトだけを実行する。2026-12-28 の検証用スクリプトは 10,007 バイト。事前に別の信頼できる経路で SHA-256 を確認する。端末ポリシーが拒否する場合は中止する。

```powershell
& {
    $probe = '.\session-lab-624e7d3a9cd7-probe.ps1'
    if ((Get-FileHash -LiteralPath $probe -Algorithm SHA256).Hash -ne '3b8ae521ee6ffd964f436f03a4e736d489da8f4491c0eae51a5efd669ea83c65') { throw 'Unexpected script' }
    & $probe -HostOnly
}
```

| HostCheck | 意味 |
| --- | --- |
| standard-user-required | 管理者グループ外の標準ユーザーが必要 |
| task-folder-denied | タスク登録先のファイル作成権限を確認できず、ACL で拒否 |
| batch-denied | バッチログオンの拒否に一致 |
| batch-not-assigned | バッチログオンの許可に一致なし |
| rights-unknown | 権限情報の不足。許可・拒否を推定しない |
| prerequisites-observed | 検査項目を満たした。S4U 登録・起動は未検証 |

端末だけの確認では KitChecked=false、Ready=false、Missing=null。本人不一致、対話画面の喪失、昇格実行では中止する。[転送処理](../../ops/session_transfer.py) は通常 prerequisites-observed でだけ ZIP を送る。一時付与を別途許可された場合のみ、限定した未付与・照合不可の結果で保護配置に進める。転送処理そのものは権限を変更しない。今回の実測では一時付与だけで登録できなかったため、同じ条件での反復は行わない。

展開検査では同じ場所に session-lab-624e7d3a9cd7.zip を置き、同じスクリプトを -HostOnly なしで実行する。ZIP のハッシュを照合したハンドルから一時展開し、実行後に一時展開先を削除する。KitChecked=true のときの Ready はツールと対話環境の検査結果に限定する。HostCheck と RegistrationAttempted も確認する。検査中にセッション・本人・権限判定が変化したら転送処理は停止する。どちらの検査も登録・昇格・録画・外部通信を行わない。

再生成と検査は `python -B -X utf8 ops/session_preflight_test.py 624e7d3a9cd779c1c9d2e71fa12e095d7598407102ce2d57d54cb449e846fea9`。既存の同名 ZIP に付随する旧 .ps1 は維持し、新しい検査は -probe.ps1 を使う。権限判定は ops/session_host_test.ps1、転送順は ops/session_transfer_test.py で確認する。

[生成と試験](../../ops/session_kit_test.py) は `python -B -X utf8 ops/session_kit_test.py` で実行する。通常配布 ZIP は登録用スクリプトと検証専用の入口を含まない。検証用 ZIP はローカル試験専用で、クラウドへの転送や一般配布の対象外とする。

1. 管理者が別途記録した ZIP の SHA-256 と照合してから、専用端末の管理者だけが書き込める空のローカルフォルダーへ展開する。試験ユーザーには読み取りと実行のみを許可する。内蔵の一覧だけでは ZIP の出所を保証できない。検査後の差し替えを防ぐため、試験ユーザーが書き換えられる場所から実行しない。
2. 標準ユーザーの対話画面で展開先から `powershell.exe -NoProfile -File .\ops\aws_session_portable.ps1` を実行する。既定は事前検査のみ。ファイルの過不足・変更、起動引数、同梱ホスト、端末の前提を確認する。制御側の起動には同梱 dotnet.exe と Agent.dll の絶対パスを使う。対話セッションでの制御起動は終了コード 10 が正常な拒否となる。
3. Ready が true で、個別に登録と削除が許可された場合のみ、同じコマンドに `-RegisterForReplay` を付ける。標準ユーザー本人が登録し、実行前にデスクトップ所有者・S4U・権限・アクション数・起動先・引数・作業場所を再照合する。終了時にタスクの削除を確認し、専用の展開先を撤去する。

今回の ZIP は `session-lab-34f42b0af8de.zip`、SHA-256 は `34f42b0af8def9773715bfddf4b5672b65eda62316a36d2f271a642b8ec7f0e3`。Windows PowerShell 5.1 で OS 標準 PATH、空白を含むパス、未登録のタスク定義、引数差し替え拒否、同梱ホストの改変・欠落拒否を確認した。通常配布版は隔離ツールと合成 H.264 の試験に成功。記録は `artifacts/session-lab.log` と `artifacts/session-regular.log`。この PC は管理者所属のため Ready=false。登録・昇格・別端末への転送は行っていない。実際の S4U 起動とセッション間の再生は未証明。

#### 検証用キットでの証拠保存と再照合（#50・A07）

証拠保存に対応する検証用 ZIP は `session-lab-a92a22cf8acc.zip`。SHA-256 は `a92a22cf8acc9d8c9476430d0f929010b4169fc83e4f7da11af8be697c466a1b`。上記の旧版とは区別する。

[試験プログラム](../../ops/aws_session_test.py) は合成再生の成功後に `capture.mp4`、`steps.json`、受領確認に使った `agent.json` の原本だけを ZIP にする。再照合に成功した ZIP を、対話ユーザーの `%LOCALAPPDATA%\Demiglace\session-evidence\<ハイフンなし試行ID>.zip` にハードリンクで確定する。ローカルのハードリンク対応ボリュームが必要。同じ試行IDで上書きしない。保存した証拠はキット撤去後も残るため、試験記録と一緒に保管期限を管理する。デミグラスへの自動送信は行わない。

実行時に出力される試行IDと ZIP の SHA-256 は別途記録する。証拠の保存とタスク削除の成功は個別に確認する。同じユーザーで同じキットの展開先から次を実行する。再照合だけならタスク登録や昇格は発生しない。

```powershell
powershell.exe -NoProfile -File .\ops\aws_session_portable.ps1 -VerifyTrial $trialId -EvidenceSha256 $zipSha256
```

照合範囲は ZIP の一致、試行ID、記録上のセッション区分、操作原本と受領値、合成検体のハッシュ、MP4 のハッシュ・再生時間・フレーム数・H.264 復号。記録した主体の真正性や画面内容の意味は保証しない。[試験](../../ops/session_evidence_test.py) は合成したセッション情報とテストパターンを使う。実際の Session 0 成功の証拠には使わない。ログは `artifacts/session-evidence.log`、`artifacts/session-kit-evidence.log`、同一セッションの動作確認は `artifacts/session-desktop-evidence.log`。

#### 予約と録画 ZIP の結合試験（#50・A07）

予約ID指定と受け渡しに対応するキットは `session-lab-5d6d4f720c47.zip`、SHA-256 は `5d6d4f720c47a53fb08bff8b860992ed8eaaca5b5db9445eec58a7766e7bde03`。検証専用。通常版の配布設定は変更しない。

1. 制御側はキット作成時と同じ合成検体と同じ DPI を使う。試験担当者だけが読み書きできる専用フォルダーを用意し、`python -B -X utf8 ops/aws_transfer_test.py --session-inbox <専用フォルダー>` で使い捨ての Docker 環境に課題と再生予約を作成する。表示される QueueAttempt はサーバー発行の試行 UUID。待機中は約8秒ごとに予約を確認し、最長540秒で打ち切る。
2. 標準ユーザーと配置用の別管理者が利用でき、個別に承認された場合だけ、事前検査済みのキットから `powershell.exe -NoProfile -File .\ops\aws_session_portable.ps1 -RegisterForReplay -QueueAttempt $trialId` を実行する。試行 UUID を省略した単独試験の ZIP はこの予約には使えない。
3. 端末から同じ専用フォルダーにアクセスできる場合、手順2のコマンドに `-Inbox $folder` を付けると、試験とタスク削除の成功後に ZIP を照合し、ハイフンなしの試行 UUID 名で ZIP、次に `.sha256` を配置する。共有設定や権限の変更は行わない。指定しない場合はローカル保管のみ。ハッシュは誤転送の検出用で、送信元の本人確認には使えない。
4. [取り込み処理](../../ops/session_vault.py) は ZIP 3 MiB、動画1 MiB を上限に、試行・検体・操作記録・時刻・動画・DPI を照合してからキューを進める。Web には判定用の観測値と動画を送る。保存した動画を読み戻してハッシュを確認し、Web 再作成後に権限、部分取得、復号、Chrome での手順位置への移動を確認する。終了時に Docker 内の課題と動画は消える。元の ZIP と受け渡しファイルは自動削除しない。

自動試験は `python -B -X utf8 ops/aws_transfer_test.py --session-fixture`。同一デスクトップで WPF を動かして録画し、セッション受領情報だけを合成する。実 Session 0、端末間転送、本番の永続登録は証明しない。待機処理は `python -B -X utf8 ops/session_vault_test.py` で検証する。記録は `artifacts/session-vault.log`、`artifacts/session-vault-inbox.log`、`artifacts/session-vault-kit.log`。

**転送のみの再試行**　制御側が同じ試行を待機中で、端末でタスク削除と再生成功を確認済みの場合に次を実行する。登録・昇格・再録画は行わない。試行が期限切れの場合は新しい予約に旧 ZIP を流用できない。

```powershell
powershell.exe -NoProfile -File .\ops\aws_session_portable.ps1 -VerifyTrial $trialId -EvidenceSha256 $zipSha256 -Inbox $folder
```

送信先は端末側から見た既存の専用フォルダーで、キット展開先や原本の保存先とは分ける。Windows の同一フォルダー内で上書きしない名前変更を使用する。同一内容は再利用し、異なる ZIP、異なる完了ファイル、完了ファイルだけがある場合は停止する。端末での配置成功は制御側の取り込み成功を保証しない。手動で受け渡す場合は ZIP を先にコピーし、最後に同名の `.sha256` に64桁だけを ASCII で書く。

同一 PC の別フォルダーで中断・再送と競合を検証。記録は `artifacts/session-delivery.log`、`session-delivery-receiver.log`、`session-delivery-vault.log`、`session-delivery-kit.log`。別 PC の共有フォルダー、実際の S4U 終了後の自動送信、通信断が続いた場合の一時ファイル撤去は未確認。

#### 登録者とデスクトップ所有者

登録プロセスはデスクトップ所有者と同じ標準ユーザーで起動する。登録前に対話セッションの Explorer の所有者 SID を取得し、登録側でも独立に照合する。タスクの実行主体と実行権限はこのデスクトップ所有者に指定する。タスク起動前に所有者、S4U、RunLevel 0 を再照合する。制御プロセス内の管理者拒否も維持する。

`pwsh -NoProfile -File ops/aws_session_test.ps1 -PreflightOnly` は登録も昇格もしない。Windows PowerShell と PowerShell 7 で現在の PC は DesktopOwner=True、StandardUser=False、RegistrationAttempted=False だった。通常トークンで無効化された管理者グループも検出するために whoami のグループ SID を使う。通常実行もこの条件では登録前に停止する。

[拒否試験](../../ops/aws_session_guard_test.ps1) は実行主体を名前と SID で照合し、別主体・別ログオン種別・昇格指定を合成タスクで拒否した。実タスクの登録とセッション間再生は、管理者グループに属さない試験用ユーザーの対話デスクトップと配置用の別管理者が用意できた段階で検証する。

### 指定先の事前調査と持ち込み用試験一式

別 PC の SSH 接続先は WSL Ubuntu。Windows 側の読み取り専用確認では、対話セッション 2 の Explorer 所有者と実行者が一致した。非昇格だが管理者グループに所属する。.NET 10 の Windows Desktop と ASP.NET Core は導入済み。PATH 上の Python は WindowsApps の別名で、実行できる Python と Pillow は未確認。ffmpeg と ffprobe は PATH 上に見つからなかった。別ユーザーの使用、権限変更、UAC、タスク登録、インストール、試験一式の転送は行っていない。

[試験一式の作成](../../ops/aws_session_bundle.py) は既存の Release 出力と固定の合成検体を使用する。手元で `python -B -X utf8 ops/aws_session_bundle.py` を実行し、33ファイルと SHA256SUMS を含む ZIP を展開、全ファイルを照合し、拒否試験と同一対話セッションの録画・MP4復号を確認した。ZIP の SHA-256 は `a080453e6a6350396c8d0d51e29fb845f1360dfd2a86ea26d761a46f94257eaf`。この試験はセッション間の成功を証明しない。

標準ユーザーで使用する隔離環境に .NET 10 の両ランタイム、Python と Pillow、libx264 対応 ffmpeg、ffprobe が必要。展開先は配置用管理者と実行ユーザーの双方から同じ絶対パスで参照できる場所を使う。アーカイブのハッシュと展開内容を確認し、展開先で次を実行する。いずれもタスク登録は行わない。

```powershell
powershell.exe -NoProfile -File .\ops\aws_session_test.ps1 -PreflightOnly
pwsh -NoProfile -File .\ops\aws_session_guard_test.ps1
```

拒否試験は PowerShell 7.3 以降を使用する。事前検査の Ready は前提条件のみを表す。管理者の UAC 承認は保護配置と撤去を担うプロセスの起動時のみ。試験は対話画面を使うため、通常作業と分離する。

## 模擬S3経由の回収と削除再開（2026-12-27）

[転送処理](../../ops/aws_s3.py) と [模擬バケット](../../ops/aws_s3_mock.py) を使い、合成WPFを Windows で録画。AWS 認証情報は合成値を指定し、SDK の外向き HTTP 送信を禁止した。Docker のビルドや依存パッケージ取得は別工程。

1. ゲスト側で試行ID・検体・時刻・ハッシュを照合し、試行別に MP4（最大1 MiB）、最後に steps.json（最大16 KiB）を条件付きで保存する。既存ファイルと内容が異なる場合は停止する。
2. 管理側は別途受け取った要約の SHA-256 と照合し、動画も検査する。デミグラスに保存後、権限のある利用者が取得した動画と時刻情報を確認する。照合失敗時は両ファイルを残す。
3. 管理側に削除用の記録を保存し、ETag が一致した対象のみ削除する。応答消失時は記録を読み直し、削除済みの対象を除いて再開する。試行の保存先に残存があれば解放完了に進めない。

結合試験は保存失敗で再現、修正版で非再現、異常終了で判定不能。模擬S3の転送物とゲスト領域を撤去し、Web 再作成後に3本のハッシュ、Range、全フレーム復号、権限拒否、再実行なしを確認した。空の模擬バケットも削除した。[異常系8件](../../ops/aws_s3_test.py) は PUT 応答消失、削除応答消失、差し替え、要約の競合、保存確認失敗、破損、別試行・サイズ超過、未知の残存を検査した。

### 保存応答が消失した場合の再開（#50）

管理側の信頼済み領域に、転送前に `<試行ID>.json.pending`、保存照合と最終イベント応答後に `<試行ID>.json` を作る。両方とも同一ディレクトリの一時ファイルを書き出して fsync し、ハードリンクで既存ファイルを上書きせずに公開する。2件を対で保管する。中断時の一時ファイルは削除許可に使わない。

- pending のみなら、元の試行・リース・検体・環境で `commit` を再実行する。要約ハッシュ、ETag、環境などが異なる場合は転送を止める。同じイベント番号・同じ内容の再送は Web の受領記録で重複を防ぎ、保存動画を再照合する。新規の録画や別の試行は開始しない。
- 確定記録があれば `resume_cleanup` を使う。新形式では pending と照合し、古い形式の確定記録は従来の検査で扱う。削除応答の消失時も試行の残存確認を終えるまで解放しない。

2026-12-28 の模擬S3試験で recording、collected、failed の各受付直後に応答を落とし、管理側オブジェクトを作り直した。3試行とも録画イベント1件、番号の連続、解放後の再生を確認。異常系は計11件で、書込失敗、確定記録の公開失敗、環境変更、記録の不一致も検査した。ログは `artifacts/s3-interrupted.log` と `artifacts/s3-atomic.log`。

単一書込元・バージョニングなし・単一 PUT の想定。元のリースと環境は呼出元が保持し、同じプロセス内で復旧した。ホスト喪失・電源断後の永続性、実S3の権限、通信経路、課金、VM削除後の再生は別途確認する。

### 管理プロセスの強制終了と引継ぎ（#50）

Windows で [再開処理](../../ops/aws_s3_restart.py) は、元のリース、試行、保存先、要約ハッシュ、検体と環境を試行別の DPAPI ファイルに保存する。Windows の同じユーザーが試行 ID を指定して復号し、保存先と Web の試行 ID を確認する。確定記録があれば削除の続きだけを行う。試行違い、保存先違い、破損、既存記録への上書きは拒否する。

2026-12-28 の [プロセス試験](../../ops/aws_s3_restart_test.py) は、各試行の Web 受付直後（recording、collected、failed の各1回）と最初のオブジェクト削除直後に子プロセスを強制終了した。3試行で計6回。別プロセスから再開し、録画の重複なし、試行の解放、Web 再作成後の動画復号、模擬バケット撤去まで確認した。ログは `artifacts/s3-process.log`。模擬S3、Web 操作の中継、動画の照合、最終解放を担当した親プロセスは継続稼働した。端末の電源断やリース期限切れの実証は含まない。

Windows 用の pywin32、Pillow、requests、cryptography がある録画用仮想環境と下記の模擬S3依存関係を使う。

```powershell
$env:PYTHONPATH=(Resolve-Path artifacts/aws-s3-mock).Path
./artifacts/capture-env/Scripts/python.exe -B -X utf8 ops/aws_s3_restart_test.py -v
./artifacts/capture-env/Scripts/python.exe -B -X utf8 ops/aws_transfer_test.py --mock-s3-restart
```

既存の録画試験環境で、リポジトリ直下から専用の PowerShell を使う。

```powershell
python -m pip install --target artifacts/aws-s3-mock "moto[s3]==5.2.7" "boto3==1.45.8"
$env:PYTHONPATH=(Resolve-Path artifacts/aws-s3-mock).Path
python -X utf8 ops/aws_s3_test.py -v
python -X utf8 ops/aws_transfer_test.py --mock-s3
```

### ユーザー切り替え時の事前確認（#50）

別ユーザーの Explorer が残るため、実行セッション内の所有者一致だけでは判定しない。事前確認と登録側で [WTSActive](https://learn.microsoft.com/en-us/windows/win32/api/wtsapi32/ne-wtsapi32-wts_connectstate_class) と実行スレッドのデスクトップが [入力先であること](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getuserobjectinformationw) を確認する。タスク実行前、対話側の再生開始前にも再確認する。切断、状態不明、入力先不一致なら中止する。試験後の証跡検証だけなら対話画面は不要。

2026-12-28 に Windows PowerShell 5.1 と PowerShell 7 で事前確認と `ops/aws_session_guard_test.ps1` を実行。実行中のデスクトップを認識し、管理者所属で登録せず停止。切断・入力不可は合成条件で拒否を確認。5.1 の拒否試験では所有者本人だけを許可するパイプ ACL を明示する。実際の別ユーザーへの切り替え、録画開始後の切り替えは未検証。

キットは `artifacts/session-lab-1c284665d98d.zip`、SHA-256 は `1c284665d98df3704af5486b35a706d77c9f7c4f387904de8d28973415e294af`。隔離した PATH での試験は `artifacts/session-active-kit.log` を参照。

## 費用の扱い

AWSの上記仕様ではエンドポイント利用自体の追加料金はなく、別AZの接続では転送費が発生する。同一AZに限定し、管理通信は少量とする。見積もりの `--control` は念のためインターネット送出単価で計上する予備枠（GB）。実測やトンネル固有の請求単価を表さない。S3保存量には重ねない。

[前回の試算条件](aws-poc.md)で回収1 GBに管理通信0.01 GBを加え、東京 t3.medium は税抜0.157499 USD、仮定の為替等で31円。米国2地域の t3a.medium は0.124221 USD、25円。AMI・監視・証明書等の配賦、実通信量、月次残額、実効権限は未確定。実行承認には使わない。

```powershell
python -X utf8 ops/aws_fixture.py
python -X utf8 ops/aws_desktop_test.py
python -X utf8 ops/aws_total.py --control 0.01
```

### 録画途中のセッション切断（#50）

事前確認と録画で同じ DesktopProbe.cs を参照する。フレーム取得中・書込前・操作前・時刻情報確定前に接続と入力先を検査し、失敗を検知した試行は再接続しても無効とする。検査間の瞬間的な切断は検知できない場合がある。PowerShell 5.1 と 7 の合成中断検査、展開後の通常 WPF 再生と MP4、ローカル用キットの検査に成功。実ユーザー切替中の録画は未実証。ログは artifacts/capture-session.log と artifacts/session-capture-kit.log。更新版は artifacts/session-lab-7fa93c622830.zip（SHA-256 7fa93c622830d30b5082de0ab3c74860cb2a5fd4a9aa75f783d89e46a4f996df）。事前確認用 C# ファイルを含むためクラウド送付対象外。

### 別PCの非管理者ユーザーによる実機検証

2026-12-28、Windows の TEST、WSL Ubuntu の test で SSH ホスト鍵を別経路で照合し、Windows のセッション3でデスクトップ所有者一致・標準ユーザー・x64を確認。Windows PowerShell の既定は Restricted。最初の転送は実行ポリシーで停止し、一時配置を撤去した。本人の許可に基づき試験プロセスに限り RemoteSigned を指定し、MachinePolicy または UserPolicy がある場合は停止する。ユーザーと端末の設定は変更しない。

検証キットは session-lab-451ec087826d.zip（SHA-256 451ec087826db60dddab80a2c56fb1a0b130e0c6e0a1f407ad1abe6e27546502）。この版の事前確認スクリプトの SHA-256 は b4f2d864dd63c6e4c8a5ef9ac5c8a04f9ff821feb6a6d3ddfc48f8808636620c。通常権限で Ready=true、Missing=[]。管理者保護された配置先の同梱 Python で対象端末の DPI を測定し、管理側の ops/aws_transfer_test.py に --session-inbox と --session-dpi 96 を指定して公開レシピに固定した。

最初の登録要求 f1a9a8b6-f9eb-4230-ab18-6ec8c46089b9 は Windows が2回目の UAC をキャンセルとして返した。登録・録画は未実施。保護配置と転送先の両方を撤去。以後は管理側の受信中止を試行ID別の .cancelled で通知する。中止と不正なチェックサムを区別する試験を含め ops/session_vault_test.py は5件成功。

再試行 105a6716-8367-40ae-9d33-7f1be18af8d7 では、保護配置・2回の事前確認後、昇格側が終了コード1で終了した。Running の記録はなく、タスク開始・Session 0・録画を証明できない。タスクが存在しないこと、保護配置と転送先の撤去、隔離コンテナとボリュームの撤去を確認した。ログは artifacts/sl3-repeat.log。

診断版 session-lab-8de0b3fdb1da.zip は、制御側の起動前に終了した場合の理由と終了コードを併記する。登録用プロセス内の例外は 0x51SSHHHH として返す。SS は01スケジューラ、02対話ユーザー、03定義、04アクション、05登録、06状態、07削除。HHHH は HRESULT 下位16ビット。スクリプト開始前の失敗などではこの番号が得られない場合がある。Windows PowerShell 5.1 と PowerShell 7 で登録時の合成例外が 0x51050005 になることと、拒否試験、ローカル用キット検査を確認した。


診断試行 01d4ca25-1817-41f3-8980-ed2572fbd264 は標準ユーザーの事前検査に合格し、別管理者からの登録段階（05）で HRESULT 下位 0x0005 を記録した。タスク残存なし、保護配置・転送先・隔離コンテナ・ボリューム撤去を確認。録画前に終了。ログは artifacts/sl3-diag.log。

[Microsoft の登録条件](https://learn.microsoft.com/en-us/windows/win32/taskschd/security-contexts-for-running-tasks#security-for-registering-tasks) に従い、別管理者による S4U 登録を廃止。標準ユーザー本人が自分のタスクを既定のアクセス許可で新規登録・実行・削除する。登録側でも本人 SID と非管理者所属を照合する。端末ポリシー等で拒否された場合は権限を変更せず停止する。

本人登録版 `624e7d3a9cd7` の試行 `705259dc-21e1-4e95-b6e1-c1ca581c127a` は保護配置の UAC 1回で対話セッション3、非管理者、本人一致、不足なしを確認。本人による登録も段階05で HRESULT 下位 0x0005。登録者の違いだけでは解消しない。Ready はツールと対話環境に関する判定で、登録権限を保証しない。実行・録画前に中止し、タスク残存なし、保護配置・転送先・隔離コンテナ・ボリューム・ネットワークの撤去を確認。受信側には中止マーカーのみ、証拠 ZIP なし。ログは `artifacts/sl3-owner.log`。次は端末側のタスク登録先への作成権限とバッチログオンの許可・拒否設定を読み取りで切り分ける。原因は未確定。

### #50 タスク登録拒否の読み取り専用診断（2026-12-28）

[診断スクリプト](../../ops/aws_session_rights.ps1) を対話ユーザーで実行する。既定では昇格しない。Explorer 所有者の一致を確認し、タスクスケジューラのルートのセキュリティ記述子に対する FILE_ADD_FILE の AccessCheck と、現在の本人・グループ SID に一致するバッチログオンの許可・拒否を調べる。RootAddFile は ACL の一つのビットの判定で、タスク登録の可否全体を保証しない。unknown は照合不能であり、未付与とは区別する。

通常権限で不明な場合は個別承認後に限り、標準ユーザーで -CheckBatchWithUac を指定する。昇格側は本人とグループの SID に対して [LsaEnumerateAccountRights](https://learn.microsoft.com/en-us/windows/win32/api/ntsecapi/nf-ntsecapi-lsaenumerateaccountrights) で照合し、該当有無だけを終了コードで返す。タスク登録と権限変更は行わない。対話トークンに含まれないグループの影響やスケジューラ側の追加制約は判定対象外。

- TEST のセッション3では RootAddFile=allowed。通常権限での照合は unknown-C0000022、昇格照合は BatchAllow=none、BatchDeny=none。バッチログオン許可の不足が候補。登録拒否の原因とはまだ断定できない。記録は artifacts/sl3-rights.log と artifacts/sl3-batch.log。
- 一時付与を伴う別試験 dg-lab-36a426d3104942da912066f71d8fe37e は事前確認合格後、Windows が配置用の Start-Process をキャンセルとして返した。診断時の昇格とは別の操作。付与、タスク登録、録画は開始されず、保護配置の残存なし・転送先撤去を確認。記録は artifacts/sl3-grant.log。

- 試行 3ad37c75-1937-460b-939f-bad3d1453ee5。TEST セッション3で先に端末検査だけを実行し、rights-unknown を確認。個別許可の下で ZIP 217,650,524 バイトを転送し、同一セッション・同一ユーザー・同一判定・不足なしを再照合。UAC 1回。管理側で許可と拒否に一致がないことを確認し、TEST 本人だけに SeBatchLogonRight を一時付与して読み戻した。本人の S4U 登録は引き続き段階05、HRESULT 下位 0x0005。許可の追加だけでは解消しない。登録者・実行者の SID や登録 API の引数、端末側の制約などを切り分ける必要がある。Session 0 と MP4 は未実証。
- 試験後に一時付与分を取り消し、本人とグループに対する許可・拒否が付与前と一致。タスク、保護配置、転送先、隔離 Docker のコンテナ・ボリューム・ネットワークに残存なし。証拠 ZIP なし、受信中止。artifacts/sl3-host-run.log、artifacts/host-preflight.log、artifacts/host-transfer.log。
### #50 登録方式の比較（2026-12-28）

`ops/session_registration_probe.ps1` の既定動作は [TASK_VALIDATE_ONLY](https://learn.microsoft.com/en-us/windows/win32/taskschd/taskfolder-registertaskdefinition) による定義検査。手元の PowerShell 5.1 / 7 で全4件に成功。登録権限はこの検査だけでは分からない。

別PCの TEST 本人で個別許可を受けた `-CheckRegistration` を1回実行。無効、トリガーなし、手動起動禁止の同一アクションを使い、各回で一意の名前について前後の不在を確認。今回の比較ではバッチログオン権を追加していない。

| ログオン方式 | 定義検査 | 登録 |
|---|---|---|
| 対話・アカウント名 | OK | 無効で作成、即削除 |
| S4U・アカウント名 | OK | 0x80070005 |
| S4U・SID | OK | 0x80070005 |
| S4U・Principal のみ | OK | 0x80070005 |

証跡は artifacts/sl3-reg.log。今回の設定で対話と S4U に差が出た。拒否の原因となるポリシーや OS 条件は特定できていない。対話タスクは Session 0 の代替には使わない。次は同一時刻の TaskScheduler/Operational の有効状態と該当イベントのエラーコードを読み取り、記録がなければ不明として扱う。大型キット再転送や同一条件での再付与は不要。

### #50 タスク登録のイベント照合（2026-12-28 JST）

[照合スクリプト](../../ops/session_registration_events.ps1) で別PCの TEST から TaskScheduler/Operational を読み取った。ローカル実行ログの時刻に前後の余裕を加え、03:51:30〜03:53:45 は合成試行の ID 完全一致、03:56:55〜03:57:30 は登録比較専用の名前形式で絞った。両方とも照合時点で disabled、該当イベントなし。過去の有効状態や拒否原因は特定できない。ログ設定は変更していない。記録は artifacts/sl3-events.log。

[合成試験](../../ops/session_registration_events_test.ps1) は Windows PowerShell 5.1 と PowerShell 7 で成功。無効なログに残る旧イベント、無関係なタスク名の除外、出力の限定、読み取り失敗と該当なしの区別、180秒の照合上限を確認した。

次は実機のログ設定を変えずに、登録 API に渡す資格情報の省略値が PowerShell の COM 呼び出しでどう表現されるかを手元で検査する。今回の結果だけでは端末側ポリシーが原因とは判断しない。

### #50 COM 引数の対照検査

[session_variant_test.ps1](../../ops/session_variant_test.ps1) は合成値6種類を Scripting.Dictionary に渡し、Item の戻り値を IDispatch で VARIANT のまま照合する。PowerShell 5.1 / 7 ともに $null は VT_EMPTY、空文字は VT_BSTR、DBNull は VT_NULL、Type.Missing は VT_ERROR、整数は VT_I4、文字列は VT_BSTR。これは辞書を介した観測で、スケジューラ内部の受信値は未観測。

同じ2環境で S4U 定義に対する [TASK_VALIDATE_ONLY](https://learn.microsoft.com/en-us/windows/win32/api/taskschd/nf-taskschd-itaskfolder-registertaskdefinition) を比較。上記先頭4種を password に指定した場合と、現行の $null に sddl の $null を明示した場合は全件受理。毎回タスクの不在を確認。既存の4条件も定義検査のみ再実行。証跡は artifacts/session-variant.log。

定義検査では引数変更の効果を判定できない。現行の登録引数を維持する。次の実機比較では Windows 標準の ScheduledTasks コマンドレットによる同一ユーザー・無効タスクの登録可否を切り分ける。別途許可を得るまで登録しない。

### #50 標準コマンドでの実登録比較

[登録検査](../../ops/session_registration_probe.ps1) に -ScheduledTasks を追加した。単独では定義作成と設定検査まで。手元の PowerShell 5.1 / 7 で無効・手動起動不可・トリガーなし・S4U・通常権限・本人を確認した。

別PC TEST で個別許可を得た -ScheduledTasks -CheckRegistration を1回実施。Register-ScheduledTask の結果は PermissionDenied (0x80070005)。COM で同じタスク名の不在を再確認。起動・UAC・権限変更なし。記録は artifacts/sl3-cim.log。前回の直接 COM 呼び出し以外でも拒否が再現した。端末の制約とアカウントの条件は切り分けられていない。引数の変更だけを目的とする反復試験は終了し、同じ非管理者条件を満たす別環境での比較を残す。

### #50 録画証跡の受け取り時の整合性（2026-12-28）

[保存・受信検査](../../ops/aws_session_test.py)で、UTC の開始時刻、正の DPI、終了コードの整数型、フレームの相対時刻、操作と観測の順序、MP4 との時間差（150 ms 以内）を検査する。保存中の異なる画面は4以上かつ該当区間のフレーム数以下、進捗変化は4以上かつデコード枚数未満とする。各値の整合性を確認するもので、動画から操作や実行主体を独立に証明するものではない。

[合成試験](../../ops/session_evidence_test.py)で修正前に22通りの不整合の受理を再現した。修正後は境界値を保持し、不整合のある ZIP を保存・配信・キュー取込時に拒否。再計算した外側のチェックサムと動画が一致しても受信箱に ZIP や完了印を作らない。session_*test.py の19件、配布キット内のオフライン確認、隔離した受信箱への配送、破損・欠損検知を確認。記録は artifacts/receipt-before.log、receipt-after.log、receipt-kit.log。旧キットに変更はない。

新しい試験キットは artifacts/session-lab-6dbcf0fcbe92.zip。手元の管理者グループ所属環境は事前確認で Ready=False、RegistrationAttempted=False。実際の Session 0 での操作・録画と実 AWS 回収は引き続き未確認。

### #50 試験キット転送中のログオン変更（2026-12-28）

同じ短いユーザー名とセッション番号が再利用される場合に備え、ホスト単独とキット展開後の2回で、キット全体の SHA-256・ユーザー SID・whoami /logonid のログオン SID から作る LogonBinding を比較する。生の SID は応答に含めない。この照合は事前確認間の変化を検出する。端末自体の認証、タスク登録の成功、2回目の検査後のログオン継続までは保証しない。

既存 ZIP session-lab-6dbcf0fcbe92.zip に対応する検査スクリプトは session-lab-6dbcf0fcbe92-probe-ebf6a550da71.ps1。SHA-256 は ebf6a550da710cef9b2c10c031b1510814cb70d53deae1968ade5cabd117ae37。checked_transfer は指定ダイジェストの先頭12桁に対応するファイルを優先し、送信前に全桁を確認する。従来名のプローブでも照合値のない応答は拒否する。

手元の Windows PowerShell 5.1 と PowerShell 7 でホスト単独と展開後の照合値一致、壊れた ZIP の拒否、展開先撤去を確認。合成試験で6条件の受理を修正前に再現し、修正後は拒否。関連21件成功。証跡は artifacts/50-logon-before.log、50-logon-after.log、50-bindings.log。別端末での S4U 実登録は未実証。

### #50 ZIP 転送前と展開前の容量検査

session-lab-6dbcf0fcbe92.zip の検査スクリプトを更新。session-lab-6dbcf0fcbe92-probe-8e9268db1ef5.ps1 の SHA-256 は 8e9268db1ef50252ff40495e4ddadb21c37e4c7aa2db5954c4c24b43178b2742。旧プローブの応答には KitSpace がないので転送を続けない。

転送先に ZIP 217,651,065 バイト、一時フォルダーに展開内容 521,326,876 バイトが必要。同じドライブ名なら転送前に合計 738,977,941 バイトを確認し、転送後は一時展開分のみ再確認する。KitSpace は archive-short、temp-short、unknown、sufficient のいずれか。先頭3種は停止。ドライブ名で判定するため別名マウントの同一性は未検証。ファイルシステム管理領域、他プロセスの領域消費、録画や保護配置用の空きは含まず、実行可能性の保証には使わない。

PowerShell 5.1 と 7 で各9件の容量判定、同梱ZIPの展開・撤去に成功。session_*test.py 21件成功。artifacts/50-space.log と artifacts/50-space-tests.log を参照。別の非管理者 Windows 端末は未確保のため S4U 比較を保留。

### #50 録画と保存の事前見積もり

同じ ZIP で使用するプローブは session-lab-6dbcf0fcbe92-probe-06a6dd4b50d1.ps1（SHA-256 06a6dd4b50d1d5693e0ef3de38a6bbaabee68b081949dd9b8c042131521501a4）。転送前と展開前の両方で KitSpace と ReplaySpace が sufficient の場合のみ進む。旧応答や不明値は拒否する。

一時展開の撤去後に C ドライブへ保護配置する実験を想定。転送済み ZIP は空きから再控除しない。Python の作業先は TMPDIR、TEMP、TMP の順で推定し、最大1600×1000、8秒、32ms間隔に対して256枚のBGRA、変換元256枚と復号257枚のPNG各7 MiB、MP4 128 MiB、付帯16 MiBで 5,554,831,360 バイトを見込む。全て同一ドライブなら転送前に 6,293,809,301 バイト。フレーム撤去後の検証は元のMP4とJSON、検証用MP4、LOCALAPPDATAの保存用ZIP 130 MiBを別に計算。出力は install-short、capture-short、evidence-short、unknown、sufficient。

空きの予約や実測上限ではない。タイマー精度、PNGサイズ、一時パスの書込不能による代替先、別名マウント、受信先、実行中の他プロセスによる消費は保証外。実機の録画とAWS回収は未検証。PowerShell 5.1/7 各11条件と実ZIPの事前検査・撤去、関連22試験を確認。artifacts/50-replay-space.log、artifacts/50-replay-tests.log。
