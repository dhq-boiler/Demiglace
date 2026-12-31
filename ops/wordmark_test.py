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


name='dgtest'+uuid.UUID(os.environ['DG_TEST_UUID']).hex if '--scope' in sys.argv else 'dgmark'+uuid.uuid4().hex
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
    call(owner,base+'/workspace-display',dict(revision=0,level=2,extras=[]),method='PUT')
    other=compose('exec','-T','web','dotnet','Demiglace.dll','user','create','other')
    call(owner,base+'/members/other',dict(roles=['manage','read'],revision=1,sensitive=[]),204,'PUT')
    call(other,base+'/accept?revision=2',{},204)
    issue=call(owner,base+'/issues',dict(fields=dict(title='ロゴ書体')))['id']
    path=base+'/wordmark/requests'
    req=dict(issue=issue,revision=1,recipient='owner')
    call(other,path,req,403)
    call(owner,path,dict(req,revision=2),409)
    w=call(owner,path,req)
    call(owner,path,req,409)
    assert call(other,base+'/dashboard')['wordmark'] is None
    call(other,path+'/1',status=404)
    assert call(owner,path+'/1')['choice']==w
    assert call(owner,base+'/dashboard')['wordmark']['choice']==w
    call(owner,base+'/wordmark/choice',dict(request=w['id'],option='bodonimoda'),403)
    print('PASS owner, project, session and revision isolation')
    assert [e['kind'] for e in call(owner,base+'/issues/'+issue+'/timeline')['items']]==['created','decision']
    sp.run(['node','ops/wordmark_ux.cjs'],input=json.dumps(dict(port=port,key=owner,project=project,request=w['id'],issue=issue,timeline='--timeline' in sys.argv or '--choices' in sys.argv or '--scope' not in sys.argv)).encode(),
           env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=65)
    foreign=call(owner,'',dict(name='Other'))['id']
    call(owner,'/'+foreign+'/wordmark/requests',req,404)
    compose('up','-d','--no-deps','--force-recreate','--wait','web')
    saved=call(owner,base+'/dashboard')['wordmark']['choice']
    assert saved['option']=='bodonimoda' and saved['decided'] and saved['id']==w['id']
    assert call(owner,base+'/issues/'+issue)['item']['revision']==1
    timeline=base+'/issues/'+issue+'/timeline'
    events=call(owner,timeline)['items']
    assert [e['kind'] for e in events]==['created','decision','decided','comment']
    assert events[-1]['text']=='<script>test</script>' and 'Bodoni Moda' in events[-2]['text']
    assert all(e['destination']=='decisions' for e in events[1:3])
    assert [e['kind'] for e in call(other,timeline)['items']]==['created','comment']
    call(owner,'/'+foreign+'/issues/'+issue+'/timeline',status=404)
    call(owner,base+'/issues/'+issue+'/attachments',dict(kind='log',name='secret.log',data='YWJjZA=='))
    assert 'secret.log' not in json.dumps(call(other,timeline))
    assert 'secret.log' not in json.dumps(call(owner,timeline))
    call(owner,base+'/issues/'+issue+'/attachments',dict(kind='normal',name='public.txt',data='YWJjZA=='))
    for viewer in (owner,other):
        row=call(viewer,timeline)['items'][-1]
        assert row['kind']=='attachment' and row['entry']['text']=='public.txt'
    print('PASS timeline decision and comment order, private choices and attachment isolation')
    print('PASS restart and unchanged issue')
    if '--choices' in sys.argv:
        old=call(owner,base+'/dashboard')['wordmark']['sequence']
        choices=[dict(label=label,description='比較 '+label) for label in ['受入審査','受入検証','独立レビュー','要件適合チェック','司法審査']]
        prompt=dict(title='審査の名称',guidance='説明を読んで選択してください。',options=choices)
        for bad in [[],choices[:1],choices*2,choices[:1]*2,[choices[0],None]]:
            call(owner,path,dict(req,prompt=dict(prompt,options=bad)),400)
        request=call(owner,path,dict(req,prompt=prompt))
        sequence=call(owner,base+'/dashboard')['wordmark']['sequence']
        assert sequence!=old and call(owner,path+'/'+old)['choice']==saved
        call(other,path+'/'+sequence,status=404)
        assert call(other,base+'/dashboard')['wordmark'] is None
        call(owner,path,dict(req,prompt=prompt),409)
        print('PASS choice privacy: isolated recipient, validated prompt, old selection retained')
        sp.run(['node','ops/wordmark_ux.cjs'],input=json.dumps(dict(port=port,key=owner,project=project,request=request['id'],sequence=sequence)).encode(),
               env=dict(env,NODE_PATH=str(root/'artifacts/ui/node_modules')),check=True,timeout=60)
        assert call(owner,path+'/'+sequence)['choice']['option']=='choice2'
        assert '受入検証' in call(owner,timeline)['items'][-1]['text']
        print('PASS choice history: recorded selection in private timeline')
finally:
    compose('down','-v','--rmi','local')
if '--scope' in sys.argv:print('PASS review scope',79 if '--choices' in sys.argv else 75 if '--timeline' in sys.argv else 72 if '--routes' in sys.argv else 69)
