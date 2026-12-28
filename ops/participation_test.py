"""Participation and anonymous publication only in synthetic Compose projects."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4
import json
import os
import subprocess
import time


def until(seconds=7200):
    return (datetime.now(timezone.utc)+timedelta(seconds=seconds)).isoformat()


def setup(call,key,owner,alias):
    po=key(alias)
    paths=['/'+call(owner,'','POST',dict(name=alias+' 内部開発'))['id'] for _ in range(2)]
    def appoint(base,roles=None,accept=False):
        path=base+'/members'
        rev=call(owner,path)['revision']
        call(owner,path+'/'+alias,'PUT',dict(revision=rev,roles=roles or ['po','read','write','manage'],
             sensitive=['log'],until=until(14400)),204)
        if accept:
            call(po,base+'/accept?revision='+str(rev+1),'POST',expect=204)
    for base in paths:
        appoint(base,accept=True)
    auditor=key(alias+'_audit')
    rev=call(owner,paths[0]+'/members')['revision']
    call(owner,paths[0]+'/members/'+alias+'_audit','PUT',dict(revision=rev,roles=['audit'],sensitive=[]),204)
    call(auditor,paths[0]+'/accept?revision='+str(rev+1),'POST',expect=204)
    return *paths,po,appoint,auditor


def browser(mode,**args):
    if os.environ.get('DG_WORK_UI')=='1':
        subprocess.run(['node','ops/participation_ux.cjs'],input=json.dumps(dict(mode=mode,**args)).encode(),
            check=True,timeout=105,env=dict(os.environ,NODE_PATH=str(Path('artifacts/ui/node_modules').resolve())))


def exercise_participation(call,key,owner,port,tls):
    base,other,po,appoint,auditor=setup(call,key,owner,'intake_po')
    guest=key('applicant')
    alt=key('other_applicant')
    path=base+'/join-requests'
    mine='/join-requests'
    gate=base+'/join-gate'
    call(owner,path,expect=403)
    assert not call(po,path)['gate']['code']
    code=call(po,gate,'PUT',dict(revision=0,open=True))['code']
    data=dict(code=code,roles=['read','write'],purpose='動作確認と条件整理')
    def apply(expected=200):
        return call(guest,mine,'POST',data,expected)
    call(None,mine,'POST',data,401)
    call(guest,mine,'POST',dict(data,code=str(uuid4())),404)
    call(po,mine,'POST',data,409)
    call(guest,mine,'POST',dict(data,roles=['read','audit']),400)
    call(guest,mine,'POST',dict(data,account='someone'),400)
    first=apply()
    assert first['state']=='pending' and not first.get('project') and base[1:] not in str(call(guest,mine))
    apply(409)
    call(guest,base+'/issues',expect=404)
    call(alt,mine+'/'+first['id']+'/withdrawn','POST',dict(revision=1),404)
    call(guest,mine+'/'+first['id']+'/withdrawn','POST',dict(revision=1))
    print('PASS J1 verified account, nonmember isolation, no duplicate, withdrawal and self request refused')
    def decision(r,action='approved',revision=1,status=200,**changes):
        fields=dict(revision=revision,action=action,reason='期限付きで確認',until=until(),roles=['read'],sensitive=[])
        return call(po,path+'/'+r['id'],'POST',dict(fields,**changes),status)
    for action in ['returned','rejected']:
        r=apply()
        assert decision(r,action)['state']==action
    r=apply()
    decision(r,roles=['manage'],status=403)
    decision(r,sensitive=['file'],status=403)
    decision(r,until=until(18000),status=403)
    decision(r,until=until(-1),status=400)
    decision(r,roles=['audit','read'],status=400)
    decision(r,account='other_applicant',status=400)
    call(po,other+'/join-requests/'+r['id'],'POST',dict(revision=1,action='approved',reason='別案件'),404)
    def race(_):
        try:
            return decision(r)['state']
        except AssertionError as e:
            assert e.args[0][2]==409
            return 'conflict'
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(race,range(2)))==['approved','conflict']
    def accept(r,expected=200):
        return call(guest,mine+'/'+r['id']+'/joined','POST',dict(revision=2),expected)
    call(guest,base+'/issues',expect=404)
    appoint(base,['read','write'])
    appoint(base)
    accept(r,409)
    assert call(guest,mine)['items'][0]['state']=='invalid'
    r=apply()
    decision(r)
    members=base+'/members'
    rev=call(owner,members)['revision']
    call(owner,members+'/applicant','PUT',dict(revision=rev,roles=['read'],sensitive=[]),204)
    call(owner,members+'/applicant?revision='+str(rev+1),'DELETE',expect=204)
    accept(r,409)
    r=apply()
    decision(r,until=until(2))
    time.sleep(2.1)
    accept(r,409)
    assert call(guest,mine)['items'][0]['state']=='expired'
    print('PASS J2 PO only, role and sensitive ceilings, return, reject, concurrent decision, replacement and expiry')
    r=apply()
    decision(r,sensitive=['log'])
    assert accept(r)['state']=='joined'
    accept(r,409)
    membership=call(guest)['projects'][0]['grant']
    assert membership['roles']==['read'] and membership['sensitive']==['log'] and membership['until']
    call(guest,base+'/issues')
    call(guest,base+'/issues','POST',dict(fields=dict(title='登録不可')),403)
    decision(r,'revoked',3)
    call(guest,base+'/issues',expect=404)
    r=apply()
    decision(r)
    call(po,gate,'PUT',dict(revision=1,open=False))
    accept(r,409)
    apply(404)
    assert len(next(i for i in call(po,path)['items'] if i['state']=='revoked')['events'])==4
    assert not call(po,other+'/join-requests')['items']
    print('PASS J3 explicit final confirmation, read-only grant, revoke, gate closure, events and reapplication')
    audit=[row['entry'] for row in call(auditor,base+'/journal')['rows']]
    assert any(e['action']=='participation.approved' and e['name']=='intake_po' and e['at'] and e['outcome']=='期限付きで確認' for e in audit)
    assert any(e['action']=='participation.revoked' for e in audit)
    call(guest,base+'/journal',expect=404)
    print('PASS J5 participation grant and revocation audit records actor, time and reason')
    browser('apply',port=port,base=base,po=po,guest=alt)
    def persisted():
        assert any(i['state']=='revoked' for i in call(po,path)['items'])
        call(guest,base+'/issues',expect=404)
        print('PASS J4 revoked access and history persisted after restart')
    return persisted


def exercise_publication(call,key,owner,port,tls):
    base,other,po,appoint,auditor=setup(call,key,owner,'publish_po')
    path=base+'/publication'
    def create(where,label):
        return call(owner,where+'/issues','POST',dict(fields=dict(title=label,body='PRIVATE_BODY',expected='PRIVATE_EXPECTED')))
    item=create(base,'公開見出し <img src=x>')
    hidden=create(base,'PRIVATE_TITLE')
    foreign=create(other,'PRIVATE_FOREIGN')
    def get(link,status=200,method='GET'):
        req=Request('https://127.0.0.1:'+str(port)+link,method=method)
        try: response=urlopen(req,context=tls,timeout=10)
        except HTTPError as exc: response=exc
        with response:
            assert response.status==status,(status,response.status)
            if status==200:
                assert 'no-store' in response.headers.get('Cache-Control','')
                assert "default-src 'none'" in response.headers['Content-Security-Policy']
            return response.read().decode()
    choice=dict(issue=item['id'],revision=1,title=True,state=False)
    data=dict(heading='見学用',summary='紹介 <script>bad()</script>',until=until(),revision=0,items=[choice])
    def preview(d,status=200):
        return call(po,path+'/preview','POST',d,status)
    def publish(d,p,status=200,where=base):
        return call(po,where+'/publication/publish','POST',dict(revision=d['revision'],preview=p['id']),status)
    assert not call(po,path)['live']
    get('/public/'+str(uuid4()),404)
    call(owner,path+'/preview','POST',data,403)
    call(None,path,expect=401)
    publish(data,dict(id=str(uuid4())),409)
    preview(dict(data,items=[dict(choice,issue=foreign['id'])]),404)
    preview(dict(data,items=[dict(choice,body=True)]),400)
    preview(dict(data,items=[dict(choice,revision=2)]),409)
    saved=preview(data)
    publish(data,saved,409,other)
    fresh=preview(data)
    publish(data,saved,409)
    assert not call(po,path)['live']
    def release(_):
        try:
            return publish(data,fresh)
        except AssertionError as e:
            assert e.args[0][2]==409
            return None
    with ThreadPoolExecutor(2) as pool:
        editions=list(pool.map(release,range(2)))
    assert editions.count(None)==1
    edition=next(e for e in editions if e)
    first=edition['link']
    publish(data,fresh,409)
    html=get(first)
    assert html==fresh['html'] and '公開見出し' in html and '&lt;img' in html
    assert not any(x in html for x in ['PRIVATE_','未対応','<script','<img','内部開発','publish_po',item['id'],base[1:]])
    print('PASS P127A default private, PO preview bound to exact selection, edition and project, encoded allowlist')
    for method in ['POST','PUT','DELETE']:get(first,405,method)
    get(first+'/issues',404)
    get('/api/projects'+base+'/issues/'+hidden['id'],401)
    get('/api/projects'+base+'/issues?query=PRIVATE',401)
    get('/api/projects'+base+'/members',401)
    get('/api/projects'+base+'/attachments/'+str(uuid4()),401)
    get('/api/projects'+base+'/journal/export',401,'POST')
    get('/api/projects'+base+'/join-requests',401)
    get('/api/projects'+base+'/issues/'+item['id']+'/timeline',401)
    data['revision']=1
    p=preview(data)
    call(owner,base+'/issues/'+item['id'],'PUT',dict(revision=1,fields=dict(item['fields'],title='PRIVATE_EDIT')))
    publish(data,p,409)
    create(base,'PRIVATE_NEW')
    assert get(first)==html
    print('PASS P127B immutable anonymous page, no members, history, search or write, no live edits, stale preview blocked')
    data.update(items=[dict(choice,title=False,state=True,revision=2)])
    second=publish(data,preview(data))['link']
    assert second!=first and '未対応' in get(second) and 'PRIVATE' not in get(second)
    get(first,404)
    call(po,path+'/stop','POST',dict(revision=1),409)
    call(po,path+'/stop','POST',dict(revision=2))
    get(second,404)
    data.update(revision=3,items=[],until=until(2))
    third=publish(data,preview(data))['link']
    time.sleep(2.1)
    get(third,404)
    data.update(revision=4,until=until())
    last=publish(data,preview(data))['link']
    appoint(base,['read'])
    appoint(base)
    get(last,404)
    assert not call(po,path)['live']
    call(po,path+'/stop','POST',dict(revision=5))
    print('PASS P127C update rotates link, stale stop denied, expired publication and former PO never restored')
    audit=[row['entry'] for row in call(auditor,base+'/journal')['rows']]
    assert {'publication.publish','publication.update','publication.stop'}<={e['action'] for e in audit if e['name']=='publish_po' and e['at']}
    assert first not in str(audit) and 'PRIVATE_BODY' not in str(audit)
    print('PASS P127E publication audit, no public link or internal body in audit marker')
    browser('publish',port=port,base=base,po=po)
    def persisted():
        get(first,404)
        get(last,404)
        assert not call(po,path)['live'] and not call(po,other+'/publication')['live']
        print('PASS P127D withdrawal and project isolation retained after restart')
    return persisted
