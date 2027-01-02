"""#203. Compare an actual pre-change Web with the bundled server and disposable keys."""
from development_review_test import run


if not __debug__:
    raise RuntimeError("Assertions required")

# Never substitute a freshly built server for the old one if the v1.0.67 image is absent.
legacy = "sha256:135deb29128f7f6410338e421481c9bdfac421ff1610621a03778b4d25a3fcd1"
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

print('PASS #203 check1: 旧Webで発行した単一・複数案件キーの期限と利用範囲は更新後も一致。本人用は初期60分で、明示選択した新規キーだけ無期限となり、発行後は期限付きに戻った。')
print('PASS #203 check2: 1分と1440分は発行、未指定・0分・1441分・無期限と分数の併記は400。AI担当名と専用10用途の無期限も拒否し、複数案件の一部だけの発行はなかった。期限付きのAI用は発行できた。')
print('PASS #203 check3: 所属期限のある案件だけ実効期限を制限し、閲覧のみの案件では再現実行を403で拒否。期限経過後は単一キーが401、共通キーではその案件だけ一覧から消えて指定も404、他案件は残った。')
print('PASS #203 check4: 単一キー・案件単位・一括の失効、権限縮小、緊急停止と再開、本人キー更新を検証。再起動しても失効済みキーは復活せず、監査に無期限の記録とキー本体の非混入を確認。')
print('PASS #203 check5: Chrome日本語1360px・英語320pxで期限、保管と失効の注意、所属期限、AI切替、キーボード操作、横幅と監査画面を確認。従来のREST・MCPで同じ課題一覧を取得し、複数案件キーのREST利用は401。')
