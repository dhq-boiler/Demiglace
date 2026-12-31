"""A fixed synthetic suite attaches a masked screen crop and two constrained database checks."""
import argparse
from base64 import b64decode
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
from secrets import token_hex
import sqlite3
import ssl
import subprocess as sp
import tempfile
import time
from urllib.request import urlopen
from uuid import uuid4
from public_directory_test import compose, env, files, project_api
from capture_rows import compare, submit


def tables(number=1, revision=3):
    db=sqlite3.connect(":memory:")
    try:
        db.execute('CREATE TABLE records (number INT, state TEXT, stored TEXT, revision INT, private TEXT)')
        db.execute('INSERT INTO records VALUES(?,"synced","true",?,"secret-canary@example.invalid")',(number,revision))
        selected=['number','state','revision','stored']
        a=compare(db,'records','stored','true',1,selected)
        b=compare(db,'records','stored','false',1,selected)
        assert a['rows']==[[str(number),'synced',str(revision),'true']] and a['actual']==1
        assert b['actual']==0 and not b['rows'] and 'canary' not in json.dumps(a)
        db.executemany("INSERT INTO records VALUES(?,?,?,?,?)",[(n,'queued','false',1,'internal') for n in range(2,20)])
        limited=compare(db,'records','state','queued',18,['number'])
        assert limited['actual']==18 and len(limited['rows'])==10
        for bad in (['private'],['number','number'],['number;']):
            try:
                compare(db,'records','stored','true',1,bad)
            except ValueError:
                continue
            raise AssertionError('Unapproved column')
        return a,b
    finally:
        db.close()


def exercise(folder, *, owner_file=False):
    compose('up','--build','--wait','web')
    port=compose('port','silverhamu','8443').rsplit(':',1)[1]
    tls=ssl.create_default_context(cadata=compose('exec','-T','web','cat','/vault/server.pem'))
    key,call=project_api(compose,port,tls)
    owner,reader,po=[key(x) for x in ('owner','reader','publisher')]
    base='/'+call(owner,'','POST',dict(name='Local verification'))['id']
    other='/'+call(owner,'','POST',dict(name='Unrelated'))['id']
    token='dj1.'+token_hex(32)
    binding=dict(project=base[1:],actor=str(uuid4()),digest=sha256(token.encode()).hexdigest())
    override=folder/'settings.json'
    override.write_text(json.dumps(dict(services=dict(web=dict(environment=dict(
        DG_PUBLIC_DOGFOODING_PROJECT=base[1:],DG_JUDGE_PROJECTS=json.dumps([binding])))))),encoding='utf8')
    files.extend(['-f',str(override)])
    compose('up','--no-build','--no-deps','--wait','web')

    def api(route,body=None,status=200,who=owner,method=None):
        return call(who,base+'/'+route,method or ('POST' if body is not None else 'GET'),body,status)

    def access(name,roles,permissions,user=None):
        v=api('members')['revision']
        api('members/'+name,dict(revision=v,roles=roles,sensitive=permissions),204,method='PUT')
        if user:
            api('accept?revision='+str(v+1),{},204,user)

    access('reader',['read'],[],reader)
    roles=['read','write','approve','environment','manage']
    if owner_file:
        po=owner
        roles.extend(['po','pm'])
        access('owner',roles,[])
        for n in range(1,109):
            assert api('issues',dict(fields=dict(type='task',title=f'Synthetic filler {n}')))['number']==n
    else:
        access('publisher',['po','read'],[],po)
        access('owner',roles,['file'])
    owner_id=api('issues')['viewer']
    posted=api('issues',dict(fields=dict(type='task',assignee=owner_id,title='Synthetic note',
        body='- [ ] Display the saved note\n- [ ] Check the missing record\n- [ ] Optional condition')))
    path='issues/'+posted['id']
    for act in ('start','review'):
        if owner_file and act=='review':
            for rev in (2,3):
                posted=api(path,dict(revision=rev,fields=dict(posted['fields'],tags=None,remainingHours=rev)),method='PUT')
        posted=api(path+'/transition',dict(action=act,reason='Run checks',revision=posted['revision']))
    assert (posted['number'],posted['revision'])==((109,5) if owner_file else (1,3))
    state=api('guest',who=po)
    rows=[dict(id=r['id'],revision=r['revision'],listed=r['id']==posted['id'],body=False,
               history=r['id']==posted['id'],comments=[],ai=r['id']==posted['id']) for r in state['items']]
    preview=api('guest/preview',dict(revision=state['revision'],publishers=[],items=rows),who=po)
    api('guest/publish',dict(revision=state['revision'],preview=preview['id']),who=po)
    history=path+'/rechecks'

    def claim():
        current=api(history)
        api(history,dict(action='request',sequence=current['total'],entries=current['entries'],revision=posted['revision']))
        job=api('review-runner',dict(action='claim'),who=token)
        assert job['issue']==posted['id'] and job['revision']==posted['revision']
        return job

    def ux(mode):
        image=folder/'region.json'
        sp.run(['node','ops/review_captures_ux.cjs'],env=env,check=True,timeout=90,
               input=json.dumps(dict(mode=mode,imagePath=str(image),key=owner,reader=reader,port=port,project=base[1:],
                                     issue=posted['number'])).encode())
        if mode=='take':
            return json.loads(image.read_bytes())

    def route(job,index=0):
        return history+'/proof/'+str(index)+'?requestId='+job['requestId']

    def submit_job(job,items):
        packet=dict(revision=job['revision'],sequence=job['sequence'],synthetic=True,items=items)
        return dict(action='answer',requestId=job['requestId'],issue=job['issue'],captures=packet,
                    outcome='fail',artifact='b'*64,report='Synthetic verification',
                    findings=[dict(key=c['key'],status='fail' if i==1 else 'pass',evidence='Fixture reply')
                              for i,c in enumerate(job['criteria'])])

    table,missing=tables(posted['number'],posted['revision'])
    first=claim()
    if owner_file:
        assert first['sequence']==1
        image=ux('take')
        reply=submit_job(first,[dict(key='item-1',image=image),dict(key='item-2',table=table)])
        reply['outcome']='pass'
        for finding in reply['findings']:
            finding['status']='pass'
        for patch in (dict(revision=4),dict(sequence=2)):
            api('review-runner',dict(reply,captures=dict(reply['captures'],**patch)),409,token)
        api('review-runner',reply,who=token)
        proofs=[history+'/1/proof/'+str(i)+'?requestId='+first['requestId'] for i in (0,1)]
        for proof in proofs:
            api(proof,status=403)
        assert not api(history).get('captureKeys')
        def public_issues():
            with urlopen('https://127.0.0.1:'+port+'/public/dogfooding',context=tls,timeout=10) as response:
                return response.read().split(b'<script id="guest-data" type="application/json">')[1].split(b'</script>')[0]
        before=public_issues()
        assert b'Synthetic note' in before and image['pixels'][:180].encode() not in before and b'Synthetic verification' not in before
        access('owner',roles,['file'])
        assert public_issues()==before
        for i,proof in enumerate(proofs):
            item=api(proof)
            info=item['info']
            assert item['status']=='available' and info['number']==109 and info['revision']==5 and info['sequence']==1
            assert info['id']==first['requestId'] and info['key']==f'item-{i+1}'
            assert (item['table']==table if i else item['image']==image)
            api(proof,status=403,who=reader)
            api(proof.replace('/1/proof/','/2/proof/'),status=404)
            api(proof.replace(first['requestId'],str(uuid4())),status=404)
        print('PASS G4 synthetic #109 r5 attempt 1: PO file-only grant exposed matching image and rows, rejected wrong revision, request, attempt and reader')
        ux('owner')
        access('owner',roles,[])
        for proof in proofs:
            api(proof,status=403)
        print('PASS G5 owner viewed image and matching table in Japanese and narrow English, both inaccessible after removal')
        return
    limit=api('protection')['policy']
    api('protection',dict(limit,quotaBytes=1,retentionSeconds=60),method='PUT')
    reply=submit_job(first,[dict(key='item-1',table=table)])
    api('review-runner',reply,413,token)
    assert api(history)['state']=='running' and not api('protection')['used']
    limit=api('protection')['policy']
    api('protection',dict(limit,quotaBytes=10**6),method='PUT')
    api('review-runner',reply,who=token)
    expiry=time.monotonic()+61
    path1=history+'/1/proof/0?requestId='+first['requestId']
    assert api(path1)['table']==table
    limit=api('protection')['policy']
    api('protection',dict(limit,retentionSeconds=None),method='PUT')
    job=claim()
    assert job['sequence']==2
    image=ux('take')
    assert len(b64decode(image['pixels']))==image['width']*image['height']
    print('PASS G1 browser captured approved local crop, blocked unexpected text and form, SQLite matching and absent rows, limited columns')
    items=[dict(key='item-1',image=image,table=table),dict(key='item-2',table=missing)]
    reply=submit_job(job,items)
    for patch,status in [
        (dict(revision=2),409),(dict(sequence=1),409),(dict(synthetic=False),400),
        (dict(items=[dict(items[0],key='other')]),400),(dict(items=[items[0],items[0]]),400),
        (dict(items=[dict(items[0],key='assessment')]),400),
        (dict(items=[dict(items[0],image=dict(image,masked=False))]),400),
        (dict(items=[dict(items[0],image=dict(image,width=1))]),400),
        (dict(items=[dict(items[0],table=dict(table,expected=2))]),400),
        (dict(items=[dict(items[0],table=dict(table,equalsValue='secret-canary'))]),400),
        (dict(items=[dict(items[0],table=dict(table,columns=['email']))]),400),
        (dict(items=[dict(items[0],table=dict(table,rows=[['1','unknown','3','true']]))]),400)]:
        api('review-runner',dict(reply,captures=dict(reply['captures'],**patch)),status,token)
    assert api(history)['state']=='running'
    api('review-runner',reply,who=token)
    api('review-runner',reply,409,token)
    assert api(history)['request']['response']['outcome']=='fail'
    print('PASS G2 accepted only the active revision, request, attempt and criterion, rejected duplicates, unexpected fields, mismatched pass and quota overflow atomically')
    path2=history+'/2/proof/0?requestId='+job['requestId']
    second=history+'/2/proof/1?requestId='+job['requestId']
    absent=history+'/2/proof/2?requestId='+job['requestId']
    assert api(path2)['image']==image and api(second)['table']==missing and api(absent)['status']=='missing'
    assert api(path2)['info']['revision']==3 and api(path2)['info']['sequence']==2
    assert 'pixels' not in json.dumps(api(history)) and 'pixels' not in json.dumps(api(path+'/timeline'))
    assert not api(history,who=reader).get('captureKeys')
    api(path2,status=403,who=reader)
    api(path2.replace(job['requestId'],first['requestId']),status=404)
    call(owner,other+'/'+path2,expect=403)
    call(owner,other+'/members/owner','PUT',dict(revision=call(owner,other+'/members')['revision'],
         roles=['read','write','approve','environment','manage'],sensitive=['file']),204)
    call(owner,other+'/'+path2,expect=404)
    file=api('protection')['files'][0]['file']
    api('attachments/'+file,status=403)
    access('reader',['read'],['file'])
    assert api(second,who=reader)['table']==missing
    access('reader',['read'],[])
    api(second,status=403,who=reader)
    with urlopen('https://127.0.0.1:'+port+'/public/dogfooding',context=tls,timeout=10) as response:
        raw=response.read()
    assert b'Synthetic note' in raw and image['pixels'][:180].encode() not in raw and b'Synthetic verification' not in raw
    print('PASS G3 restricted file access, revocation, other project, direct download, public workspace, ordinary response and timeline separation')
    compose('restart','web')
    compose('up','--no-build','--no-deps','--wait','web')
    assert api(path2)['image']==image
    ux('view')
    print('PASS G4 verified Japanese desktop and English dark 360px, keyboard, zoom, missing results, retry, mismatched counts and reduced motion')
    if time.monotonic()<expiry:
        time.sleep(expiry-time.monotonic())
    assert api(path1)['status']=='expired' and api(path2)['image']==image
    ux('expired')
    api('protection/'+file,dict(reason='Synthetic cleanup'),204)
    assert api(path2)['status']=='removed' and api(absent)['status']=='missing'
    assert api(history)['request']['response']['outcome']=='fail'
    print('PASS G5 old attempt expired, restart preserved current result, explicit removal distinct from not collected, no change of verdict')
    submit([dict(key='#109 check1',image=image),dict(key='#109 check2',table=table)])


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--owner-file',action='store_true')
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        try:
            exercise(Path(tmp),owner_file=args.owner_file)
        finally:
            compose('down','-v','--rmi','local')
