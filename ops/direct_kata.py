"""Windows-only, disposable, role-by-role Kata acceptance. No production profiles."""
import argparse
import json
import os
from pathlib import Path
import re
import ssl
from uuid import uuid4

import win32crypt

import flow_test as f
from governed_flow import prepare, sha
from kata_cycle_test import SOURCES, SUITE, DEPENDENCIES, snapshot, verify_fixture

BASE = Path(os.environ['LOCALAPPDATA']) / 'Demiglace' / 'direct-tests'
ROLES = {'start':'builder', 'submit':'builder', 'plan':'supervisor', 'review':'supervisor',
         'lock':'judge', 'verify':'judge', 'audit':'audit', 'revoke':'admin', 'cleanup':'admin'}


def save(folder, role, record):
    encrypted = win32crypt.CryptProtectData(json.dumps(record).encode(), None, None, None, None, 1)
    with (folder / (role+'.dpapi')).open('xb') as stream:
        stream.write(encrypted)


def restore(folder, role):
    data = (folder / (role+'.dpapi')).read_bytes()
    return json.loads(win32crypt.CryptUnprotectData(data, None, None, None, 1)[1])


def teardown(folder):
    f.compose('down','-v','--rmi','local')
    for name in set(ROLES.values()):
        (folder / (name+'.dpapi')).unlink(missing_ok=True)
    (folder/'server.pem').unlink(missing_ok=True)
    folder.rmdir()


def setup(folder):
    folder.mkdir(parents=True)
    f.port = 0
    try:
        f.compose('up','--build','--wait','--wait-timeout','90')
        f.port = int(f.compose('port','silverhamu','8443').rsplit(':',1)[1])
        f.server = f'https://127.0.0.1:{f.port}'
        f.cert = folder/'server.pem'
        f.setup('Kata 読み取り専用の分担試験',desktop=False)
        people, clients, seats, _, bill, _, _, _, _ = prepare(
            f,'Kata 読み取り専用検査','固定した合成2版だけを検査する',
            '指摘1件から0件、原本不変、任意パス拒否、ローカル情報を出さない',
            models={'builder':'gpt-6.2-sol','judge':'gpt-6.2-sol','supervisor':'gpt-6.3-astra'})
        record = dict(port=f.port, root=f.root, issue=f.issue.split('/')[-1],
                      cert=sha(f.cert.read_bytes()), bill=bill, seats=seats,
                      manifest=snapshot(SOURCES + DEPENDENCIES + [SUITE]))
        for role,c in clients.items():
            save(folder,role,dict(record,token=c['token']))
        save(folder,'audit',dict(record,token=people['audit']))
        save(folder,'admin',dict(record,owners={r:people[r] for r in clients}))
        print('READY',folder.name,'issue',record['issue'],flush=True)
    except BaseException:
        teardown(folder)
        raise


def execute(folder, step):
    who = ROLES[step]
    record = restore(folder, who)
    if step == 'cleanup':
        f.port = record['port']
        return teardown(folder)
    cert = (folder/'server.pem').read_bytes()
    if sha(cert)!=record['cert']:
        raise ValueError('Unexpected TLS certificate')
    f.tls = ssl.create_default_context(cadata=cert.decode('ascii'))
    f.server = 'https://127.0.0.1:' + str(int(record['port']))
    root, issue = record['root'], record['issue']

    def send(route, action, status=200, **fields):
        return f.api('/'+route,dict(issue=issue,action=action,**fields),token=record['token'],
                     integration=True,status=status)

    def court(action, **fields):
        return send('judiciary',action,**fields)

    if step == 'start':
        result = send('governance','start',revision=2,reason='固定Kata検査')
        assert result['state']=='working' and result['revision']==3
        print('START',issue)
    elif step == 'lock':
        basis = court('basis')
        assert basis['plan'] is None and len(basis['requirements'])==1
        suite = sha(SUITE.read_bytes())
        assert suite == record['manifest'][SUITE.as_posix()]
        checks = [dict(category='system',required=True,procedure='独立検査 SHA256 '+suite,
                       expected='合成2版の内容照合・パス拒否・出力制限')]
        for cat in ['unit','integration','regression','ux','accessibility','performance','security','device']:
            checks.append(dict(category=cat,required=False,reason='固定CLIの入出力契約のみ'))
        locked = court('lock',basis=basis['basis'],checks=checks)
        print('LOCK',locked['id'],suite)
    elif step == 'plan':
        order = send('work','plan',revision=3,wbs='gov-acceptance',tasks=['Kata 検査'],
                     allowed=[p.as_posix() for p in SOURCES],denied=[],seconds=900,
                     maxAttempts=1,maxCalls=4,maxTokens=100,maxYen=10)
        print('PLAN',order['id'],order['state'])
    elif step == 'submit':
        order = send('work','status')
        assert order['state']=='waiting' and set(order['allowed'])=={p.as_posix() for p in SOURCES}
        assert snapshot(SOURCES)=={p.as_posix():record['manifest'][p.as_posix()] for p in SOURCES}
        files = [dict(path=p.as_posix(),content=p.read_bytes().decode('utf-8')) for p in SOURCES]
        compile(files[0]['content'],files[0]['path'],'exec')
        active = send('work','claim',order=order['id'],version=order['version'])
        sent = send('work','submit',order=active['id'],version=active['version'],files=files,
                    selfTest='構文と作業範囲・原本ハッシュを確認',tokens=0,yen=0,done=1)
        assert sent['state']=='submitted'
        court('basis',status=403)
        print('SUBMIT',sent['submission']['artifactDigest'])
    elif step == 'review':
        order = send('work','status')
        assert order['state']=='submitted'
        delivery = send('work','inspect',order=order['id'],version=order['version'])
        assert {x['Path']:sha(x['Content'].encode()) for x in delivery['files']}==snapshot(SOURCES)
        court('basis',status=403)
        result = send('governance','review',revision=3,reason='提出2ファイルと作業範囲を照合')
        assert result['state']=='review'
        print('REVIEW',order['submission']['artifactDigest'])
    else:
        finish(step,record,root,issue,court,folder)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser()
    parser.add_argument('step',choices=['setup',*ROLES])
    parser.add_argument('run',nargs='?')
    args = parser.parse_args()
    if args.step=='setup' and args.run is None:
        args.run = uuid4().hex
    elif args.step=='setup' or not re.fullmatch('[a-f0-9]{32}',args.run or ''):
        parser.error('Expected the 32-character run identifier from setup')
    folder = BASE / args.run
    f.project = 'dgdirect'+args.run
    if args.step=='setup':
        setup(folder)
    else:
        execute(folder,args.step)


def audit(record, root, issue):
    token = record['token']
    rows = f.api(root+'/journal/export',{},token=token)['rows']
    assert all(a['entry']['previous']==b['digest'] for a,b in zip(rows,rows[1:]))
    entries = [r['entry'] for r in reversed(rows)]
    expected = ['governance.start','court.lock','work.plan','work.claim','work.submit',
                'governance.review','court.inspect','court.record','court.decide']
    events = [e for e in entries if e['action'] in expected]
    assert [e['action'] for e in events]==expected, [e['action'] for e in events]
    roles = ['builder','judge','supervisor','builder','builder','supervisor','judge','judge','judge']
    actors = {}
    for role,e in zip(roles,events):
        assert e['name']=='fixture_'+role and actors.setdefault(role,e['actor'])==e['actor']
    assert len(set(actors.values()))==3
    for role,seat in record['seats'].items():
        calls = [e for e in entries if e['action'].startswith('rest.') and e['actor']==actors[role]
                 and seat in e['outcome']]
        assert any('HTTP 200' in e['outcome'] for e in calls)
        if role!='judge':
            assert any(e['action']=='rest.judiciary' and e['target']==seat and
                       'HTTP 403 basis '+issue in e['outcome'] for e in calls)
    assert not any(e['action']=='trace.release' for e in entries)
    decision, = f.api(root+'/issues/'+issue+'/findings',token=token)['items']
    assert decision['status']=='合格' and events[-1]['target']==decision['id']
    trial, = decision['trials']
    graph = f.api(root+'/trace/verdict/'+decision['id']+'?depth=4&direction=in',token=token)
    nodes = {(n['type'],n['id']) for n in graph['nodes']}
    assert {('order',events[2]['target']),('trial',trial),('submission',decision['artifact']),
            ('wbs','gov-acceptance'),('requirement_version',record['bill']+'.1')} <= nodes
    print('AUDIT',json.dumps(dict(issue=issue,decision=decision['id'],trial=trial,
          artifact=decision['artifact'],head=rows[0]['digest'],seats=record['seats'],
          actions=expected,manifest=record['manifest'])))


def finish(step, record, root, issue, court, folder):
    if step == 'verify':
        manifest = record['manifest']
        locked = court('basis')['plan']
        check, = [c for c in locked['checks'] if c['required']]
        assert check['category']=='system' and check['procedure']=='独立検査 SHA256 '+manifest[SUITE.as_posix()]
        plan = locked['id']
        delivery = court('inspect',plan=plan)
        assert {x['path']:sha(x['content'].encode()) for x in delivery['files']}==snapshot(SOURCES)
        assert snapshot(SOURCES + DEPENDENCIES + [SUITE]) == manifest
        decision, trial, receipt = verify_fixture(court,plan,delivery['artifact'],manifest)
        print('VERIFY',decision['status'],delivery['artifact'],decision['id'],trial,receipt['hash'])
    elif step == 'audit':
        audit(record,root,issue)
    elif step == 'revoke':
        for role,seat in record['seats'].items():
            f.api(root+'/clients/'+seat,method='DELETE',status=204,token=record['owners'][role])
            f.api('/work',dict(issue=issue,action='status'),token=restore(folder,role)['token'],
                  integration=True,status=401)
            print('REVOKED',role,seat,401)


if __name__=='__main__':
    main()
