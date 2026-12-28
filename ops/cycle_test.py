"""Check relationships without treating an imported build as a judicial trial."""
def cycle_test(call,owner,legislator,auditor,project,path,issue,passed,delivery,mandate,port):
    base=project+'/trace'
    def graph(kind,id,depth=1,who=owner,direction='both'):
        return call(who,f'{base}/{kind}/{id}?depth={depth}&direction={direction}')['nodes']
    def cycle():
        return call(owner,path+'/improvements')
    preview=project+'/pmo/completions'
    def pmo():
        return next(x for x in call(owner,preview)['items'] if x['issue']==issue)
    call(auditor,preview,expect=403)
    call(legislator,preview,expect=403)
    call(owner,preview+'?page=-1',expect=400)
    current=cycle()
    assert current['current']['eligible']
    assert not pmo()['candidate'] and pmo()['reason']=='improvement'
    pending=current['items'][0]
    assert pending['team']=='judge' and pending['kind']=='supplement'
    summary=call(owner,project+'/dashboard')
    assert summary['percent']==100 and summary['items'][0]['id']==pending['id']
    assert summary['items'][0]['kind']=='resolve' and summary['items'][0]['actionable']
    resolve=path+'/improvements/'+pending['id']+'/resolve'
    call(owner,resolve,'POST',dict(reason='証拠補完',finding=passed['id']))
    candidate=pmo()
    assert candidate['candidate'] and candidate['finding']==passed['id'] and candidate==pmo()
    call(owner,resolve,'POST',dict(reason='重複',finding=passed['id']),409)
    release=dict(issue=issue,verdict=passed['id'],tag='v1.0',approvalDigest='E'*64)
    objection=call(owner,path+'/appeals','POST',dict(finding=passed['id'],reason='要再確認',due='2090-01-01T00:00:00Z'))
    assert not cycle()['current']['eligible']
    assert not pmo()['candidate'] and pmo()['reason']=='appealed'
    manager=call(owner,project+'/dashboard')
    assert manager['inconclusive']==1 and manager['percent']==0
    assert manager['items'][0]['kind']=='appeal' and not manager['items'][0]['actionable']
    assert call(legislator,project+'/dashboard')['items'][0]['actionable']
    call(owner,base+'/releases','POST',release,409)
    hearing=path+'/improvements/'+objection['id']+'/resolve'
    call(owner,hearing,'POST',dict(reason='不可'),403)
    import os
    if os.environ.get('DG_WORK_UI')=='1':
        import subprocess,json
        from pathlib import Path
        subprocess.run(['node','ops/dashboard_ux.cjs'],check=True,
                       env=dict(os.environ,NODE_PATH=str(Path('artifacts/ui/node_modules').resolve())),
                       input=json.dumps(dict(port=int(port),key=legislator)).encode())
    else:
        call(legislator,hearing,'POST',dict(reason='審議済み'))
    assert cycle()['current']['eligible']
    assert pmo()==candidate
    print('PASS PMO preview rejects unresolved work, appeals and unauthorized reads without closing issues')
    assert call(owner,project+'/dashboard')['items']==[]
    print('PASS G08 appeal, eligibility and role-specific resolution')
    build=dict(issue=issue,artifact=delivery['artifact'],run='ci-14',commit='a'*40,
               outcome='fail',passed=2,failed=1,logDigest='f'*64)
    call(owner,base+'/ci','POST',dict(build,repository='unlisted/repo'),403)
    source=call(owner,base+'/ci','POST',build)
    assert source==call(owner,base+'/ci','POST',build)
    call(owner,base+'/ci','POST',dict(build,failed=2),409)
    assert any(x['type']=='submission' for x in graph('ci_run',source['id'],direction='in'))
    for kind in ['design','minutes','wbs']:
        call(owner,base+'/documents','POST',dict(issue=issue,kind=kind,reference='gov-do',digest='b'*64))
    saved=call(owner,base+'/releases','POST',release)
    call(owner,base+'/releases','POST',release,409)
    bug=call(owner,project+'/issues','POST',dict(fields=dict(type='bug',title='再発',foundVersion='v1.0')))['id']
    call(owner,base+'/incidents','POST',dict(issue=bug,release=saved['id'],requirement=mandate,revision=2))
    upstream=graph('release',saved['id'],4,direction='in')
    assert {'submission','order','trial','requirement_version','verdict'}<={n['type'] for n in upstream}
    downstream=graph('requirement_version',mandate+'.2',4,direction='out')
    assert any(n['id']==saved['id'] for n in downstream)
    assert any(n['type']=='incident' and n['id']==bug for n in graph('release',saved['id']))
    assert all(n.get('label') is None for n in graph('issue',issue,3,auditor) if n['type']!='audit_ref')
    print('PASS G06/G07 bidirectional sources, explicit CI, appeal, resolution, release and incident')
    def damaged(file):
        nodes=graph('evidence',file)
        assert nodes[0]['availability']=='missing'
        assert not cycle()['current']['eligible']
        assert not pmo()['candidate']
        assert call(owner,project+'/dashboard')['inconclusive']==1
        call(owner,base+'/releases','POST',dict(release,tag='v2.0'),409)
    return damaged
