"""Evidence for #193. Only report observations after all named checks have passed."""
from development_review_test import run


run('ai_transfer_test.py', '--ui', require=[
    'G1 legacy',
    'G2 PO authority',
    'G3 REST',
    'G4 explicit',
    '1360 ja settings',
    '360 en settings',
    'external posting',
    'PO-only review shortcut',
    'G5 Private',
])
print('PASS #193 check1: 合成案件で設定前の許可状態を照合し、公開と内部の課題、独立した別プロジェクト、未ログインの読み取り範囲を確認。')
print('PASS #193 check2: POの権限と変更確認を検査し、古い版や並行した変更を拒否。変更の監査記録と再起動後の設定保持を確認。')
print('PASS #193 check3: 公開範囲と送信可否を別々に検証。公開課題でも安全検査により制限し、個別拒否が個別許可より優先。編集時の失効とREST経路も照合。')
print('PASS #193 check4: 分類・翻訳・連携キー・審査の受付と取得に対し個別拒否と全停止が有効。再開時に停止済みの依頼を再実行せず、非公開化した案件を再公開しても一括許可は復活せず。')
print('PASS #193 check5: 審査からPO設定への移動、競合409からの回復、明示確認、案件切替を検証。日本語1360px・英語360pxで検索、キーボード操作と動きの低減を確認。')
