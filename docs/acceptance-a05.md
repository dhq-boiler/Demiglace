# A05　STREAM DIRECTOR の結線と音声レベル

2026-12-27、試験 ID `22d5514b83864e4591f7ad5f34549d54`。**一時コピーの Debug x64 ビルドで模擬試験に合格**。実 WASAPI、実 GPU 描画、クラウド VM での実行は未検証。

## 対象とビルド条件

VisualAudioRoutingApp `6d715117cd7141fbdda611848ec722101175454c` を git archive で展開。Visual Studio 2026 Community の専用 Exp 環境で、インストーラーを除いた5プロジェクトを vs-mcp からビルドした。

- プロジェクト既定の v145 では NoiseSuppressionProcessor.h の定数式が C2131。開発手順記載の v143 では AppLog.cpp の StreamWriter 呼び出しが C2668。固定版そのままのビルドは未合格。
- 試験用コピーのみ、参照されていない定数 OVERLAP の初期化式を `FFT_SIZE - HOP_SIZE` から `512 - 128` へ置換した。両定数の値を事前照合し、ミキサー実装は変更していない。v145 で成功5、失敗0。VS の呼び出しは60秒でタイムアウトしたため、同じビルドの出力で完了を確認した。所要87秒。
- 固定版の依存関係について NuGet が YamlDotNet 16.3.0 の NU1903 を報告した。依存更新は今回の範囲外。

## 結線と判定

[追加の NUnit 試験](../ops/StreamLevels.cs) は x64 プロセスで AudioMixerBuffer に合成入力 A（左0.6、右0.1）と B（左0.2、右0.3）を接続。48 kHz、32 bit float、ステレオで、各フレームの符号を交互に変えた。各状態で480フレームを取得し、全サンプルの符号と値、ピーク、RMS を絶対誤差 0.001 以内で検査した。値はフルスケールを1とする線形振幅。

| 接続状態 | チャンネル | 許容範囲 | ピーク実測 | RMS 実測 |
| --- | --- | ---: | ---: | ---: |
| A・B の平均 | 左 | 0.399〜0.401 | 0.400000 | 0.400000 |
| A・B の平均 | 右 | 0.199〜0.201 | 0.200000 | 0.200000 |
| B 切断後の A | 左 | 0.599〜0.601 | 0.600000 | 0.600000 |
| B 切断後の A | 右 | 0.099〜0.101 | 0.100000 | 0.100000 |

接続数は2→1→0。既存の TwoSources_ConstantValues_MixedToCorrectAverage と TwoDeviceIns_ThroughMixer_OutputReceived も成功。後者では模擬リアルタイム音源2本からミキサーを経由して模擬出力が受信することを確認した。表はバッファでの測定値で、実機出力や画面メーターの値ではない。NUnit 合計3件、スキップ0件。

## VM の適格性と未検証範囲

[候補判定](../runner/stream_target.py) と [判定テスト](../runner/test_stream_target.py) で、Windows x64、実 WASAPI 確認済み、GPU 確認済み、実機限定を個別に検査。両方必須なら片方だけの VM を除外し、実機限定なら両方を備えた VM も除外した。能力不明は未確認扱い。音声デバイスの列挙や模擬試験の合格で実機確認を代替しない。判定テスト4件を含むランナー全28件が成功。実際の VM 選定処理との接続は後続のクラウド工程に残る。

## 再実行

Windows で隣接する VisualAudioRoutingApp と Unofficial-VS-MCP、VS 2026 Community の Exp 環境と v145 C++/CLI、.NET 10、ランナーの Python 依存を用意し、デミグラスのルートから実行する。

```powershell
python -X utf8 -u ops/stream_test.py
python -X utf8 -m unittest discover -s runner
```

[試験スクリプト](../ops/stream_test.py) の実行後、専用 VS の終了と一時領域の撤去を確認した。常用の vara と vara.ApiServer は試験前後とも同じ PID。常用アプリ、音声デバイス、作業ツリーの変更は行っていない。
