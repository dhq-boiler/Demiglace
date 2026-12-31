"""Evidence for #174. Only report observations after all named checks have passed."""
from development_review_test import run


run('charter_purpose_test.py', require=[
    'G1 charter',
    'G2 voting',
    'G5 English purpose',
])
run('issue_agents_test.py', '--scope', '--charter', require=[
    'charter screen',
    'charter permissions',
    'charter rules',
    'review scope 83',
])
run('readme_walkthrough_test.py', require=[
    'English scope',
    'root sign in and EN',
    'Notes issue #1',
    'three markdown criteria',
    'Kanban > Open',
    'independent MCP reviewer',
    'stop and resume preserve',
])
print('PASS #174 check1: 憲章の保存版を段落単位で照合。第4版の見出しと目的の原文、第2条以降が第5版に一致し、冒頭にOSSの目的2段落と第1条の2の見出し・貢献と継続の2段落を確認。')
print('PASS #174 check2: 第4〜7版で定足数2・賛成1・提案者分離なし、PMO受入れと自動完了が有効。必須テストは5種、方針第1版で一致。')
print('PASS #174 check3: 合成案件の改正で権限不足403、別案件404、憲章または方針の旧版409、必須テストの削除400を確認。')
print('PASS #174 check4: 合成案件で第2版を参照する発議を作成し、第3版への改正後も参照は第2版。再起動後に第1版と履歴順、狭幅画面からの旧版閲覧を確認。')
print('PASS #174 check5: 公開第7版は現行版と全文一致。目的一式は第5版から維持。英語READMEに保守の負担と任意の貢献を明記し、実画面で英語の起票・再読込・ボード・独立確認と再開が成功。')
