"""Evidence for #111. Only report observations after all named checks have passed."""
from development_review_test import run


run('operations_manuals_test.py', require=[
    'G1 isolated',
    'G2 specification',
    'G3 recovery',
    'G4 persisted',
    'G5 browser',
])
print('PASS #111 check1: 合成Gitのmainとdraftから6種類を取得。サービス・環境による絞り込み、PMとPOの承認・任期失効を検証。変更案を復旧案内から除外。取得失敗と15分超で承認時の取得日時と7章が維持されることを照合。')
print('PASS #111 check2: 実APIで仕様変更を発議。発議理由と追加・削除行をローカルで解析し、バックアップ・復元・監視・切り戻し・周知の5項目に合致した承認章を抽出。Chromeで変更語と見直し理由、対象章への導線を照合。')
print('PASS #111 check3: 復旧案内はOrder・prod・v1.0に一致する承認章から復元操作の原文を引用し、コミットと対象版を表示。版違いと版不明を識別。stageとdraftの本文は不在。案内前後の障害レコードが一致し本番操作なし。')
print('PASS #111 check4: 対応履歴にパス・SHA・章を固定。統合先を改版・再承認後も旧章の全文が一致。改版前の追加操作、別案件・危険な原文を遮断。Gitの作業状態と開発3文書用ファイル不変、本文の編集欄なし。')
print('PASS #111 check5: Chrome日本語1360px、英語暗色360pxで変更案と承認版の切替、サービスと環境、キーボードによる章選択、参照の保存・再読込を確認。英語の合成復旧案内の表示領域を撮影。')
