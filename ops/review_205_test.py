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

# A missing operation in discovery does not prove that invoking it or calling the Web API was denied.
run('mcp_web_boundary_test.py', require=[
    'G1 MCP full grants: 251 operations, descriptions 5 x 404, read/write/manage 15 x 404 with no issued keys or confirmation',
    'G2 MCP token rejected from Web project API: 3 issuance routes, identity confirmation and session creation 401; integration REST 401',
    'G3 confirmation with only account bearer 403; session without cookie 401; both projects and decision unchanged',
    'G4 local TLS gateway: MCP 15 x 404, 8 member requests without certificate 400, 4 with certificate and MCP key 401, confirmation with account alone 403; unchanged',
    'G2 three valid key types: direct MCP calls 10 x 404 and 5 x 403, integration REST 12 x 404, project API 12 x 401, unchanged',
    'G3 Web session positive controls: 3 issuance routes 200, decision confirmation 204 and persisted',
    'G5 member certificate with personal account credential: 3 Web API issuance routes 200',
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

print('PASS #205 check1: 本人用MCPキーは選んだ1〜16案件のみ。0・17件、重複、指定漏れを拒否。251操作の権限と入力を照合。最大権限でもキー発行に相当する4つの操作名と意思決定の本人確認の操作名を直接指定し、Read・Write・Manageの15件全てMCPエラー404。定義照会5件も404。')
print('PASS #205 check2: Read・Write・Manageは本人権限と機能ごとに制限。監査専任と管理者、課題とコメントを分離し自己昇格を拒否。有効な単一・複数・機能別の連携キーで発行3種と本人確認をWeb APIに要求し12件全て401、連携RESTは12件404。MCPツール名の直接呼出し15件は404が10件、403が5件。')
print('PASS #205 check3: 本人用Web APIは維持。本人証明書と本人用認証情報でキー発行3種は200、意思決定の本人確認は403。本人のWebセッションで同じ発行は200、本人確認は204で保存。課題・設定の旧版は409。承認と公開を分離し、別キーのプレビュー利用・再利用、人間レビューの代行を拒否。')
print('PASS #205 check4: 模擬ゲートウェイ経由でもMCPからの発行・本人確認15件が404。拒否前後で2案件のキー一覧は同一、判断者の記録は未確認のまま。並行操作、役割変更、個別・一括失効、緊急停止と送信禁止を検証。監査に案件と操作を記録。模擬GitHubに許可・確認後1回だけ投稿。')
print('PASS #205 check5: 旧版の単一・複数案件キーは更新後も同じ権限と期限。従来のREST・MCPの閲覧に成功し、機能別キーのREST利用は401。日英のChromeで320〜1360pxの絞り込み、再取得、キーボード発行と失効を確認。')
