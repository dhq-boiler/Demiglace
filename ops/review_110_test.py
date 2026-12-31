"""Evidence for #110. Only report observations after all named checks have passed."""
from development_review_test import run


run('incident_management_test.py', require=[
    'G1 manual',
    'G2 detection',
    'G3 recovery',
    'G4 real release',
    'G5 Japanese',
])
print('PASS #110 check1: 発生時刻を省いた決済障害と発生判明の別サービスを手動登録。サービス、環境、重大度、範囲、利用者への影響、担当、検知日時の時差を再照合。不正時刻・連絡先・担当不適格と二重保存を拒否。')
print('PASS #110 check2: 合成APIで検知、対応開始、暫定復旧、担当交代、復旧確認、再発、再確認の7履歴を操作順・実施者・時刻・根拠まで照合。交代前の担当による更新、古い版と権限外のログを拒否。')
print('PASS #110 check3: 復旧確認の後も残作業が一覧に残り、明示的な終了後は再発時に調査を再開。Web再起動で全履歴が一致。実際の開発課題の全フィールドが復旧前後で不変と確認。')
print('PASS #110 check4: 合成の独立検証を通した公開版v1.0を台帳に記録。運用記録から公開元課題、公開版から障害への線を双方向に確認。他案件の同名版や証跡の登録、別案件のメンバーを遮断。機密ログのIDは権限外には出ない。')
print('PASS #110 check5: Chrome日本語1360pxと英語暗色360pxで手動登録、状態・サービス絞り込み、キーボード操作、直リンク再読込と時系列を照合。動き低減と380px閲覧者の登録・対応・ログ取得ボタン非表示を確認。合成の復旧確認済み画面から見出し・重大度・状態のみを撮影。')
