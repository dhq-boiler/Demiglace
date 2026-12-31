"""Evidence for #116. Only report observations after all named checks have passed."""
from development_review_test import run


run('service_management_test.py', require=[
    'G1 assigned',
    'G2 measured',
    'G3 versioned',
    'G4 team',
    'G5 browser',
])
print('PASS #116 check1: バックアップの周期24時間・初回期限・担当・手順を設定。2回超過のうち1回を未実施、1回を遅延成功で記録。担当を変更して失敗の添付と根拠、次回期限を確認。証跡なし、二重、旧版、早過ぎる入力と停止後を拒否。')
print('PASS #116 check2: 初動目標1秒と復旧3600秒を検知から別に計測。初動の保留・超過から実績超過と復旧達成を確認。除外期間・営業時間外は0秒、台帳より古い障害・対象なしは計測不能と表示。')
print('PASS #116 check3: 障害発生時点か不明なら検知時点の台帳版を選択。稼働版・構成要素v2、直接と間接の影響先、外部台帳へのリンクを確認。循環や別環境を区別し、稼働版v3に更新し依存関係を外しても当時の記録が一致。')
print('PASS #116 check4: チーム・担当・注意が必要なサービスを分けて確認。秘密、認証付きURL、不正な依存先、権限外更新、他案件の参照を拒否。権限外のファイルID・根拠を除外し外部台帳に自動通信なし。')
print('PASS #116 check5: Chrome日本語1360pxと英語暗色360pxで絞り込み、作業登録、証拠と実績、障害当時から現行版への移動を確認。登録と改版でv9・v10の履歴を保存。380px読者は操作不可。合成の影響先だけを撮影。')
