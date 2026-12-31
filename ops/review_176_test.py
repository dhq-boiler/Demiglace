"""Evidence for #176. Only report observations after all named checks have passed."""
from development_review_test import run


run('handoffs_test.py', require=[
    'G1 saved progress',
    'G2 exact source',
    'G3 branch',
    'G4 shared',
    'G5 Japanese',
    'G5 English',
    'G5 actor-only',
])
print('PASS #176 check1: 合成課題に達成した内容、成果物と版、試験判定と結果、未解決事項、次の一手を保存。再取得と必須項目不足の拒否を確認。')
print('PASS #176 check2: 同名の見出しを文書版と章・行で識別し、コード内の見出しを除外。人の判断待ちを分けて本人未確認、訂正済みを表示し、他課題の判断と存在しない版を拒否。')
print('PASS #176 check3: 連携済みの3スレッドで1件目から2つに分岐し、後続から前の記録を再表示。元と先の不一致、解除後の新規参照を拒否し、過去の出典は保持。')
print('PASS #176 check4: 2課題に同じスレッドを関連付けても他課題の記録を返さず、対話欄の追加、別案件と読取専用者の投稿を拒否。同じ要求を同時送信しても1件、内容違いの再送は拒否。')
print('PASS #176 check5: 下書きを本人に限定して再起動と再読込後に復元。日本語PCと英語360pxのChromeで前の記録・タイムラインからの移動、読取専用表示を確認。課題、担当、コメント、審査依頼の内容と件数が不変。')
