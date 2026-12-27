"""Revoked ballots stay invalid through credential changes and re-invitations."""
from concurrent.futures import ThreadPoolExecutor


def exercise_terms(call, key, owner):
    p='/'+call(owner,'','POST',dict(name='議員資格'))['id']
    first=key('term_one')
    second=key('term_two')
    def seat(name,token,version):
        call(owner,p+'/members/'+name,'PUT',dict(roles=['legislate'],sensitive=[],revision=version),204)
        call(token,p+'/accept?revision='+str(version+1),'POST',expect=204)
    seat('term_one',first,1)
    seat('term_two',second,3)
    root=p+'/requirements'
    roster=call(first,root)['voters']
    proposal=dict(revision=0,title='二人で決定',body='記録を残す',acceptance='旧票は失効',
                  reason='二重計上の防止',issues=[],voters=[v['id'] for v in roster],
                  quorum=2,requiredYes=2,vetoes=[],conflict=False)
    entry=call(first,root,'POST',proposal)
    path=root+'/'+entry['id']
    vote=dict(revision=1,choice='yes',reason='記録を確認')
    def cast(token):
        return call(token,path+'/votes','POST',vote)
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(cast,[first,second]))
    assert sorted(item['status'] for item in results)==['approved','pending']
    assert all(item['contentDigest']==entry['contentDigest'] for item in results)
    second=key('term_two','rotate')
    assert call(second,path)['status']=='approved'
    call(owner,p+'/members/term_two?revision=5','DELETE',expect=204)
    seat('term_two',second,6)
    current=call(first,path)
    assert current['yes']==1 and current['status']=='pending' and len(current['invalid'])==1
    key('term_one','disable')
    first=key('term_one','rotate')
    current=call(first,path)
    assert current['yes']==0 and len(current['invalid'])==2
    assert len(current['ballots'])==2 and not any(b['valid'] for b in current['ballots'])
    revised=call(first,path,'PUT',dict(proposal,revision=1))
    assert revised['contentDigest']!=entry['contentDigest'] and revised['ballots']==[]
    print('PASS G01 concurrent votes, digest, rotation, removal, re-invite and disabled account',flush=True)
    def persisted():
        assert call(first,path+'?revision=1')['contentDigest']==entry['contentDigest']
        assert call(first,path)['contentDigest']==revised['contentDigest']
        print('PASS G01 stable version digests after restart',flush=True)
    return persisted
