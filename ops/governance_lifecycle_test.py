"""Lifecycle checks for issue-bound delegation and restart recovery."""
from datetime import datetime, timezone, timedelta
import json
from time import sleep
from urllib.request import Request, urlopen
from urllib.error import HTTPError


def lifecycle(call, owner, supervisor, judge, auditor, port, tls):
    project = '/'+call(owner, '', 'POST', {'name':'委任の更新'})['id']
    for n,(account,token,roles) in enumerate([
        ('g02super',supervisor,['write','approve']),
        ('g02judge',judge,['write','approve']),
        ('g02audit',auditor,['audit'])]):
        revision = 1+2*n
        call(owner,project+'/members/'+account,'PUT',
             dict(roles=roles,sensitive=[],revision=revision),204)
        call(token,project+'/accept?revision='+str(revision+1),'POST',expect=204)
    issue = call(owner,project+'/issues','POST',dict(fields=dict(title='役割の更新')))['id']
    path = project+'/issues/'+issue
    route = path+'/governance'

    def session(token, name):
        result=call(token,project+'/clients','POST',dict(name=name,model='test-v1',
            minutes=20,scopes=['govern'],issue=issue))
        return result['client']['id'],result['token']

    def start(token, revision, status):
        request=Request(f'https://127.0.0.1:{port}/api/integration/governance',
            json.dumps(dict(issue=issue,revision=revision,action='start')).encode(),
            {'Authorization':'Bearer '+token,'Content-Type':'application/json'})
        try:
            response=urlopen(request,context=tls,timeout=10)
        except HTTPError as error:
            response=error
        with response:
            assert response.status==status,(response.status,status)

    builder,old=session(owner,'first')
    sup,_=session(supervisor,'second')
    verifier,_=session(judge,'third')
    roles=dict(builder=builder,supervisor=sup,judge=verifier)
    call(owner,route,'PUT',dict(roles,revision=1))
    call(owner,route,'PUT',dict(roles,revision=2,supervisor=verifier,judge=sup),403)
    call(owner,path+'/recipes/comparisons/','POST',dict(revision=2,action='approve',reason='manual'),403)
    call(owner,project+'/clients/'+builder,'DELETE',expect=204)
    start(old,2,401)
    roles['builder'],fresh=session(owner,'replacement')
    start(fresh,2,403)
    call(owner,route,'PUT',dict(roles,revision=2))
    start(old,3,401)
    start(fresh,2,409)
    call(owner,project+'/members/g02judge','PUT',dict(revision=7,roles=['approve'],
        sensitive=[],until=(datetime.now(timezone.utc)+timedelta(seconds=5)).isoformat()),204)
    start(fresh,3,403)
    roles['judge'],_=session(judge,'temporary')
    call(owner,route,'PUT',dict(roles,revision=3))
    sleep(5.1)
    start(fresh,4,403)
    assert call(owner,path)['item']['state']=='open'
    journal=call(auditor,project+'/journal')
    assert sum(r['entry']['action']=='governance.assign' for r in journal['rows'])==9
    assert 'dg1.' not in json.dumps(journal)
    print('PASS G02 expired peer, revocation, rebind, same-permission role swap, comparison and audit',flush=True)

    def persisted():
        saved=call(owner,route)
        assert saved['revision']==4 and saved['roles']['builder']['session']==roles['builder']
        call(owner,path+'/transition','POST',dict(revision=4,action='start'),403)
        call(owner,project+'/members/g02judge','PUT',dict(revision=8,roles=['approve'],sensitive=[]),204)
        call(judge,project+'/accept?revision=9','POST',expect=204)
        start(fresh,4,403)
        roles['judge'],_=session(judge,'renewed')
        call(owner,route,'PUT',dict(roles,revision=4))
        start(fresh,5,200)
        assert call(owner,path)['item']['state']=='working'
        print('PASS G02 role binding after restart',flush=True)
    return persisted
