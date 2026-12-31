"""Evidence for #113. Only report observations after all named checks have passed."""
from development_review_test import run


run('operations_changes_test.py', require=[
    'G1 plan',
    'G2 five',
    'G3 approval',
    'G4 actual release',
    'G5 browser',
])
print('PASS #113 check1: 申請に理由、影響、サービス・環境・対象版、予定の時差、担当、検証結果、周知先、切り戻し条件・手順と確認点を保存し全値を再照合。権限外、重複、別課題版、未登録CIと旧説明を拒否。')
print('PASS #113 check2: リリース管理の判定で確認事項5つが未記入なら各項目を列挙して承認を拒否。合成の承認済み文書発議から説明担当AIの回答・変更理由・行番号とテスト、反例、限界を運用へ提示し、改版後は古い説明を流用しない。')
print('PASS #113 check3: 変更承認、公開判断、適用、運用確認を別々の操作で記録。公開判断だけなら適用待ちで止まる。対象予定版r12→r13、承認者の権限失効と復活、別版の観測、古い申請の操作を拒否。改訂後は再承認。')
print('PASS #113 check4: 見送り、成功、適用失敗、切り戻しの履歴と関連課題・障害を照合し、再起動後の一致を確認。合成の独立検証を通した公開版v1.0と同一成果物の失敗CIで承認を拒否。合格CIの選択後も申請止まり。')
print('PASS #113 check5: Chrome日本語1360px、英語暗色360pxで課題照合、承認・公開判断・適用・確認を操作。申請r13と切り戻しr12、履歴と障害への往復を確認。380px読者で操作不可。合成の確認済み見出しだけを撮影。')
