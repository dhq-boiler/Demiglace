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


name='dgtest'+uuid.UUID(os.environ['DG_TEST_UUID']).hex if '--scope' in sys.argv else 'dgflow'+uuid.uuid4().hex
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
        assert res.status==status,(path,res.status,status)
        return json.load(res) if status==200 else None


try:
    compose('up','--build','--wait','web')
    port=compose('port','silverhamu','8443').rsplit(':',1)[1]
    url='https://127.0.0.1:'+port+'/api/projects'
    tls=ssl.create_default_context(cadata=compose('exec','-T','web','cat','/vault/server.pem'))
    owner=compose('exec','-T','web','dotnet','Demiglace.dll','user','create-admin','owner')
    project=call(owner,'',{'name':'Synthetic'})['id']
    base='/'+project
    def member(name):
        key=compose('exec','-T','web','dotnet','Demiglace.dll','user','create',name)
        rev=call(owner,base+'/members')['revision']
        call(owner,base+'/members/'+name,dict(roles=['approve'],revision=rev,sensitive=[]),204,'PUT')
        call(key,base+'/accept?revision='+str(rev+1),{},204)
        return key
    if '--timeline' in sys.argv:
        flow=base+'/issue-flow'
        initial=call(owner,flow)
        issue=call(owner,base+'/issues',dict(fields=dict(title='履歴でレビュー移行を確認')))
        path=base+'/issues/'+issue['id']
        def move(action,revision,version,reason=None,status=200):
            return call(owner,path+'/transition',dict(action=action,revision=revision,flowRevision=version,reason=reason),status)
        def history():
            return call(owner,path+'/timeline')['items']
        move('start',1,0)
        call(owner,path+'/progress',dict(revision=2,remainingHours=0,text='実装と試験が完了'))
        move('investigated',3,0)
        diagram=call(owner,flow)
        next(n for n in diagram['nodes'] if n['id']=='review')['label']='レビュー待ち'
        next(e for e in diagram['edges'] if e['from']=='review' and e['to']=='working')['label']='追加調査'
        call(owner,flow,diagram,method='PUT')
        before=history()
        move('review',3,1,status=409)
        move('review',4,0,status=409)
        assert history()==before
        move('review',4,1)
        sp.run(['node','ops/issue_flow_ux.cjs'],input=json.dumps(dict(port=port,key=owner,timeline=project)).encode(),
               env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=50)
        submitted=history()
        assert submitted[:-1]==before
        assert [e['kind'] for e in submitted]==['created','start','progress','comment','investigated','review']
        assert [e['kind'] for e in submitted if e.get('stateChanged')]==['start','review']
        assert submitted[-1]['text'].count('対応中 → レビュー待ち')==1 and submitted[-1]['actor']=='owner'
        move('return',5,1,reason='境界値も確認')
        returned=history()
        assert returned[-1]['actor']=='owner' and returned[-1]['at'] and returned[-1]['kind']=='step'
        assert all(part in returned[-1]['text'] for part in ['レビュー待ち → 対応中','追加調査','境界値も確認'])
        call(owner,flow,dict(initial,revision=1),method='PUT')
        move('review',6,2)
        move('complete',7,2,'確認完了')
        move('reopen',8,2)
        compose('up','-d','--no-deps','--force-recreate','--wait','web')
        events=history()
        assert events[:len(returned)]==returned
        assert [e['text'].splitlines()[0] for e in events if e.get('stateChanged')]==[
            '未対応 → 対応中','対応中 → レビュー待ち','レビュー待ち → 対応中','対応中 → 確認待ち','確認待ち → 完了','完了 → 対応中']
        assert [e['at'] for e in events]==sorted(e['at'] for e in events)
        print('PASS #138 G1/G2/G3 review after progress, failed transitions, historic labels, reasons, return and reopen after restart')
        sys.exit(0)
    if '--titles' in sys.argv:
        for n in range(41):
            call(owner,base+'/issues',dict(fields=dict(title=f'件名から開く {n+1}')))
        sp.run(['node','ops/issue_flow_ux.cjs'],input=json.dumps(dict(port=port,key=owner,titles=True)).encode(),
               env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=75)
        print('PASS review scope 82')
        sys.exit(0)
    if '--listing' in sys.argv:
        for title,count in [('新規',0),('対応',1),('確認',2),('完了',3)]:
            item=call(owner,base+'/issues',dict(fields=dict(title=title)))
            for action in ['start','review','complete'][:count]:
                item=call(owner,base+'/issues/'+item['id']+'/transition',dict(revision=item['revision'],action=action,reason='確認済み'))
        sp.run(['node','ops/issue_flow_ux.cjs'],input=json.dumps(dict(port=port,key=owner,listing=True)).encode(),
               env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=70)
        print('PASS review scope 80')
        sys.exit(0)
    if '--flex' in sys.argv:
        other=member('checker')
        flow=base+'/issue-flow'
        issues=base+'/issues'
        old=call(owner,flow)
        item=call(owner,issues,dict(fields=dict(title='対象外の依頼')))
        sp.run(['node','ops/issue_flow_ux.cjs'],input=json.dumps(dict(port=port,key=owner,flex=True)).encode(),
               env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=70)
        saved=call(owner,flow)
        end,=[n['id'] for n in saved['nodes'] if n.get('terminal')]
        assert saved['explicit'] and saved['revision']==1
        def transition(key,i,action,rev,status,version=1,reason=None):
            return call(key,issues+'/'+i['id']+'/transition',dict(revision=rev,action=action,reason=reason,flowRevision=version),status)
        transition(owner,item,'reopen',2,409)
        call(owner,flow,dict(old,revision=1),409,'PUT')
        sample=call(owner,issues,dict(fields=dict(title='検査用')))
        transition(other,sample,'go:'+end,1,403,reason='対象外')
        transition(owner,sample,'go:'+end,1,400,reason=' ')
        transition(owner,sample,'go:'+end,1,409,version=0,reason='対象外')
        transition(owner,sample,'go:done',1,409)
        closed=transition(owner,sample,'go:'+end,1,200,reason='対象外')
        assert closed['resolution']=='closed' and closed['state']==end and closed['reason']=='対象外'
        for target in ('done',end,'review'):
            call(owner,flow,dict(saved,edges=saved['edges']+[{'from':end,'to':target}]),400,'PUT')
        call(owner,flow,dict(saved,edges=saved['edges']+[{'from':end,'to':'working','requireReason':True}]),method='PUT')
        transition(owner,item,'reopen',2,409,version=1,reason='再開')
        transition(owner,item,'reopen',2,400,version=2)
        reopened=transition(owner,item,'reopen',2,200,version=2,reason='再開')
        assert reopened['state']=='working' and not reopened.get('resolution')
        print('PASS transition policy: permissions, required reasons, stale diagram, protected end, optional reopen')
        print('PASS review scope 81')
        sys.exit(0)
    manager=member('aoi')
    director=member('ren')
    flow=base+'/issue-flow'
    default=call(owner,flow)
    call(manager,flow,default,403,'PUT')
    issues=base+'/issues'
    item=call(owner,issues,dict(fields=dict(title='出荷準備')))
    route=issues+'/'+item['id']
    sp.run(['node','ops/issue_flow_ux.cjs'],input=json.dumps(dict(port=port,key=owner)).encode(),
           env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=85)
    saved=call(owner,flow)
    assert saved['revision']==1 and len(saved['nodes'])==7
    extra,a,b=[n['id'] for n in saved['nodes'] if n['id'].startswith('s')]
    call(owner,flow,default,409,'PUT')
    call(owner,flow,dict(saved,edges=[]),400,'PUT')
    for target in ('review',b,'done'):
        call(owner,flow,dict(saved,edges=saved['edges']+[{'from':'working','to':target}]),400,'PUT')
    foreign=call(owner,'',dict(name='Separate'))['id']
    assert call(owner,'/'+foreign+'/issue-flow')==default
    call(owner,'/'+foreign+'/issue-flow',dict(saved,revision=0),422,'PUT')
    print('PASS flow validation: manager only, stale, cross-project, skipped gates and direct closure rejected')
    def move(user,action,rev,status=200,reason='承認記録',version=1):
        return call(user,route+'/transition',dict(revision=rev,action=action,reason=reason,flowRevision=version),status)
    assert move(owner,'start',1)['state']=='working'
    move(owner,'review',2,409)
    move(owner,'go:'+b,2,409)
    move(owner,'go:'+extra,2,409,version=0)
    assert move(owner,'go:'+extra,2)['state']==extra
    call(owner,flow,dict(default,revision=1),409,'PUT')
    assert move(owner,'go:'+a,3)['state']==a
    move(owner,'authorize',4,403)
    move(director,'authorize',4,403)
    move(manager,'authorize',4,400,reason='')
    move(manager,'complete',4,403)
    call(owner,route,dict(revision=4,fields=dict(title='差替')),403,'PUT')
    sp.run(['node','ops/issue_flow_ux.cjs'],input=json.dumps(dict(port=port,key=manager,approve=True)).encode(),
           env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=45)
    assert call(owner,route)['item']['state']==b
    move(manager,'authorize',5,403)
    assert move(director,'return',5)['state']=='working'
    move(owner,'go:'+extra,6)
    move(owner,'go:'+a,7)
    move(manager,'authorize',8)
    print('PASS flow gates: approval identity, mandatory reason, frozen content, return and repeat')
    compose('up','-d','--no-deps','--force-recreate','--wait','web')
    assert call(owner,flow)==saved
    assert move(director,'authorize',9)['state']=='review'
    call(owner,route,dict(revision=10,fields=dict(title='変更')),403,'PUT')
    assert move(owner,'complete',10)['state']=='done'
    events=call(owner,route+'/timeline')['items']
    assert [e['actor'] for e in events if e['kind']=='authorize']==['aoi','aoi','ren']
    assert any('公開許可待ち' in e['text'] for e in events)
    move(owner,'reopen',11)
    move(owner,'go:'+extra,12)
    move(owner,'go:'+a,13)
    renamed=json.loads(json.dumps(saved))
    renamed['nodes'][0]['label']='起票済み'
    call(owner,flow,renamed,200,'PUT')
    move(manager,'authorize',14,409,version=2)
    assert move(manager,'return',14,version=2)['state']=='working'
    print('PASS revision change requires fresh approvals')
    print('PASS flow history: restart, final review, close and named approvals')
finally:
    compose('down','-v','--rmi','local')
if '--scope' in sys.argv:print('PASS review scope 76')
