"""Independent G03 work order integration test across REST and MCP."""


def exercise_work_orders(call, key, owner, port, tls):
    import json, time, urllib.error, urllib.request
    from concurrent.futures import ThreadPoolExecutor

    casepath = '/' + call(owner, '', 'POST', dict(name='DG-004 work orders'))['id']
    roster = [
        ('wo_builder', 'write'), ('wo_supervisor', 'write'), ('wo_judge', 'approve'),
        ('wo_leg_one', 'legislate'), ('wo_leg_two', 'legislate'),
        ('wo_audit', 'audit'),
    ]
    accounts = {}
    for idx, (handle, role) in enumerate(roster):
        accounts[handle] = key(handle)
        ver = idx * 2 + 1
        call(owner, f'{casepath}/members/{handle}', 'PUT', dict(roles=[role], sensitive=[], revision=ver), 204)
        call(accounts[handle], f'{casepath}/accept?revision={ver + 1}', 'POST', expect=204)

    issue = call(owner, casepath + '/issues', 'POST', dict(fields=dict(title='DG-004')))['id']
    path = f'{casepath}/issues/{issue}'

    def new_client(who, label):
        return call(who, casepath + '/clients', 'POST', dict(
            name=label, model='test-v1', minutes=5, scopes=['govern'], issue=issue,
        ))

    b = new_client(accounts['wo_builder'], 'builder')
    s = new_client(accounts['wo_supervisor'], 'supervisor')
    j = new_client(accounts['wo_judge'], 'judge')
    alias = new_client(owner, 'alias')
    roles = dict(builder=b['client']['id'], supervisor=s['client']['id'], judge=j['client']['id'])
    call(owner, path + '/governance', 'PUT', dict(roles, revision=1))

    council = [accounts['wo_leg_one'], accounts['wo_leg_two']]
    bills = casepath + '/requirements'
    voters = [v['id'] for v in call(council[0], bills)['voters']]
    proposal = dict(
        title='G03委託統制', body='承認済み要件の下で作業委託する', acceptance='未提出や違反を拒否',
        reason='作業委託の統制', issues=[issue], voters=voters,
        vetoes=[], quorum=2, requiredYes=2, conflict=False, revision=0,
    )
    mandate = bills + '/' + call(council[0], bills, 'POST', proposal)['id']

    def approve(ver):
        res = None
        for voter in council:
            res = call(voter, mandate + '/votes', 'POST', dict(revision=ver, choice='yes', reason='賛成'))
        assert res['status'] == 'approved', res

    def rpc(session, tool, args, mcp=False):
        route = '/mcp' if mcp else ('/api/integration/work' if tool == 'work_order' else '/api/integration/governance')
        payload = dict(jsonrpc='2.0', method='tools/call', params=dict(name=tool, arguments=args), id=1) if mcp else args
        headers = {
            'Authorization': 'Bearer ' + session['token'], 'Content-Type': 'application/json',
            'Accept': 'application/json, text/event-stream', 'MCP-Protocol-Version': '2025-06-18',
        }
        req = urllib.request.Request(f'https://127.0.0.1:{port}{route}', json.dumps(payload).encode(), headers)
        try:
            with urllib.request.urlopen(req, context=tls, timeout=10) as res:
                raw = res.read().decode()
                if not mcp:
                    return res.status, (json.loads(raw) if raw else {})
                msg = json.loads(next((x[6:] for x in raw.splitlines() if x.startswith('data: ')), raw))
                if 'error' in msg:
                    return msg['error'].get('code', 500), msg['error']
                out = msg['result']
                body = json.loads(out['content'][0]['text'])
                if isinstance(body, dict) and isinstance(body.get('status'), int):
                    return body['status'], body
                return (400 if out.get('isError') else 200), body
        except urllib.error.HTTPError as ex:
            raw = ex.read().decode()
            try:
                return ex.code, (json.loads(raw) if raw else {})
            except Exception:
                return ex.code, {'raw': raw}

    def govern(session, action, rev, mcp=False):
        return rpc(session, 'govern_issue', dict(action=action, revision=rev, issue=issue, reason='g03'), mcp)[0]

    def work(session, args, expect=200, mcp=False):
        code, body = rpc(session, 'work_order', args, mcp)
        assert code == expect, (code, expect, body, args, mcp)
        if expect == 200:
            for field in ('id', 'issue', 'version', 'state', 'attempts'):
                assert field in body, body
            assert body['issue'] == issue, body
        return body

    def issue_rev(fallback):
        doc = call(owner, path)
        return doc.get('revision') or doc.get('item', {}).get('revision') or fallback

    def plan_args(rev, **overrides):
        base = dict(
            issue=issue, action='plan', revision=rev, wbs='gov-do',
            tasks=['設計', '実装'], allowed=['src/'], denied=['src/private/'],
            seconds=100, maxAttempts=2, maxCalls=4, maxTokens=1000, maxYen=50,
        )
        base.update(overrides)
        return base

    # Pre-approval, start, role/judiciary 403, stale revision 409, unapproved 409, and pre-submit review 409
    assert govern(b, 'start', 2) == 409
    work(s, plan_args(2), expect=409)
    approve(1)
    assert govern(b, 'start', 2, mcp=True) == 200
    assert call(owner, path)['item']['state'] == 'working'
    assert govern(s, 'review', 3) == 409
    work(s, plan_args(2), expect=409)
    work(b, plan_args(3), expect=403)
    work(j, plan_args(3), expect=403)
    work(alias, plan_args(3), expect=403, mcp=True)
    call(council[1], mandate, 'PUT', dict(proposal, revision=1, body='再承認が必要'))
    work(s, plan_args(3), expect=409, mcp=True)
    approve(2)

    # Happy path: plan -> status -> concurrent REST/MCP claim -> progress -> submit -> govern_issue review
    o = work(s, plan_args(3))
    assert o['state'] == 'waiting' and o['attempts'] == 0, o
    st = work(b, dict(issue=issue, action='status'), mcp=True)
    assert st['id'] == o['id'] and st['state'] == 'waiting', st
    work(j, dict(issue=issue, action='status'), expect=403)
    work(j, dict(issue=issue, action='status'), expect=403, mcp=True)
    work(alias, dict(issue=issue, action='status'), expect=403)
    work(s, dict(issue=issue, action='claim', order=o['id'], version=o['version']), expect=403)
    assert govern(s, 'review', 3) == 409

    with ThreadPoolExecutor(2) as pool:
        claims = list(pool.map(lambda m: rpc(b, 'work_order', dict(issue=issue, action='claim', order=o['id'], version=o['version']), m), [False, True]))
    assert sorted(c for c, _ in claims) == [200, 409], claims
    o = next(body for c, body in claims if c == 200)
    assert o['state'] == 'active', o
    work(b, dict(issue=issue, action='progress', order=o['id'], version=o['version'] - 1, done=1, tokens=100, yen=5), expect=409)
    o = work(b, dict(issue=issue, action='progress', order=o['id'], version=o['version'], done=1, tokens=100, yen=5), mcp=True)
    assert o['state'] == 'active', o
    assert govern(s, 'review', 3, mcp=True) == 409

    good_files = [dict(path='src/A.cs', content='text')]
    work(s, dict(issue=issue, action='submit', order=o['id'], version=o['version'], files=good_files, selfTest='ok', tokens=100, yen=5, done=2), expect=403)
    o = work(b, dict(issue=issue, action='submit', order=o['id'], version=o['version'], files=good_files, selfTest='ok', tokens=100, yen=5, done=2))
    assert o['state'] == 'submitted', o
    from work_usage import compare
    request = urllib.request.Request(
        f'https://127.0.0.1:{port}/api/projects{casepath}/journal/export',
        headers={'Authorization': 'Bearer ' + accounts['wo_audit']}, method='POST')
    with urllib.request.urlopen(request, timeout=10, context=tls) as response:
        raw = response.read()
    head = json.loads(raw)['head']['digest']
    rows = [dict(order=o['id'], call=n, tokens=100, yen=5) for n in (1, 2)]

    def reconcile(items, audit=raw, anchor=head):
        return compare(audit, json.dumps(dict(project=casepath[1:], usage=items)), anchor)

    assert reconcile(rows[::-1])['status'] == 'match'
    assert reconcile([])['status'] == 'mismatch'
    assert reconcile(rows+[dict(rows[0], call=3)])['status'] == 'mismatch'
    shifted = [dict(rows[0], tokens=99, yen=6), dict(rows[1], tokens=101, yen=4)]
    assert len(reconcile(shifted)['differences']) == 2
    for items, audit, anchor in [
        (rows*2, raw, head), ([dict(rows[0], yen=True)], raw, head),
        (rows, raw.replace(b'work.progress', b'work.interrupt'), head),
        (rows, raw, '0'*64)]:
        try:
            reconcile(items, audit, anchor)
        except ValueError:
            continue
        raise AssertionError('Invalid usage or journal accepted')
    print('PASS work usage reconciliation with auditor export and synthetic provider records', flush=True)
    assert govern(s, 'review', issue_rev(3), mcp=True) == 200
    assert call(owner, path)['item']['state'] == 'review'
    assert govern(j, 'return', issue_rev(4), mcp=True) == 200
    assert call(owner, path)['item']['state'] == 'working'
    rev = issue_rev(5)
    assert govern(s, 'review', rev) == 409

    # Fail returns to waiting until maxAttempts, then blocks further claims
    o = work(s, plan_args(rev, maxCalls=8), mcp=True)
    o = work(b, dict(issue=issue, action='claim', order=o['id'], version=o['version']))
    work(s, dict(issue=issue, action='fail', order=o['id'], version=o['version'], reason='x', tokens=0, yen=0), expect=403)
    o = work(b, dict(issue=issue, action='fail', order=o['id'], version=o['version'], reason='retry', tokens=0, yen=0), mcp=True)
    assert o['state'] == 'waiting' and o['attempts'] == 1, o
    o = work(b, dict(issue=issue, action='claim', order=o['id'], version=o['version']), mcp=True)
    o = work(b, dict(issue=issue, action='fail', order=o['id'], version=o['version'], reason='exhausted', tokens=0, yen=0))
    assert o['state'] != 'waiting' and o['attempts'] == 2, o
    assert rpc(b, 'work_order', dict(issue=issue, action='claim', order=o['id'], version=o['version']))[0] in (409, 429)

    work(s, plan_args(rev), expect=409)
    view=call(owner,casepath+'/dashboard')
    assert view['returns']==1 and view['rework']==2, view
    assert view['items'][0]['kind']=='blocked' and view['items'][0]['id']==o['id']
    print('PASS G08 retries and returned work counted separately')

    def fresh(expected=200, **options):
        nonlocal issue, path, b, s, j, proposal, mandate
        issue = call(owner, casepath + '/issues', 'POST', dict(fields=dict(title='DG-004')))['id']
        path = f'{casepath}/issues/{issue}'

        b = new_client(accounts['wo_builder'], 'builder')
        s = new_client(accounts['wo_supervisor'], 'supervisor')
        j = new_client(accounts['wo_judge'], 'judge')
        roles = dict(builder=b['client']['id'], supervisor=s['client']['id'], judge=j['client']['id'])
        call(owner, path + '/governance', 'PUT', dict(roles, revision=1))

        proposal = dict(proposal, issues=[issue], revision=0)
        mandate = bills + '/' + call(council[0], bills, 'POST', proposal)['id']

        approve(1)
        assert govern(b, 'start', 2) == 200
        return work(s, plan_args(3, **options), expect=expected)

    def claim(**options):
        order = fresh(**options)
        return work(b, dict(issue=issue, action='claim', order=order['id'], version=order['version']))

    def stopped(cause):
        cur = work(s, dict(issue=issue, action='status'))
        assert cur['state'] == 'stopping' and cur['stopReason'] == cause, cur
        closed = work(b, dict(issue=issue, action='stopped', order=cur['id'], version=cur['version']))
        assert closed['state'] == 'cancelled'

    # Cancel: active -> stopping -> builder stopped -> cancelled; waiting -> cancelled
    o = fresh()
    o = work(b, dict(issue=issue, action='claim', order=o['id'], version=o['version']))
    work(b, dict(issue=issue, action='cancel', order=o['id'], version=o['version'], reason='no'), expect=403)
    o = work(s, dict(issue=issue, action='cancel', order=o['id'], version=o['version'], reason='halt'), mcp=True)
    assert o['state'] == 'stopping', o
    work(s, dict(issue=issue, action='stopped', order=o['id'], version=o['version']), expect=403)
    o = work(b, dict(issue=issue, action='stopped', order=o['id'], version=o['version']), mcp=True)
    assert o['state'] == 'cancelled', o
    o = fresh()
    assert work(s, dict(issue=issue, action='cancel', order=o['id'], version=o['version'], reason='drop'))['state'] == 'cancelled'

    for name in ('ops/out.py', 'src/private/Secret.cs', 'src/PRIVATE/key.txt', 'src/../a.txt'):
        o = claim()
        work(b, dict(issue=issue, action='submit', order=o['id'], version=o['version'],
                     files=[dict(path=name, content='x')], selfTest='ok', tokens=10, yen=1, done=2),
             expect=403, mcp=name.startswith('src/'))
        stopped('isolation_denied')

    for tokens, yen, calls in [(1001,1,4),(10,51,4),(10,1,1)]:
        o = claim(maxCalls=calls)
        work(b, dict(issue=issue, action='progress', order=o['id'], version=o['version'],
                     done=1, tokens=tokens, yen=yen), expect=429, mcp=yen>1)
        stopped('quota_exceeded')

    o = claim(seconds=1)
    time.sleep(1.5)
    work(b, dict(issue=issue, action='progress', order=o['id'], version=o['version'],
                 done=1, tokens=10, yen=1), expect=409)
    stopped('expired')
    blocks = [x for x in call(owner, casepath + '/dashboard')['items'] if x['kind'] == 'blocked' and x['issue'] == issue]
    assert len(blocks) == 1 and blocks[0]['id'] == o['id'] and blocks[0]['basis'] == 'expired'
    assert blocks[0]['actionable'] and blocks[0]['due'] == o['deadline']
    work(b, dict(issue=issue, action='claim', order=o['id'], version=o['version']), expect=409, mcp=True)
    latest = call(owner, path + '/work')
    assert latest['state'] == 'cancelled' and latest['id'] == o['id']
    for transport in (False, True):
        work(b, dict(issue=issue, action='claim', order=o['id'], version=latest['version']),
             expect=409, mcp=transport)
    assert call(owner, path + '/work')['version'] == latest['version']
    print('PASS A22 expired order cannot resume even at latest version via REST and MCP')
    import os
    if os.environ.get('DG_WORK_UI') == '1':
        import subprocess
        from pathlib import Path
        subprocess.run(['node', 'ops/work_ux.cjs'], check=True,
                       env=dict(os.environ, NODE_PATH=str(Path('artifacts/ui/node_modules').resolve())),
                       input=json.dumps(dict(port=int(port), key=owner, expired=o['id'], due=o['deadline'])).encode())

    o = claim()
    call(council[1], mandate, 'PUT', dict(proposal, revision=1, body='作業中の要件改版'))
    work(b, dict(issue=issue, action='progress', order=o['id'], version=o['version'],
                 done=1, tokens=10, yen=1), expect=409, mcp=True)
    approve(2)
    stopped('mandate_changed')
    from work_runner import work_api, execute
    planned = fresh()
    builder = work_api(f'https://127.0.0.1:{port}', b['token'], tls)
    def interrupt_on_submit(target, action, **args):
        if action == 'submit':
            call(owner, path + '/work/cancel', 'POST',
                 dict(order=args['order'], version=args['version'], reason='中断競合'))
        return builder(target, action, **args)
    try:
        execute(interrupt_on_submit, planned, {'src/a.txt':'a'},
                ['python', '-c', "open('src/a.txt','w').write('b')"], tokens=1, yen=0, self_test='test')
        raise AssertionError('cancelled delivery accepted')
    except urllib.error.HTTPError as ex:
        assert ex.code == 409
    assert call(owner, path + '/work')['state'] == 'cancelled'
    o = claim()
    call(accounts['wo_judge'], casepath + '/clients/' + j['client']['id'], 'DELETE', expect=204)
    work(b, dict(issue=issue, action='progress', order=o['id'], version=o['version'],
                 done=1, tokens=1, yen=0), expect=409)
    stopped('revoked')
    assert govern(s, 'review', 3) in (403, 409)
    print('PASS G03 peer revocation stops active work before review')

    def release_test_clients():
        for handle, session in zip(('wo_builder','wo_supervisor','wo_judge'),(b,s,j)):
            call(accounts[handle],casepath+'/clients/'+session['client']['id'],'DELETE',expect=204)
    # G1. A work attempt is bound to the current capabilities, not a reusable flag.
    o = fresh()
    route = path + '/delegation'
    view = call(owner, route)
    assert view['responsible'] and not view['pending']
    assert [r['mode'] for r in view['rules'] if r['locked']] == ['deny','deny']
    def rule(view, mode, project=False):
        return dict(revision=3, project=project, projectRevision=view['stamp']['project'],
                    localRevision=view['stamp']['local'], rule=dict(operation='implement',environment='sandbox',mode=mode))
    call(accounts['wo_builder'], route, 'PUT', rule(view, 'ask'), 403)
    updated = call(owner, route, 'PUT', rule(view, 'ask', True))
    call(owner, route, 'PUT', rule(view,'deny'), 409)
    call(owner, route, 'PUT', rule(updated,'auto'), 403)
    attempt = dict(issue=issue, action='claim', order=o['id'], version=o['version'])
    work(b, attempt, 409, mcp=True)
    def decision(data):
        return dict(stamp=data['stamp'], revision=3, order=o['id'], version=o['version'], allow=True, reason='第1試行')
    approve_path = route+'/decision'
    assert updated['pending']
    call(accounts['wo_builder'],approve_path,'POST',decision(updated),403)
    call(owner,approve_path,'POST',decision(updated))
    call(owner,approve_path,'POST',decision(updated),409)
    denied=call(owner,route,'PUT',rule(updated,'deny'))
    work(b,attempt,403)
    new=call(owner,route,'PUT',rule(denied,'ask'))
    call(owner,approve_path,'POST',decision(updated),409)
    work(b,attempt,409)
    call(owner,approve_path,'POST',decision(new))
    active=work(b,attempt)
    work(b,attempt,409,mcp=True)
    assert active['attempts']==1
    view=call(owner,route)
    assert {'hold','approve','deny','resume'} <= {e['action'] for e in view['history']}
    call(owner,route,'PUT',rule(view,'auto',True))
    stopped('policy_changed')
    release_test_clients()
    o=claim()
    work(b,dict(action='submit',issue=issue,order=o['id'],version=o['version'],tokens=0,yen=0,
                done=2,selfTest='',files=good_files),400)
    stopped('evidence_missing')
    release_test_clients()
    print('PASS G1 delegation scoped review, forbidden downgrade, stale approvals, resume once, missing evidence')
    limits = casepath + '/issues/work-limits'
    call(accounts['wo_builder'], limits, expect=403)
    current = call(owner, limits)
    updated = call(owner, limits, 'PUT', dict(current, monthlyYen=1))
    assert updated['revision'] == current['revision'] + 1
    call(owner, limits, 'PUT', current, 409)
    fresh(expected=429)
    print('PASS G03 cancellation at submission and monthly reservation')
    print('PASS G03 work orders REST/MCP, lifecycle, retries, cancel, permissions, paths, budgets, expiry, revisions')
    call(owner,limits,'PUT',dict(current,revision=updated['revision']))
    import subprocess
    from work_sandbox import _local_engine
    planned=fresh()
    builder=work_api(f'https://127.0.0.1:{port}', b['token'], tls)
    switch=casepath+'/automation'
    engine=_local_engine(lambda: None)
    prefix='demiglace-work-'+planned['id'].replace('-','')+'-'
    def containers():
        return subprocess.check_output([*engine,'ps','-a','--filter','name='+prefix,
            '--format','{{.Names}} {{.State}}'],text=True,timeout=5).splitlines()
    active={}
    observed=[]
    def interrupt_running(target,action,**args):
        if action=='status' and active and not observed:
            running=[row for row in containers() if row.startswith(prefix) and row.endswith(' running')]
            if running:
                assert len(running)==1
                observed.extend(running)
                call(owner,switch,'POST',dict(action='stop',revision=0))
        result=builder(target,action,**args)
        if action=='claim':
            active.update(result)
        return result
    try:
        execute(interrupt_running,planned,{'src/a.txt':'a'},
                ['python','-c','import time; time.sleep(20)'],tokens=1,yen=0,self_test='test')
        raise AssertionError('emergency stop ignored')
    except urllib.error.HTTPError as ex:
        assert ex.code==401 and observed
    assert not containers()
    print('PASS emergency stop removes the running work container after credential revocation')
    after=call(owner,path+'/work')
    assert after['id']==active['id'] and after['state']=='stopping'
    for mcp in (False,True):
        work(b,dict(issue=issue,action='progress',order=active['id'],version=active['version'],
                    done=1,tokens=1,yen=1),expect=401,mcp=mcp)
    call(owner,switch,'POST',dict(action='resume',revision=1))
    work(s,dict(issue=issue,action='status'),expect=401)
    assert call(owner,path+'/work')['state'] in ('stopping','blocked')
    print('PASS emergency stop interrupts an active order and revokes REST and MCP credentials permanently')
