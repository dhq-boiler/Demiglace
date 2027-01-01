# Azure 検証前のローカル通し試験（#52）

合成 WPF で起こした保存例外、録画の受け渡し、Azure の模擬回収、費用の判定を一つの試行 ID で追う。
手元で動かすものは WPF、送信と監視のプロセス、Docker Compose 上の一時 Web と台帳。Azure の応答はすべて [試験用ハンドラー](../../experiments/cloud-contract/AzureRehearsal.cs) が返す。
クラウドの資格情報は使わない。成功しても `simulationOnly=true`、`liveAcceptance=unverified`、`actualYen=null` のままとする。

## 実行する

Windows x64 の対話セッションで PowerShell 7.5 以降、Python 3.11 以降と Pillow、.NET 10 SDK と Windows Desktop Runtime、Docker Compose、FFmpeg と ffprobe を用意する。
[WPF のビルド](../../ops/azure_wpf.py) はローカルの NuGet キャッシュを使う。コンテナーはこのリポジトリの開発用構成を使い、試行ごとに独立した名前で作る。
リポジトリのルートから実行する。出力先は毎回新しいフォルダーを指定する。

```powershell
dotnet build experiments/cloud-contract -c Release
python -B -X utf8 ops/azure_wpf_test.py
python -B -X utf8 ops/azure_rehearsal_test.py
$base = Join-Path 'artifacts' ([guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $base
python -B -u -X utf8 ops/azure_rehearsal.py --output "$base/recorded"
python -B -u -X utf8 ops/azure_rehearsal.py --output "$base/withheld" --withhold
```

2 回の実行は別々の試行になる。各試行にはプロジェクト、実行、試行、当初と更新後の見積の各 ID、実行物・シンボル・手順のハッシュを記録する。
最後の `Report SHA256` を試行ごとに別途保管する。エラー終了時の途中ファイルは合格の証拠に使えない。

## 結果を読む

| 確認項目 | 録画を受領した試行 | 転送を止めた試行 |
| --- | --- | --- |
| WPF の操作 | 空の件名で保存し、想定した例外を 1 件検出 | 同じ操作と録画を行い、退避前で転送を止める |
| 撤去後の録画 | `recording=replayed`。無音 MP4 の全 8 フレームを復号 | `recording=missing`。動画も受領票も残さない |
| 回収対象 | 自試行の VM と派生資源だけ | 録画の未着でも回収を続ける |
| 費用 | 送信から回収確認までの時間で再見積 | 成功時の再見積に使わない |
| 台帳 | 95 円を精算待ちに保持 | 同じく 95 円を精算待ちに保持 |

金額はすべて合成値。1 分単位で切り上げ、1 分 3 円と固定分 5 円で計算する。
当初の 600 秒は 35 円、期限の 1,800 秒は 95 円。例えば 37 秒で回収確認まで終われば再見積は 8 円になる。
この時間は検査待ちを含む。VM の起動時間と実際の請求額は未計測で、再見積で精算待ち額は変わらない。

## 証跡を再確認する

`rehearsal.json` に回収結果と時刻、費用、録画受領票のハッシュを保存する。録画が届いた場合のみ `recording/evidence.json` と `recording/capture.mp4` も残る。
次のコマンドは一時 Web や WPF を起動せず、実行時に別途控えたハッシュを使って再検査する。

```powershell
$pin = Read-Host '記録時の Report SHA256（64桁）'
python -B -X utf8 ops/azure_rehearsal.py --output "$base/recorded" --verify $pin
```

未着の場合も該当の出力先と値で照合できる。
この照合の対象は保管時点からの変更、記録同士の一致、撤去後の再生。元の台帳は破棄され、Azure 上の実行や請求を証明する用途には使えない。

## どこで停止するか

1. **G1　実行前**　専用の合成アカウント、リージョン、利用許可、ライセンス、作成・照会・削除権限、回収時間、費用枠を確認する。単発 500 円、月計 3,000 円、30 分の上下と境界を検査する。
2. **G2　録画**　[共通の合成アプリ](../../experiments/aws-guest/Guest.cs) と Portable PDB の対応を検査する。対象ウィンドウだけを描画し、同名の遮蔽用ウィンドウが混ざらないこと、`SaveDraft` が `InvalidOperationException` を 1 回返したこと、操作時刻と動画の一致を調べる。想定外の失敗時も先に回収を試み、試験は失敗とする。
3. **G3　復帰**　Web が受け付け、クラウドの操作 ID が手元に残る前に試験用の制御プロセスを停止する。新しいプロセスは照会だけを引き継ぐ。履歴なしや開始だけでは作成結果を確定しない。対象の異なる試行や版、改変した引き継ぎは拒否する。
4. **G4　回収**　別試行のタグは警告。自試行のディスク・NIC・IP・スナップショットが再出現したら、先の空確認を無効にする。完全な空確認を 30 秒以上離して 2 回行い、送信から 30 分未満で確定する。資源の消失は模擬応答で表現し、削除 API は呼ばない。
5. **G5　費用**　同じ試行・同じ実行物のときだけ Web が台帳から計測秒数を採用する。実請求が未確認の状態を維持する。

実機受入れには、実際の Azure での隔離と権限、Windows 対話セッション、履歴の到着と対象の一致、録画の退避、期限内の撤去、実費の別途確認が残る。[共通契約と制約](cloud.md) も参照する。
