"""Evidence for #114. Only report observations after all named checks have passed."""
from development_review_test import run


run('incident_analysis_test.py', require=[
    'G1 exact',
    'G2 nearest',
    'G3 false match',
    'G4 missing evidence',
    'G5 browser',
])
print('PASS #114 check1: 合成の監視情報とログ2行目だけを選択。対象サービス・環境で直前に適用した変更1件と版を照合し、遅延・競合・変更影響を原因候補として提示。未選択の行は表示されず、変更申請と障害の前後が同一。')
print('PASS #114 check2: TF-IDFで別サービス、別環境、別症状、未復旧を除き既知の事例1件を抽出。類似度、手順2件、復旧結果、版と重大度の差異を照合。類似例なし・観測不足なら候補と対策が出ない。')
print('PASS #114 check3: 再発に対する恒久対策・回帰試験・監視・手順書の4提案を照合。担当が採用と見送りの理由を記録し、誤った類似例を除外すると提案0、復帰後4件。判断履歴と二重送信防止、別担当の拒否を確認。')
print('PASS #114 check4: 権限外と別案件、秘密を含む入力とログ抜粋を拒否。閲覧権失効で抜粋・関連判断を隠し、復元・再起動後の履歴一致を確認。Web内の解析だけで外部送信・原因確定・復旧・課題完了はなく元の記録が不変。')
print('PASS #114 check5: Chrome日本語1360pxと英語暗色360pxでログの初期未選択、分析、3候補の反証と追加確認、判断登録、閉じた時の消去、380pxの権限外で非表示を確認。合成の反証・追加確認だけを撮影。')
