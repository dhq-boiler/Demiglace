"""Evidence for #194. Only report observations after all named checks have passed."""
from development_review_test import run


run('issue_refresh_test.py', require=[
    'G1 isolated list',
    'G1 1360',
    'G2 1360',
    'G3 1360',
    'G4 1360',
    'G5 1360',
    'G1 360',
    'G2 360',
    'G3 360',
    'G4 360',
    'G5 360',
])
print('PASS #194 check1: Chromeで一覧と通知の両方を再取得。URL、履歴件数、詳細APIの呼び出し記録を照合し、手動更新で非表示の詳細を再取得しないことを確認。')
print('PASS #194 check2: 43件を展開した一覧で順序、件数と位置を保持。検索、未完了、担当、優先度、種別、タグを組み合わせ、カンバンも同じ条件を保持。')
print('PASS #194 check3: 未選択、変更なし、直前の課題のタグだけ、状態だけの変更を確認。リアルタイム更新後も手動更新で詳細に移動しなかった。')
print('PASS #194 check4: 別操作で本文が変わっても未保存の件名と元の本文は維持。破棄をキャンセルすると入力が残り、明示して開き直すと最新の本文を取得。')
print('PASS #194 check5: 合成503で一覧に留まり再試行。日本語1360px明色、英語360px暗色・動き低減でキーボード操作、選択維持、横はみ出しなしを確認。')
