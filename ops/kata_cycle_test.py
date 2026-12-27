"""Exercise a reviewed local Demiglace change using isolated synthetic accounts."""
import base64
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from governed_flow import prepare, sha

SUITE = Path('ops/kata_readonly_acceptance.py')
SOURCES = [Path('ops/kata_readonly.py'), Path('ops/KataReadOnly.cs')]
DEPENDENCIES = [Path('ops/kata_test.py'), Path('ops/KataInspect.cs'), Path('ops/kata-expected.diff')]


def snapshot(paths):
    return {p.as_posix(): sha(p.read_bytes()) for p in paths}


def exercise(f):
    api, root, path = f.api, f.root, f.issue
    people, _, _, _, bill, _, agent, court, change = prepare(
        f, 'Kata 読み取り専用検査', '固定した合成2版だけを検査する',
        '長い引数リストを1件と0件検出。原本不変、パス引数拒否、機密情報の出力なし')
    change('builder', 'start')
    suite_hash = sha(SUITE.read_bytes())
    checks = [dict(category='system', required=True,
                   procedure=f'独立試験 {SUITE.name} SHA256 {suite_hash}',
                   expected='合成2版の要約が一致し任意パスを拒否する')]
    for name in ['unit','integration','regression','ux','accessibility','performance','security','device']:
        checks.append(dict(category=name, required=False, reason='今回の対象は固定 CLI の入出力契約のみ'))
    plan = court('lock', basis=court('basis')['basis'], checks=checks)['id']
    order = agent('supervisor','work','plan',revision=api(path)['item']['revision'],
                  wbs='gov-acceptance',tasks=['Kata 読み取り専用コマンド'],
                  allowed=[s.as_posix() for s in SOURCES],denied=[],seconds=900,
                  maxAttempts=1,maxCalls=4,maxTokens=100,maxYen=10)
    active = agent('builder','work','claim',order=order['id'],version=order['version'])
    files = [dict(path=p.as_posix(), content=p.read_bytes().decode('utf-8')) for p in SOURCES]
    manifest = snapshot(SOURCES + DEPENDENCIES + [SUITE])
    assert manifest[SUITE.as_posix()] == suite_hash
    for file in files:
        if file['path'].endswith('.py'):
            compile(file['content'],file['path'],'exec')
    submit = agent('builder','work','submit',order=active['id'], version=active['version'],
                   files=files, selfTest='Python 構文確認・対象ファイルのハッシュ記録',tokens=0,yen=0,done=1)
    change('supervisor','review')
    for role in ('builder','supervisor'):
        agent(role,'judiciary','decide',403,plan=plan)
    inspected = court('inspect',plan=plan)
    artifact = inspected['artifact']
    assert artifact == submit['submission']['artifactDigest']
    # Never run code fetched from the service. Only execute the matching local fixture.
    assert {x['path']:sha(x['content'].encode()) for x in inspected['files']} == snapshot(SOURCES)
    assert snapshot(SOURCES + DEPENDENCIES + [SUITE]) == manifest
    assert court('decide',plan=plan)['status']=='判定不能'
    print('PASS test plan pinned, submitted sources matched, self-approval denied, no evidence inconclusive',flush=True)

    decision, trial, receipt = verify_fixture(court,plan,artifact,manifest)
    pending, = api(path+'/improvements')['items']
    assert pending['kind']=='supplement'
    api(path+'/improvements/'+pending['id']+'/resolve',dict(finding=decision['id'],reason='照合済みの試験証拠を登録'))
    assert api(root+'/dashboard')['percent']==100
    assert api(path)['item']['state']=='review'
    records = api(root+'/journal/export',{},token=people['audit'])['rows']
    entries = [r['entry'] for r in reversed(records)]
    assert all(a['entry']['previous']==b['digest'] for a,b in zip(records,records[1:]))
    expected = ['court.lock','work.plan','work.submit','court.inspect','court.decide','court.record','court.decide']
    assert [e['action'] for e in entries if e['action'] in expected] == expected
    assert len({e['actor'] for e in entries if e['action'] in {'work.plan','work.submit','court.record'}})==3
    assert not any(e['action']=='trace.release' for e in entries)
    graph = api(root+'/trace/verdict/'+decision['id']+'?depth=4&direction=in')
    nodes = {(n['type'],n['id']) for n in graph['nodes']}
    assert {('order',order['id']),('trial',trial),('submission',artifact),('wbs','gov-acceptance'),
            ('requirement_version',bill+'.1')} <= nodes
    print('PASS Kata CLI independent acceptance, evidence, WBS reverse trace, audit and no release')
    print('RECEIPT',json.dumps(dict(artifact=artifact, suite=suite_hash, evidence=receipt['hash'],
                                    decision=decision['id'],trial=trial,manifest=manifest)))



def verify_fixture(court, plan, artifact, manifest):
    proc = subprocess.run([sys.executable,'-X','utf8',str(SUITE),'-v'],capture_output=True,timeout=960)
    unchanged = snapshot(SOURCES + DEPENDENCIES + [SUITE]) == manifest
    required_tests = (b'test_rejects_path_arguments', b'test_without_arguments_reports_only_the_expected_summary')
    success = (proc.returncode == 0 and unchanged and proc.stderr.rstrip().endswith(b'OK')
               and all(any(line.startswith(name + b' ') and line.endswith(b' ... ok')
                           for line in proc.stderr.splitlines()) for name in required_tests))
    payload = json.dumps(dict(manifest=manifest, artifact=artifact, exitCode=proc.returncode,
                              testLogHash=sha(proc.stderr), unchanged=unchanged,
                              result='pass' if success else 'fail'),sort_keys=True).encode()
    trial = str(uuid4())
    receipt = court('record',plan=plan,artifact=artifact,category='system',trial=trial,
                    environment='Windows / .NET 10 / Kata A04',observation='成功' if success else '未達',
                    counterexample='相対パスと絶対パスを拒否すること',
                    outcome='pass' if success else 'fail',evidence=base64.b64encode(payload).decode(),
                    digest=sha(payload))
    decision = court('decide',plan=plan)
    assert decision['trials']==[trial] and decision['artifact']==artifact
    assert decision['status']==('合格' if success else '不合格')
    if not success:
        raise AssertionError('Kata acceptance failed. Run the independent suite locally for details.')
    return decision, trial, receipt
