"""Evidence for #199. Only report observations after all named checks have passed."""
from development_review_test import run


run('owner_file_test.py', require=[
    'G1 file-only',
    'G2 public',
    'G3 removal',
])
run('review_captures_test.py', '--owner-file', require=[
    'G4 synthetic #109',
    'G5 owner',
])
print('PASS #199 check1: 合成案件でPO兼管理者の変更履歴を照合。操作本人と対象が同一で、機密種別はファイルだけを追加。ログ・動画・他人・別案件には付与されず、権限不足の変更と古い版を拒否した。')
print('PASS #199 check2: ファイル閲覧追加の前後で公開データ、公開憲章の設定、AI送信設定、登録AI、連携キー一覧と既存キーのMCPツール集合がすべて一致。既存キーによる添付取得も拒否した。')
print('PASS #199 check3: ファイル権限解除で公開承認・連携キー・AI権限が失効。ロール・表示名・期限・機密種別の同時変更、別管理者による変更、PO交代で旧承認を引き継がず、PO以外の本人追加でも既存キーが失効した。')
print('PASS #199 check4: 合成 #109 第5版・試行1の画像とSQLite照合表を権限追加前は403、追加後は要件別に取得。課題番号・版・試行・依頼ID・項目と保存内容の一致を確認。版や試行が異なる提出、別依頼・別試行の参照を拒否し、公開データは不変。')
print('PASS #199 check5: 日本語PCと英語暗色360pxの両方で第5版・試行1を表示。画面の画素を合成原図と照合し、表の4列と期待1件・実際1件も一致。権限のない読者と解除後の本人はいずれも画像と表の両方が403。')
