"""Isolated HTTPS review lifecycle. --codex uses a real model on synthetic DG-001 test outcomes."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess as sp
import sys
import tempfile
import uuid
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from justice_runner import ReviewCancelled,once,fingerprint

name='dgtest'+uuid.UUID(os.environ['DG_TEST_UUID']).hex if '--scope' in sys.argv else 'dgjudge'+uuid.uuid4().hex
env=dict(os.environ,DEMIGLACE_PORT='0')
root=Path(__file__).resolve().parents[1]
override=None

def compose(*args):
    files=['-f','compose.yaml']
    if override: files+=['-f',str(override)]
    return sp.check_output(['docker','compose','-p',name,*files,*args],env=env,text=True,cwd=root).strip()


def call(key,path,body=None,status=200,method=None):
    req=Request(url+path, json.dumps(body).encode() if body is not None else None,
                {'Authorization':'Bearer '+key,'Content-Type':'application/json'},method=method)
    try:
        res=urlopen(req,context=tls,timeout=15)
    except HTTPError as e:
        res=e
    with res:
        if status==200 and res.status==409 and path.endswith('/review-runner'):
            raise ReviewCancelled()
        assert res.status==status,(path,res.status,status)
        return json.load(res) if status==200 else None


def cancel_pull_review(installed,config,post,update):
    from unittest.mock import patch
    import justice_ai

    active_run={}
    run=justice_ai.run
    def observe(args,cwd,seconds,env,**kwargs):
        active_run.update(folder=Path(env['DG_PULL_FIXTURE']),project='dgtest'+env['DG_TEST_UUID'])
        return run(args,cwd,seconds,env,**kwargs)

    def resources(*args):
        return sp.check_output(['docker','--context','desktop-linux',*args,'-q','--filter',
                                'label=com.docker.compose.project='+active_run['project']],timeout=10)

    actions=[]
    def dispatch(msg):
        actions.append(msg['action'])
        if msg['action']=='check' and active_run and not active_run.get('cancelled'):
            services=sp.check_output(['docker','--context','desktop-linux','ps','--filter',
                'label=com.docker.compose.project='+active_run['project'],'--format',
                '{{.Label "com.docker.compose.service"}}'],timeout=10,text=True)
            if 'stub' in services.splitlines():
                assert (active_run['folder']/'mock.yaml').is_file()
                assert update('cancel',2)['state']=='cancelled'
                active_run['cancelled']=True
        return post(msg)

    update('request',1)
    with patch.object(justice_ai,'run',observe), patch.object(justice_ai,'codex') as model:
        assert once(dispatch,installed/'suite',config)=='cancelled'
        model.assert_not_called()
    assert active_run['cancelled'] and 'answer' not in actions
    assert not (installed/'evidence/pending.json').exists()
    assert not active_run['folder'].exists()
    assert not resources('ps','-a') and not resources('volume','ls') and not resources('network','ls')
    print('PASS #88 cancelled live stub, no model or answer, removed Git/TLS fixtures and Compose resources')


def exercise_staged_reviews(folder,create,transition,review,post,targets):
    from unittest.mock import patch
    from justice_ai import SUITES
    from justice_stage import stage
    installed=folder/'staged'
    config=dict(versions={},sha256=stage(installed))
    for number in range(4,max(targets)+1):
        ticket=create(number)
        assert ticket['number']==number
        if number not in targets:
            continue
        ident=ticket['id']
        for revision,action in enumerate(['start','review'],1):
            transition(ident,action,revision)
        plan=review(ident,'request')['request']['criteria']
        markers=SUITES[number][1]
        assert [c['key'] for c in plan]==markers+['assessment']
        assert len({c['label'] for c in plan})==len(plan)
        config['versions'][ident]=[number,3]
        with patch('justice_ai.codex',return_value=dict(outcome='pass',summary='合成評価')) as model:
            outcome=once(post,installed/'suite',config)
        receipt=review(ident,'history')
        result=receipt['request']['response']
        if outcome!='pass':
            proof=result['report'].split()[-1]
            if len(proof)==64:
                print((installed/'evidence'/(proof+'.log')).read_text(encoding='utf8',errors='replace')[-1500:])
        assert outcome==result['outcome']=='pass',result['report']
        model.assert_called_once()
        lines=model.call_args.args[1].splitlines()[1:]
        assert len(lines)==len(markers)+1 and lines[-1]==f'PASS review scope {number}'
        assert [r['key'] for r in result['findings']]==markers+['assessment']
        assert all(r['status']=='pass' for r in result['findings'])
        assert sorted(lines[:-1])==sorted(row['evidence'] for row in result['findings'][:-1])
        assert receipt['state']=='answered' and review(ident,'item')['item']['state']=='review'
        assert result['artifact']==config['sha256']==fingerprint(installed/'suite')
        proof=result['report'].split()[-1]
        assert hashlib.sha256((installed/'evidence'/(proof+'.log')).read_bytes()).hexdigest()==proof
        print('PASS staged security review' if number<100 else 'PASS staged project review',number,len(markers),'checks, stored receipt, no closure',proof,flush=True)


def stop_local_tree(folder,issue,post,stop):
    import _winapi as win
    import time
    from concurrent.futures import ThreadPoolExecutor
    from unittest.mock import patch

    root=folder/'local-suite'
    suite=root/'experiments/governance'
    suite.mkdir(parents=True)
    marker=folder/'test-processes'
    (suite/'test_wait.py').write_text("""
import os,subprocess,sys,unittest
from pathlib import Path
class Waiting(unittest.TestCase):
    def test_wait(self):
        child=subprocess.Popen([sys.executable,'-I','-c','import time; time.sleep(45)'])
        signal=Path.cwd().parent/'test-processes'
        tmp=signal.with_suffix('.tmp')
        tmp.write_text(f'{os.getpid()} {child.pid}')
        tmp.replace(signal)
        child.wait()
""",encoding='utf8')
    config=dict(versions={issue:[3,3]},sha256=fingerprint(root))
    handles=[]
    actions=[]
    def dispatch(msg):
        actions.append(msg['action'])
        return post(msg)
    with patch('justice_ai.codex',side_effect=AssertionError('unexpected model call')) as model, ThreadPoolExecutor(1) as pool:
        future=pool.submit(once,dispatch,root,config)
        until=time.monotonic()+20
        while not marker.exists():
            if future.done():
                raise AssertionError(f'Worker returned early: {future.result()}')
            assert time.monotonic()<until,'test did not start'
            time.sleep(.1)
        try:
            for pid in marker.read_text().split():
                handles.append(win.OpenProcess(win.SYNCHRONIZE,False,int(pid)))
            assert len(handles)==2 and all(win.WaitForSingleObject(h,0)==win.WAIT_TIMEOUT for h in handles)
            started=time.monotonic()
            stop()
            assert future.result(timeout=25)=='cancelled'
            assert all(win.WaitForSingleObject(h,2000)==win.WAIT_OBJECT_0 for h in handles)
            assert 'answer' not in actions and not (folder/'evidence/pending.json').exists()
            model.assert_not_called()
            print('PASS local review and child exited after server stop, no answer or model call',
                  round(time.monotonic()-started,2),'seconds')
        finally:
            for handle in handles:
                win.CloseHandle(handle)


try:
    compose('up','--build','--wait','web')
    port=compose('port','silverhamu','8443').rsplit(':',1)[1]
    url='https://127.0.0.1:'+port+'/api/projects'
    tls=ssl.create_default_context(cadata=compose('exec','-T','web','cat','/vault/server.pem'))
    owner=compose('exec','-T','web','dotnet','Demiglace.dll','user','create-admin','owner')
    project=call(owner,'',{'name':'Synthetic'})['id']
    base='/'+project
    path=base+'/review-runner'
    token='dj1.'+secrets.token_hex(32)
    with tempfile.TemporaryDirectory() as tmp:
        override=Path(tmp)/'runner.json'
        bindings=dict(DG_JUDGE_PROJECT=project,DG_JUDGE_DIGEST=hashlib.sha256(token.encode()).hexdigest(),
                      DG_JUDGE_ACTOR=str(uuid.uuid4()))
        if '--projects' in sys.argv:
            product=call(owner,'',{'name':'Product'})['id']
            key='dj1.'+secrets.token_hex(32)
            binding=dict(project=product,actor=str(uuid.uuid4()),digest=hashlib.sha256(key.encode()).hexdigest())
            bindings['DG_JUDGE_PROJECTS']=json.dumps([binding])
        override.write_text(json.dumps({'services':{'web':{'environment':bindings}}}))
        compose('up','-d','--no-deps','--no-build','--wait','web')
        def post(body):return call(token,path,body)
        claim=dict(action='claim')
        call(owner,path,claim,401)
        call(token,base+'/issues',None,401)
        call(token,'/'+str(uuid.uuid4())+'/review-runner',claim,401)
        assert not post(claim)['available']
        for number in [1,2]:
            issue=call(owner,base+'/issues',dict(fields=dict(title='synthetic')))['id']
            if number==1:first_issue=issue
        item=base+'/issues/'+issue
        for i,a in enumerate(['start','review'],1):call(owner,item+'/transition',dict(action=a,revision=i))
        reviews=item+'/rechecks'
        def update(action,n):return call(owner,reviews,dict(action=action,sequence=n,entries=0,revision=3))
        first=update('request',0)
        assert first['online'] and first['automatic']
        job=post(claim)
        assert job['available'] and not post(claim)['available']
        assert call(owner,reviews)['state']=='running'
        update('cancel',1)
        call(token,path,dict(action='answer',issue=issue,requestId=job['requestId']),409)
        ui=None
        if '--ui' in sys.argv:
            ui=sp.Popen(['node','ops/justice_ux.cjs'],stdin=sp.PIPE,stdout=sp.PIPE,
                        env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')))
            ui.stdin.write(json.dumps(dict(port=port,key=owner,issue=issue)).encode())
            ui.stdin.close()
            assert ui.stdout.readline().strip()==b'ready'
        else:
            second=update('request',1)
            assert second['state']=='pending'
        if '--codex' in sys.argv:
            work=Path(tmp)/'suite'
            import shutil
            shutil.copytree(root/'experiments/governance',work/'experiments/governance',ignore=shutil.ignore_patterns('__pycache__'))
            verdict=once(post,work,dict(versions={issue:[2,3]},sha256=fingerprint(work)))
            report=call(owner,reviews)['request']['response']['report']
            print(verdict,report[:390],flush=True)
            assert 'Codexの評価を取得できません' not in report and '26件成功' in report
        else:
            job=post(claim)
            if ui:assert ui.stdout.readline().strip()==b'running'
            rows=[dict(key=c['key'],status='pass',evidence='検証済み <b>sample</b>') for c in job['criteria']]
            assert len(rows)==2
            answer=dict(action='answer',issue=issue,requestId=job['requestId'],artifact='a'*64,outcome='pass',report='ok')
            call(token,path,answer,400)
            for wrong in [[],rows[:1],rows[::-1],[rows[0]]*2,[None,rows[1]],
                          *[[dict(rows[0],**patch),rows[1]] for patch in
                            [dict(status='inconclusive'),dict(status='fail'),dict(evidence=' '),dict(key='fake')]]]:
                call(token,path,dict(answer,findings=wrong),400)
            post(dict(answer,findings=rows))
            assert call(owner,reviews)['request']['response']['findings']==rows
            print('PASS missing, duplicate, swapped, unknown and unsupported checks rejected')
            if ui:
                assert ui.wait(timeout=30)==0 and b'PASS automatic review UI and timeline history' in ui.stdout.read()
                print('PASS timeline review chronology, cancellation, outcome and report link')
                print('PASS automatic review UI')
        assert not post(claim)['available']
        assert call(owner,reviews)['state']=='answered' and call(owner,item)['item']['state']=='review'
        preview=call(owner,base+'/pmo/completions')
        reference=next(x for x in preview['items'] if x['issue']==issue)
        assert reference['reference']=='answered' and not reference['candidate']
        assert reference['reason']=='formal_review_required'
        print('PASS PMO excludes answered retrospective checks from formal completion')
        assert call(owner,reviews)['request']['response']['account']=='demiglace-justice'
        print('PASS scoped authentication, cancellation, exclusive claim, automatic answer and no completion')
        if '--codex' not in sys.argv:
            for n,status in enumerate(['fail','inconclusive'],2):
                update('request',n)
                job=post(claim)
                mixed=[rows[0],dict(rows[1],status=status,evidence='insufficient or negative evidence')]
                post(dict(answer,requestId=job['requestId'],outcome=status,findings=mixed))
                assert call(owner,reviews)['request']['response']['outcome']==status
            assert call(owner,reviews+'?sequence=2')['request']['response']['findings']==rows
            extra=call(owner,base+'/issues',dict(fields=dict(title='extra',body='- [x] 手動記入の要件')))['id']
            item=base+'/issues/'+extra
            for i,a in enumerate(['start','review'],1):call(owner,item+'/transition',dict(action=a,revision=i))
            reviews=item+'/rechecks'
            plan=update('request',0)['request']['criteria']
            assert plan[1]==dict(key='unmapped-1',label='手動記入の要件')
            job=post(claim)
            forged=[dict(key=c['key'],status='pass',evidence='ok') for c in plan]
            call(token,path,dict(answer,issue=extra,requestId=job['requestId'],findings=forged),400)
            update('cancel',1)
            print('PASS partial checklist, failed and inconclusive, previous results preserved')
            if '--projects' in sys.argv:
                from project_justice_test import exercise_projects
                exercise_projects(call,owner,base,token,product,key,Path(tmp),compose,binding,
                                  queue_only='--queue-only' in sys.argv)
            if '--acceptance' in sys.argv:
                from pmo_acceptance_test import exercise_acceptance
                exercise_acceptance(call,base,compose,post,owner,issue,extra,port,Path(tmp),first_issue)
            if '--stop' in sys.argv:
                update('request',1)
                live=post(claim)
                check=dict(issue=extra,requestId=live['requestId'],action='check')
                assert post(check)['active']
                queued=base+'/issues/'+issue+'/rechecks'
                pending=call(owner,queued,dict(action='request',sequence=call(owner,queued)['total'],entries=0,revision=3))
                assert pending['state']=='pending'
                control=base+'/automation'
                assert call(owner,control,dict(action='stop',revision=0))['stopped']
                assert call(owner,queued)['state']=='cancelled'
                assert not post(claim)['available']
                call(token,path,check,409)
                call(token,path,dict(check,action='answer'),409)
                cancelled=call(owner,reviews)
                assert cancelled['state']=='cancelled' and cancelled['stopped'] and not cancelled['canRequest']
                timeline=call(owner,item+'/timeline')
                assert timeline['stopped'] and not timeline['canRequest'] and not timeline['pending']
                call(owner,reviews,dict(action='request',sequence=2,entries=0,revision=3),409)
                assert not call(owner,control,dict(action='resume',revision=1))['stopped']
                assert not post(claim)['available']
                prior=call(owner,queued)
                assert prior['request']['id']==pending['request']['id'] and prior['state']=='cancelled'
                assert prior['canRequest'] and not prior['request'].get('response')
                print('PASS queued review stays cancelled after resume, no answer and no automatic requeue')
                call(token,path,check,409)
                assert call(owner,item+'/timeline')['canRequest']
                update('request',2)
                if '--local-stop' in sys.argv:
                    assert '--pmo' not in sys.argv
                    stop_local_tree(Path(tmp),extra,post,lambda:call(owner,control,dict(action='stop',revision=2)))
                    assert call(owner,reviews)['state']=='cancelled'
                    call(owner,control,dict(action='resume',revision=3))
                    assert not post(claim)['available']
                    update('request',3)
                assert post(claim)['requestId']!=live['requestId']
                print('PASS emergency stop invalidates the lease, rejects late results and permits fresh requests')
            if {'--security-review','--project-review','--document-review'}.intersection(sys.argv):
                def ticket_path(ident):
                    return base+'/issues/'+ident
                def read_review(ident,action):
                    route=ticket_path(ident)
                    if action=='item':return call(owner,route)
                    return call(owner,route+'/rechecks',None if action=='history' else
                                dict(action=action,sequence=0,entries=0,revision=3))
                exercise_staged_reviews(Path(tmp),
                    lambda n:call(owner,base+'/issues',dict(fields=dict(title=f'Synthetic {n}'))),
                    lambda ident,a,v:call(owner,ticket_path(ident)+'/transition',dict(action=a,revision=v)),
                    read_review,post,range(95,99) if '--security-review' in sys.argv else
                    (102,103,104) if '--document-review' in sys.argv else (100,101))
            if {'--pmo','--pull-review','--acceptance-review'}.intersection(sys.argv):
                target=99 if '--acceptance-review' in sys.argv else 88 if '--pull-review' in sys.argv else 94
                from unittest.mock import patch
                from justice_stage import stage
                from justice_ai import SUITES
                if target==99:
                    agent=call(owner,base+'/issue-agents')['owners'][0]['id']
                    call(owner,base+'/issue-agents',dict(revision=0,owner=agent,name='demiglace-pmo',permissions=[]),method='PUT')
                for number in range(4,target+1):
                    fields=dict(title=f'Synthetic {number}')
                    if number==99:
                        fields.update(assignee=agent,agentName='demiglace-pmo')
                    ticket=call(owner,base+'/issues',dict(fields=fields))
                    if target==99 and number==93:
                        terminology=ticket['id']
                assert ticket['number']==target
                item=base+'/issues/'+ticket['id']
                for i,action in enumerate(['start','review'],1):
                    call(owner,item+'/transition',dict(action=action,revision=i))
                reviews=item+'/rechecks'
                criteria=update('request',0)['request']['criteria']
                assert [c['key'] for c in criteria]==SUITES[target][1]+['assessment']
                installed=Path(tmp)/'installed'
                config=dict(versions={ticket['id']:[target,3]},sha256=stage(installed))
                with patch('justice_ai.codex',return_value=dict(outcome='pass',summary='合成評価')) as model:
                    outcome=once(post,installed/'suite',config)
                result=call(owner,reviews)['request']['response']
                if outcome!='pass':
                    for log in (installed/'evidence').glob('*.log'):
                        print(log.read_text(encoding='utf-8',errors='replace')[-1500:])
                assert outcome==result['outcome']=='pass',result['report']
                model.assert_called_once()
                assert [f['key'] for f in result['findings']]==[c['key'] for c in criteria]
                assert all(f['status']=='pass' for f in result['findings'])
                assert call(owner,item)['item']['state']=='review'
                print('PASS staged checklist',target,len(criteria)-1,'checks, simulated assessment, stored response and no closure')
                if target==99:
                    facts=model.call_args.args[1]
                    evidence=[line for line in facts.splitlines() if line.startswith('PASS ')]
                    assert len(evidence)==len(criteria) and evidence[-1]=='PASS review scope 99'
                    assert call(owner,item)['item']['fields']['agentName']=='demiglace-pmo'
                    assert call(owner,reviews)['request']['result'] is None
                    from pmo_acceptance_test import exercise_terminology_retry
                    config['versions'][terminology]=[93,3]
                    exercise_terminology_retry(call,base,owner,post,terminology,installed/'suite',config)
                    assert call(owner,item)['item']['state']=='review'
                if target==88:
                    facts=model.call_args.args[1]
                    assert '専用テスト26行（必須26項目）、共通テスト2行、終了記録1行、未分類0行' in facts
                    assert sum(line.startswith('PASS ') for line in facts.splitlines())==29
                    cancel_pull_review(installed,config,post,update)
                    assert call(owner,reviews+'?sequence=1')['request']['response']==result
finally:
    override=None
    compose('down','-v','--rmi','local')
if '--scope' in sys.argv:
    if '--acceptance' in sys.argv:
        sp.run([sys.executable,'-B','-X','utf8','ops/justice_candidate_test.py'],check=True)
        print('PASS PMO candidate pins only active review or explicitly reserved next working revision')
        print('PASS review scope 99')
    else:
        print('PASS review scope 68')

