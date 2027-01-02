"""#204. Verify single-project actions and compatibility using only disposable credentials."""
from development_review_test import run


if not __debug__:
    raise RuntimeError("Assertions required")

required = [
    'G1 four single-project scope sets persist and expose only their MCP tools',
    'G2 human and AI ceilings, invalid requests, and unchanged key lists after rejection',
    'G4 REST and MCP authorization, replay cancellation, confidential evidence and revocation',
]
for language, width in [('ja', 1360), ('en', 320), ('ja', 320), ('en', 1024)]:
    required.extend([
        f'G1 {language} {width} four choices, granted scopes, 60 minutes and reset',
        f'G2 {language} {width} role and AI limits with reasons',
        f'G3 {language} {width} purpose and user switches, stale disabled choice omitted',
        f'G5 {language} {width} keyboard, layout, appearance, motion and revocation',
    ])
run('client_scopes_test.py', '--ui', require=required)

# Keys minted by the candidate cannot establish compatibility with the prior Web v1.0.68.
legacy = 'sha256:006104296bedbfe0c4956b2b3caf83b85b80c3f801a96fee596f1a1701327b76'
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
run('mcp_projects_test.py', '--ui', require=[
    'G1 explicit selection, same-name projects, pending member, atomic issuance and schema',
    'G2 project scopes, same-key replay ownership and idempotent evidence',
    'G3 omitted, malformed, mixed and parallel project arguments',
    'G4 project block, local and group revocation, membership, emergency stop, separate audit',
    'G4 per-member lifetime cap and personal key rotation',
    'G5 ja 1360 keyboard, per-project scopes, single and grouped key issuance and revocation',
    'G5 en 360 keyboard, per-project scopes, single and grouped key issuance and revocation',
    'G5 restart persistence, full project capacity rejects the whole group',
    'REST and MCP scopes, replay, idempotent evidence, observation isolation, audit and revocation',
    'G5 maximum selection, REST and original single-project MCP regression',
])

print('PASS #204 check1: 閲覧のみが初期値で解除不可。再現実行と証跡登録の有無4通りで、発行要求・発行直後の表示・有効キー一覧・MCPツールが許可範囲と一致。')
print('PASS #204 check2: 閲覧だけの本人と再現実行までのAIで、追加できない理由を表示。権限超過は403、閲覧欠落・重複・未知の操作は400。拒否後のキー一覧は変化なし。')
print('PASS #204 check3: 調査用に切替後、通常連携に戻すと閲覧のみ。本人とAIを切り替えた際も両選択を解除し、無効な証跡登録欄に残した選択を送信しなかった。')
print('PASS #204 check4: RESTとMCPで全4通りの課題閲覧を確認。再現予約と自分の予約の取消、機密ログ登録は選択に応じて成功または403。別キーの予約の取消を拒否し、失効後は401。')
print('PASS #204 check5: Chromeの日英320pxと日1360px・英1024pxで横幅、キーボード、明暗と動きの低減を確認。旧版の単一・複数案件キーの期限と権限、無期限の明示選択、調査用の分離も確認。')
