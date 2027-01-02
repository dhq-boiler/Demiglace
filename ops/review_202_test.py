"""#202. Require both the disposable Web tests and the TLS gateway before reporting findings."""
import os
from development_review_test import run


if not __debug__ or os.environ.get("DG_MCP_WEB_IMAGE"):
    raise RuntimeError("Review requires assertions and the bundled Web source")

run('mcp_projects_test.py', '--ui', require=[
    'G1 explicit selection, same-name projects, pending member, atomic issuance and schema',
    'G2 project scopes, same-key replay ownership and idempotent evidence',
    'G3 omitted, malformed, mixed and parallel project arguments',
    'G4 project block, local and group revocation, membership, emergency stop, separate audit',
    'G4 per-member lifetime cap and personal key rotation',
    'G5 ja 1360 keyboard, per-project scopes, single and grouped key issuance and revocation',
    'G5 en 360 keyboard, per-project scopes, single and grouped key issuance and revocation',
    'G5 restart persistence, full project capacity rejects the whole group',
    'G5 maximum selection, REST and original single-project MCP regression',
])
run('mcp_gateway_test.py', require=[
    'G1 anonymous TLS transport, mandatory valid key, initialization and notification',
    'G2 legacy MCP, scoped project list, project requirement and per-project restrictions',
    'G3 only exact POST, no query, other methods, browser origin or ambient credentials',
    'G4 local revocation and emergency stop enforced at the public endpoint',
    'G5 public directory unchanged, member certificate gate, worker and REST isolation',
])

print('PASS #202 check1: 同名の許可済み2案件だけをlist_projectsでID別に取得し、招待未承諾と選択外の案件を除外。権限外の選択や発行上限超過では一部だけの発行もなかった。')
print('PASS #202 check2: 同じキーで両案件の課題を閲覧。実行と証跡登録を許可した案件では再現依頼・取消・証跡登録に成功し、重複を抑止。閲覧専用の案件では両操作を403で拒否。')
print('PASS #202 check3: 一覧以外の全8操作で案件指定を必須にし、省略や不正な指定を400、他案件の課題を404で拒否。4並列で2案件を交互に計16回読み、全件が指定先と一致。')
print('PASS #202 check4: 案件単位の失効では他案件を維持し、一括失効・緊急停止・所属変更・本人キー更新を反映。両案件の発行・閲覧・失効、実行先だけの証跡登録を監査で照合し、キーと証跡本文の混入も検査。')
print('PASS #202 check5: Chromeの日1360px・英360pxでキーボード選択・発行・失効と横幅を確認。再起動後も16案件を保持。従来のRESTと単一案件MCPに成功。証明書なしのMCPは正規POSTと有効なキーを要し、会員・実行APIは遮断。')
