"""#205. Check feature grants using disposable projects, browser sessions and a GitHub stub."""
from development_review_test import run


if not __debug__:
    raise RuntimeError("Assertions required")

required = [
    'G1 authorized discovery and 1–16 explicit project selections',
    'G2 audit-only identity keeps its read-only scope. Admin cannot read audit exports',
    'G2 spelling, duplicate and legacy scope rejection; personal permission ceilings',
    'G3 independent issue and comment permissions, read inheritance, stale-revision conflict',
    'G4 mixed grants, project isolation, restart, revocations, emergency stop and audit',
    'G5 legacy single-project REST/MCP and multi-project MCP still work',
    'G5 audit only, reader preserved, no legacy form or automation actions',
]
for locale, width, role in [('ja', 1360, 'manager'), ('en', 360, 'developer'),
                            ('ja', 320, 'developer'), ('en', 1280, 'manager')]:
    required.append(f'G5 {locale} {width} {role} filters, keyboard, retry, issue, MCP and revoke')
run('mcp_permissions_test.py', '--ui', require=required)

run('mcp_permission_boundaries_test.py', require=[
    'G1 described 251 approved commands; key issuance and personal confirmation stay on the web',
    'G1 reject repeated targets, nested fields and oversized requests',
    'G2 nested secret references stay private and only replay operators freeze recipes',
    'G2 strict arguments, feature boundaries, revision checks, terminal decisions and no self-escalation',
    'G3 operational decisions, no human takeover, charter confirmation stays on the web',
    'G3 document decisions and publication grants independent; bound, single-use preview',
    'G4 excluded and internal sources, public writes, comments, consent and grant isolation',
    'G4 GitHub stub, no credentials, independent grants, explicit approval, one delivery',
    'G5 concurrent projects, role loss and global transfer stop',
])

# Minting both kinds of keys on the candidate would miss regressions in the upgrade path from v1.0.69.
legacy = 'sha256:4413d2528e30ca97f56e266323eb5703f1b3ef7d53a8edbdc0d965685705e38a'
run('client_lifetime_test.py', '--legacy-image', legacy, '--ui', require=[
    'G1 earlier release keys keep the same deadlines and access after upgrade',
    'G1 explicit opt-in, finite boundaries, single REST/MCP and multi-project MCP',
    'G2 no implicit extension, invalid durations, agent names and dedicated scopes rejected atomically',
    'G3 one membership caps its own single and grouped deadlines and scopes',
    'G3 actual expiration removes only the expired project from a shared key',
    'G4 restart, individual and group revocation and permission loss',
    'G4 stop/resume, restart, credential rotation and audit without bearer secrets',
    'G5 ja 1360 keyboard, finite defaults, agent restrictions, warnings and auditor view',
    'G5 en 320 keyboard, finite defaults, agent restrictions, warnings and auditor view',
])

print('PASS #205 check1: 本人用MCPキーは1件と16件で選択した案件だけを返し、0件・17件・重複・案件指定漏れを拒否。合成案件で251操作の必要権限と入力形式を照合し、本人確認とキー発行を除外。')
print('PASS #205 check2: Read・Write・Manageは機能内で継承。監査専任は監査のReadのみ。本人の許可を超えた発行、管理者による監査出力の参照、自己昇格を拒否。課題とコメントの権限を分離。')
print('PASS #205 check3: 課題編集と表示設定で旧版は409。開発文書の判断と公開を分け、別キーのプレビュー利用と再利用を拒否。終了判断に承認権限を要求し、人間のレビュー引受けを拒否。')
print('PASS #205 check4: 並行操作で別案件を分離。役割変更、個別・一括失効、緊急停止、送信禁止を適用。監査に案件と操作を記録。模擬GitHubへの投稿は許可・確認後の1回のみ。')
print('PASS #205 check5: 旧版の単一・複数案件キーは更新後も同じ権限と期限。従来のREST・MCPの閲覧に成功し、機能別キーのREST利用は401。日英のChromeで320〜1360pxの絞り込み、再取得、キーボード発行と失効を確認。')
