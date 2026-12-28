"""Independent G04/G05 judiciary black-box integration test across REST and MCP."""


def exercise_judiciary(call, key, owner, port, tls, compose):
    import base64, hashlib, json, urllib.error, urllib.request, uuid

    casepath = '/' + call(owner, '', 'POST', dict(name='DG-005 judiciary'))['id']
    roster = [
        ('jd_builder', 'write'), ('jd_supervisor', 'write'),
        ('jd_judge', 'approve'), ('jd_spare_judge', 'approve'),
        ('jd_leg_one', 'legislate'), ('jd_leg_two', 'legislate'), ('jd_audit', 'audit'),
    ]
    accounts = {}
    for idx, (handle, role) in enumerate(roster):
        accounts[handle] = key(handle)
        ver = idx * 2 + 1
        call(owner, f'{casepath}/members/{handle}', 'PUT', dict(roles=[role], sensitive=[], revision=ver), 204)
        call(accounts[handle], f'{casepath}/accept?revision={ver + 1}', 'POST', expect=204)

    council = [accounts['jd_leg_one'], accounts['jd_leg_two']]
    bills = casepath + '/requirements'
    voters = [v['id'] for v in call(council[0], bills)['voters']]
    categories = [
        'unit', 'integration', 'system', 'regression', 'ux',
        'accessibility', 'performance', 'security', 'device',
    ]

    def rpc(session, tool, args, mcp=False):
        routes = {
            'work_order': '/api/integration/work',
            'govern_issue': '/api/integration/governance',
            'judiciary': '/api/integration/judiciary',
        }
        route = '/mcp' if mcp else routes[tool]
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

    def judge(session, args, expect=200, mcp=False):
        code, body = rpc(session, 'judiciary', args, mcp)
        assert code == expect, (code, expect, body, args, mcp)
        return body

    def govern(session, issue_id, action, rev, mcp=False):
        return rpc(session, 'govern_issue', dict(action=action, revision=rev, issue=issue_id, reason='g04-g05'), mcp)[0]

    def work(session, args, mcp=False):
        code, body = rpc(session, 'work_order', args, mcp)
        assert code == 200, (code, body, args)
        return body

    def issue_rev(path, fallback):
        doc = call(owner, path)
        return doc.get('revision') or doc.get('item', {}).get('revision') or fallback

    def new_client(who, label, issue_id):
        return call(who, casepath + '/clients', 'POST', dict(
            name=label, model='test-v1', minutes=5, scopes=['govern'], issue=issue_id,
        ))

    def approve_bill(mandate_path, ver):
        res = None
        for voter in council:
            res = call(voter, mandate_path + '/votes', 'POST', dict(revision=ver, choice='yes', reason='賛成'))
        assert res['status'] == 'approved', res

    def make_checks(required=('system', 'unit')):
        req_set = set(required)
        out = []
        for cat in categories:
            if cat in req_set:
                out.append(dict(
                    category=cat, required=True, reason=f'{cat}検証対象',
                    procedure=f'{cat}手順を実行', expected=f'{cat}期待値を満たす',
                ))
            else:
                out.append(dict(category=cat, required=False, reason=f'{cat}は今回対象外', procedure='', expected=''))
        return out

    def evidence_pair(text):
        raw = text.encode('utf-8')
        return base64.b64encode(raw).decode('ascii'), hashlib.sha256(raw).hexdigest()

    def setup_working_v3(title, dependencies=None):
        issue_id = call(owner, casepath + '/issues', 'POST', dict(fields=dict(title=title,dependencies=dependencies)))['id']
        path = f'{casepath}/issues/{issue_id}'
        b = new_client(accounts['jd_builder'], 'builder', issue_id)
        s = new_client(accounts['jd_supervisor'], 'supervisor', issue_id)
        j = new_client(accounts['jd_judge'], 'judge', issue_id)
        spare_j = new_client(accounts['jd_spare_judge'], 'spare-judge', issue_id)
        alias = new_client(owner, 'owner-alias', issue_id)
        roles = dict(builder=b['client']['id'], supervisor=s['client']['id'], judge=j['client']['id'])
        call(owner, path + '/governance', 'PUT', dict(roles, revision=1))
        proposal = dict(
            title=f'{title}要件', body='独立試験と判定を実施する', acceptance='全必須試験の証拠を照合',
            reason='司法統制', issues=[issue_id], voters=voters,
            vetoes=[], quorum=2, requiredYes=2, conflict=False, revision=0,
        )
        mandate = bills + '/' + call(council[0], bills, 'POST', proposal)['id']
        approve_bill(mandate, 1)
        assert govern(b, issue_id, 'start', 2) == 200
        assert call(owner, path)['item']['state'] == 'working'
        assert issue_rev(path, 0) == 3
        return dict(issue=issue_id, path=path, b=b, s=s, j=j, spare_j=spare_j, alias=alias, proposal=proposal, mandate=mandate)

    def deliver_to_review(ctx, content, mcp=False):
        rev = issue_rev(ctx['path'], 3)
        o = work(ctx['s'], dict(
            issue=ctx['issue'], action='plan', revision=rev, wbs='gov-do',
            tasks=['実装'], allowed=['src/'], denied=['src/private/'],
            seconds=100, maxAttempts=2, maxCalls=4, maxTokens=1000, maxYen=50,
        ), mcp=mcp)
        o = work(ctx['b'], dict(issue=ctx['issue'], action='claim', order=o['id'], version=o['version']))
        work(ctx['b'], dict(
            issue=ctx['issue'], action='submit', order=o['id'], version=o['version'],
            files=[dict(path='src/Target.cs', content=content)], selfTest='ok', tokens=20, yen=1, done=1,
        ), mcp=mcp)
        assert govern(ctx['s'], ctx['issue'], 'review', issue_rev(ctx['path'], rev), mcp=mcp) == 200
        assert call(owner, ctx['path'])['item']['state'] == 'review'

    def is_sha256(val):
        return isinstance(val,str) and len(val)==64 and all(c in '0123456789abcdefABCDEF' for c in val)

    # 1. Pre-lock inspect forbidden (固定前403) even after submission and supervisor review
    pre = setup_working_v3('DG-005 pre-lock')
    deliver_to_review(pre, 'public class PreLock {}')
    judge(pre['j'], dict(issue=pre['issue'], action='inspect', plan=str(uuid.uuid4())), expect=403)
    judge(pre['j'], dict(issue=pre['issue'], action='inspect', plan=str(uuid.uuid4())), expect=403, mcp=True)

    # 2. Main lifecycle: role 403, basis, lock validations, post-lock 409, inspect, record errors, decide 合格 & stay review
    ctx = setup_working_v3('DG-005 pass')
    issue, b, s, j, spare_j, alias = ctx['issue'], ctx['b'], ctx['s'], ctx['j'], ctx['spare_j'], ctx['alias']
    for actor, via_mcp in [(b, False), (s, True), (spare_j, False), (alias, True)]:
        judge(actor, dict(issue=issue, action='basis'), expect=403, mcp=via_mcp)

    basis_rest = judge(j, dict(issue=issue, action='basis'))
    basis_mcp = judge(j, dict(issue=issue, action='basis'), mcp=True)
    assert is_sha256(basis_rest.get('basis')) and basis_rest['basis'] == basis_mcp.get('basis'), basis_rest
    assert isinstance(basis_rest.get('requirements'), list) and len(basis_rest['requirements']) >= 1, basis_rest
    basis_sha = basis_rest['basis']

    # Lock validation: 9 categories each once, system must be required, excluded needs reason, role check
    judge(j, dict(issue=issue, action='lock', basis=basis_sha, checks=make_checks()[:-1]), expect=400)
    dup_checks = make_checks()[:-1] + [make_checks()[0]]
    judge(j, dict(issue=issue, action='lock', basis=basis_sha, checks=dup_checks), expect=400, mcp=True)
    no_sys = make_checks(required=('unit',))
    judge(j, dict(issue=issue, action='lock', basis=basis_sha, checks=no_sys), expect=403)
    no_reason = make_checks()
    for item in no_reason:
        if not item['required']:
            item['reason'] = ''
            break
    judge(j, dict(issue=issue, action='lock', basis=basis_sha, checks=no_reason), expect=400, mcp=True)
    no_proc = make_checks()
    for item in no_proc:
        if item['category'] == 'system':
            item['procedure'] = ''
    judge(j, dict(issue=issue, action='lock', basis=basis_sha, checks=no_proc), expect=400)
    for actor, via_mcp in [(b, True), (s, False), (spare_j, True)]:
        judge(actor, dict(issue=issue, action='lock', basis=basis_sha, checks=make_checks()), expect=403, mcp=via_mcp)

    locked = judge(j, dict(issue=issue, action='lock', basis=basis_sha, checks=make_checks()), mcp=True)
    plan_id = locked['id']
    uuid.UUID(plan_id)

    auditor = accounts['jd_audit']
    alternates = []
    for handle, reason in [('jd_builder', 'builder_conflict'), ('jd_supervisor', 'supervisor_conflict'),
                           ('jd_spare_judge', 'judge_unassigned')]:
        alternate = new_client(accounts[handle], 'second-' + handle, issue)
        alternates.append(alternate)
        for via_mcp in (False, True):
            judge(alternate, dict(issue=issue, action='decide', plan=plan_id), expect=403, mcp=via_mcp)
        rows = call(auditor, casepath + '/journal/export', 'POST')['rows']
        denied = [row['entry'] for row in rows if row['entry']['target'] == alternate['client']['id']
                  and row['entry']['action'].endswith('.judiciary')]
        assert len(denied) == 2 and {d['action'] for d in denied} == {'rest.judiciary', 'mcp.judiciary'}
        assert all(d['name'] == handle and d['actor'] and d['outcome'].endswith(
            f'HTTP 403 decide {issue} {reason}') for d in denied), denied
        assert alternate['token'] not in json.dumps(rows)
    call(auditor, casepath + '/clients', 'POST', dict(name='audit-judge', model='test-v1',
         minutes=5, scopes=['govern'], issue=issue), 403)
    print('PASS A17 A21 delegated alias conflicts on REST and MCP identifiable by audit-only member')
    judge(j, dict(issue=issue, action='lock', basis=basis_sha, checks=make_checks()), expect=409)
    judge(j, dict(issue=issue, action='lock', basis=basis_sha, checks=make_checks()), expect=409, mcp=True)

    deliver_to_review(ctx, 'public class Target { public int Run() => 1; }', mcp=True)
    for actor, via_mcp in [(b, False), (s, True), (spare_j, False), (alias, True)]:
        judge(actor, dict(issue=issue, action='inspect', plan=plan_id), expect=403, mcp=via_mcp)

    insp = judge(j, dict(issue=issue, action='inspect', plan=plan_id))
    insp_mcp = judge(j, dict(issue=issue, action='inspect', plan=plan_id), mcp=True)
    artifact = insp.get('artifact')
    assert is_sha256(artifact) and artifact == insp_mcp.get('artifact'), insp
    assert isinstance(insp.get('files'), list) and 'src/Target.cs' in json.dumps(insp['files']), insp

    ev, dg = evidence_pair('system trial ok')
    base_rec = dict(
        issue=issue, action='record', plan=plan_id, artifact=artifact, category='system',
        environment='win-local', observation='応答200を確認', counterexample='入力0と境界値で失敗なし', outcome='pass',
        evidence=ev, digest=dg,
    )
    for alternate in alternates:
        for transport in (False, True):
            for args in (dict(issue=issue, action='basis'),
                         dict(issue=issue, action='lock', basis=basis_sha, checks=make_checks()),
                         dict(issue=issue, action='inspect', plan=plan_id),
                         dict(base_rec, trial=str(uuid.uuid4()))):
                judge(alternate, args, expect=403, mcp=transport)
    print('PASS A17 alternate clients denied basis, lock, inspect and record via REST and MCP')
    judge(b, dict(base_rec, trial=str(uuid.uuid4())), expect=403)
    judge(spare_j, dict(base_rec, trial=str(uuid.uuid4())), expect=403, mcp=True)
    judge(j, dict(base_rec, trial=str(uuid.uuid4()), evidence='***not-base64***'), expect=400)
    judge(j, dict(base_rec, trial=str(uuid.uuid4()), digest=hashlib.sha256(b'tampered').hexdigest()), expect=400, mcp=True)

    judge(j, dict(base_rec, trial=str(uuid.uuid4()), counterexample=''), expect=400)
    t1 = str(uuid.uuid4())
    judge(j, dict(base_rec, trial=t1))
    judge(j, dict(base_rec, trial=t1), expect=409, mcp=True)

    ev2, dg2 = evidence_pair('unit trial ok')
    judge(j, dict(base_rec, category='unit', trial=str(uuid.uuid4()), evidence=ev2, digest=dg2), mcp=True)

    for actor, via_mcp in [(b, True), (s, False), (spare_j, True)]:
        judge(actor, dict(issue=issue, action='decide', plan=plan_id), expect=403, mcp=via_mcp)
    verdict = judge(j, dict(issue=issue, action='decide', plan=plan_id), mcp=True)
    assert verdict.get('status') == '合格', verdict
    assert call(owner, ctx['path'])['item']['state'] == 'review'

    # 3. Missing required evidence -> 判定不能
    inc = setup_working_v3('DG-005 inconclusive')
    b_inc = judge(inc['j'], dict(issue=inc['issue'], action='basis'))['basis']
    p_inc = judge(inc['j'], dict(issue=inc['issue'], action='lock', basis=b_inc, checks=make_checks()))['id']
    deliver_to_review(inc, 'public class Partial {}')
    art_inc = judge(inc['j'], dict(issue=inc['issue'], action='inspect', plan=p_inc), mcp=True)['artifact']
    judge(inc['j'], dict(
        issue=inc['issue'], action='record', plan=p_inc, artifact=art_inc, category='system',
        trial=str(uuid.uuid4()), environment='win-local', observation='systemのみ完了',
        counterexample='入力0と境界値で失敗なし', outcome='pass', evidence=ev, digest=dg,
    ))
    assert judge(inc['j'], dict(issue=inc['issue'], action='decide', plan=p_inc))['status'] == '判定不能'

    # 4. Different/stale artifact 409 (別artifact409) & failing check -> 不合格
    fl = setup_working_v3('DG-005 fail')
    b_fl = judge(fl['j'], dict(issue=fl['issue'], action='basis'), mcp=True)['basis']
    p_fl = judge(fl['j'], dict(issue=fl['issue'], action='lock', basis=b_fl, checks=make_checks()))['id']
    deliver_to_review(fl, 'public class BuggyV1 {}')
    stale_art = judge(fl['j'], dict(issue=fl['issue'], action='inspect', plan=p_fl))['artifact']
    assert govern(fl['j'], fl['issue'], 'return', issue_rev(fl['path'], 4), mcp=True) == 200
    deliver_to_review(fl, 'public class BuggyV2 {}')
    cur_art = judge(fl['j'], dict(issue=fl['issue'], action='inspect', plan=p_fl))['artifact']
    assert cur_art != stale_art

    judge(fl['j'], dict(
        issue=fl['issue'], action='record', plan=p_fl, artifact=stale_art, category='system',
        trial=str(uuid.uuid4()), environment='win-local', observation='旧成果物',
        counterexample='入力0と境界値で失敗なし', outcome='pass', evidence=ev, digest=dg,
    ), expect=409)
    judge(fl['j'], dict(
        issue=fl['issue'], action='record', plan=p_fl, artifact=artifact, category='system',
        trial=str(uuid.uuid4()), environment='win-local', observation='他課題成果物',
        counterexample='入力0と境界値で失敗なし', outcome='pass', evidence=ev, digest=dg,
    ), expect=409, mcp=True)

    judge(fl['j'], dict(
        issue=fl['issue'], action='record', plan=p_fl, artifact=cur_art, category='system',
        trial=str(uuid.uuid4()), environment='win-local', observation='system合格',
        counterexample='入力0と境界値で失敗なし', outcome='pass', evidence=ev, digest=dg,
    ))
    ev_fail, dg_fail = evidence_pair('unit assertion failed')
    old_failure = judge(fl['j'], dict(
        issue=fl['issue'], action='record', plan=p_fl, artifact=cur_art, category='unit',
        trial=str(uuid.uuid4()), environment='win-local', observation='境界値で失敗',
        counterexample='入力0で例外', outcome='fail', evidence=ev_fail, digest=dg_fail,
    ), mcp=True)
    assert judge(fl['j'], dict(issue=fl['issue'], action='decide', plan=p_fl), mcp=True)['status'] == '不合格'

    improvements=fl['path']+'/improvements'
    request=call(owner,improvements)['items'][0]
    assert request['kind']=='fix' and request['failed']==['unit']
    resolve=improvements+'/'+request['id']+'/resolve'
    call(owner,resolve,'POST',dict(finding=request['finding'],reason='旧版'),409)
    assert govern(fl['j'],fl['issue'],'return',issue_rev(fl['path'],6))==200
    deliver_to_review(fl,'public class FixedV3 {}')
    replaced=judge(fl['j'],dict(issue=fl['issue'],action='inspect',plan=p_fl))['artifact']
    assert replaced!=cur_art
    assert judge(fl['j'],dict(issue=fl['issue'],action='decide',plan=p_fl))['status']=='判定不能'
    for cat in ['system','unit']:
        payload,digest=evidence_pair('fixed '+cat)
        judge(fl['j'],dict(issue=fl['issue'],action='record',plan=p_fl,artifact=replaced,
              category=cat,trial=str(uuid.uuid4()),environment='win-local',observation='入力0で正常終了',
              counterexample='境界値で再試験',outcome='pass',evidence=payload,digest=digest))
    verified=judge(fl['j'],dict(issue=fl['issue'],action='decide',plan=p_fl))
    assert verified['status']=='合格'
    call(owner,resolve,'POST',dict(finding=verified['id'],reason='新版で検証済み'))
    assert call(owner,improvements)['current']['eligible']
    stats=call(owner,casepath+'/dashboard')
    assert stats['returns']==2 and stats['rework']==2
    history=call(owner,fl['path']+'/findings')['items']
    assert [r['status'] for r in history]==['合格','判定不能','不合格']
    assert set(history[0]['trials']).isdisjoint(history[2]['trials'])
    assert len(history[2]['trials'])==2
    call(council[1],fl['mandate'],'PUT',dict(fl['proposal'],revision=1,body='修正後に要件変更'))
    approve_bill(fl['mandate'],2)
    invalid=call(owner,improvements)['current']
    assert not invalid['eligible'] and invalid['status']=='再審議'
    preview=call(owner,casepath+'/pmo/completions')
    revised=next(x for x in preview['items'] if x['issue']==fl['issue'])
    assert revised['status']=='再審議' and not revised['candidate']
    assert old_failure['trial'] in history[2]['trials']
    old_trace = call(owner, casepath + '/trace/trial/' + old_failure['trial'] + '?direction=out&depth=1')
    evidence, = [n for n in old_trace['nodes'] if n['type'] == 'evidence']
    assert evidence['id'] == old_failure['file'] and evidence['availability'] == 'available'
    assert evidence['version'] == old_failure['hash']
    assert any(n['type'] == 'verdict' and n['id'] == history[2]['id'] for n in old_trace['nodes'])
    assert not any(e['to']['type'] == 'release' for f in history for e in
                   call(owner, casepath + '/trace/verdict/' + f['id'] + '?direction=out&depth=1')['links'])
    print('PASS A20 original sealed failure verified after amendment without release links')
    kinds=[e['kind'] for e in call(owner,fl['path']+'/timeline')['items']]
    assert {'finding','order','submitted','improvement','resolved'} <= set(kinds),kinds
    print('PASS G07 failed, returned, fixed, independently verified, resolved and invalidated after amendment')

    # 5. Approved requirement revised after lock -> 再審議
    rd = setup_working_v3('DG-005 redeliberate')
    b_rd = judge(rd['j'], dict(issue=rd['issue'], action='basis'))['basis']
    p_rd = judge(rd['j'], dict(issue=rd['issue'], action='lock', basis=b_rd, checks=make_checks(required=('system',))))['id']
    deliver_to_review(rd, 'public class RevisedReq {}')
    art_rd = judge(rd['j'], dict(issue=rd['issue'], action='inspect', plan=p_rd))['artifact']
    judge(rd['j'], dict(
        issue=rd['issue'], action='record', plan=p_rd, artifact=art_rd, category='system',
        trial=str(uuid.uuid4()), environment='win-local', observation='旧要件では合格',
        counterexample='入力0と境界値で失敗なし', outcome='pass', evidence=ev, digest=dg,
    ))
    call(council[1], rd['mandate'], 'PUT', dict(rd['proposal'], revision=1, body='承認要件を改版'))
    approve_bill(rd['mandate'], 2)
    assert judge(rd['j'], dict(issue=rd['issue'], action='decide', plan=p_rd))['status'] == '再審議'

    charter=casepath+'/constitution'
    initial=call(owner,charter)
    assert not initial['document']['autoComplete']
    amendment=dict(revision=0,principles='正式合格のみ',reason='PMO検証',quorum=2,requiredYes=1,
                   separateAuthor=False,policyRevision=initial['policy']['revision'],
                   mandatory=initial['policy']['mandatory'],autoComplete=True)
    call(auditor,charter,'PUT',amendment,403)
    call(owner,charter,'PUT',amendment)
    before=call(owner,ctx['path'])['item']
    assert before['state']=='review'
    decision_args=dict(issue=ctx['issue'],action='decide',plan=plan_id)
    final=judge(ctx['j'],decision_args)
    done=call(owner,ctx['path'])['item']
    assert final['status']=='合格' and done['state']=='done' and done['resolution']=='verified',done
    assert done['revision']==before['revision']+1 and done['fields']['remainingHours']==0
    assert call(owner,ctx['path']+'/improvements')['current']['eligible']
    judge(ctx['j'],decision_args,expect=409,mcp=True)
    assert call(owner,ctx['path'])['item']==done

    judge(inc['j'],dict(issue=inc['issue'],action='record',plan=p_inc,artifact=art_inc,category='unit',
          trial=str(uuid.uuid4()),environment='win-local',observation='不足分',counterexample='境界値',
          outcome='pass',evidence=ev2,digest=dg2))
    fixed=judge(inc['j'],dict(issue=inc['issue'],action='decide',plan=p_inc))
    assert fixed['status']=='合格' and call(owner,inc['path'])['item']['state']=='review'
    missing=inc['path']+'/improvements'
    pending=call(owner,missing)['items'][0]
    call(owner,missing+'/'+pending['id']+'/resolve','POST',dict(reason='補完',finding=fixed['id']))
    assert call(owner,inc['path'])['item']['state']=='done'
    assert call(owner,missing)['current']['eligible']
    print('PASS PMO opt-in, automatic completion, unresolved supplement, resolution and replay denial')

    def transition(target, action, revision):
        call(owner,casepath+'/issues/'+target+'/transition','POST',
             dict(action=action,revision=revision,reason='依存先の確認'))
    dependencies=[call(owner,casepath+'/issues','POST',dict(fields=dict(title='依存先'+i)))['id'] for i in 'AB']
    for target in dependencies:
        transition(target,'unneeded',1)
    def pending_dependency(label):
        work_item=setup_working_v3(label, dependencies)
        def check(action,**fields):
            return judge(work_item['j'],dict(issue=work_item['issue'],action=action,**fields))
        plan=check('lock',basis=check('basis')['basis'],checks=make_checks(required=('system',)))['id']
        deliver_to_review(work_item,'public class Dependent {}')
        artifact=check('inspect',plan=plan)['artifact']
        check('record',plan=plan,artifact=artifact,category='system',trial=str(uuid.uuid4()),
              environment='win-local',observation='合成試験',counterexample='境界値',
              outcome='pass',evidence=ev,digest=dg)
        return work_item,lambda:check('decide',plan=plan)
    waiting,decide_waiting=pending_dependency('依存先の再開')
    stale,decide_stale=pending_dependency('待機中の改版')
    first,second=dependencies
    for target in dependencies:
        transition(target,'reopen',2)
    held=decide_waiting()
    assert held['status']=='合格' and decide_stale()['status']=='合格'
    call(council[1],stale['mandate'],'PUT',dict(stale['proposal'],revision=1,body='待機中の変更'))
    approve_bill(stale['mandate'],2)
    transition(first,'unneeded',3)
    assert call(owner,waiting['path'])['item']['state']=='review'
    compose('restart','web')
    compose('up','--wait','--no-recreate','web')
    transition(first,'reopen',4)
    transition(second,'unneeded',3)
    assert call(owner,waiting['path'])['item']['state']=='review'
    transition(first,'unneeded',5)
    assert call(owner,waiting['path'])['item']['state']=='done', 'last dependency did not resume PMO'
    assert call(owner,stale['path'])['item']['state']=='review'
    assert call(owner,stale['path']+'/improvements')['current']['status']=='再審議'
    assert [v['id'] for v in call(owner,waiting['path']+'/findings')['items']]==[held['id']]
    print('PASS PMO rechecks all dependencies, reopens and revised mandates after restart without a second verdict')

    revision = call(owner, casepath + '/members')['revision']
    call(owner, casepath + '/members/jd_judge', 'PUT', dict(roles=['read'], sensitive=[], revision=revision), 204)
    for transport in (False, True):
        judge(ctx['j'], dict(issue=ctx['issue'], action='decide', plan=plan_id), expect=401, mcp=transport)
    print('PASS A21 former judge token rejected via REST and MCP after role loss')
    export = call(auditor, casepath + '/journal/export', 'POST')
    entries = [r['entry'] for r in reversed(export['rows'])]
    completed=[e for e in entries if e['action']=='pmo.complete']
    assert len(completed)==3 and all(e.get('actor') is None and e['name']=='system' for e in completed)
    assert any(e['target']==waiting['issue'] and held['id'] in e['outcome'] and
               'dependency='+first in e['outcome'] for e in completed)
    waits=[e['outcome'].split('dependency=')[-1] for e in entries
           if e['target']==waiting['issue'] and e['action']=='pmo.wait']
    assert waits==[first,second,first],waits
    receipt,=[e for e in completed if e['target']==ctx['issue']]
    assert receipt['outcome']==f"v{done['revision']} finding={final['id']} charter=1 flow=0"
    print('PASS PMO audit tracks waiting dependencies, system actor, verdict, issue, charter and flow revisions')
    assert any(e['target']==ctx['issue'] and final['id'] in e['outcome'] for e in completed)
    assert not any(e['action'] == 'trace.release' for e in entries)
    decision, = [e for e in entries if e['action'] == 'court.decide' and e['target'] == verdict['id']]
    assert decision['outcome'].startswith(plan_id + ' 合格 ')
    assignments = [e for e in entries if e['action'] == 'governance.assign' and e['target'] == ctx['issue']]
    assert any('owner=' + decision['actor'] + ' session=' + ctx['j']['client']['id'] in e['outcome']
               and e['sequence'] < decision['sequence'] for e in assignments)
    changes = [g for g in reversed(export['grants']) if g['record']['target'] == decision['actor']]
    assert [g['record']['grant']['roles'] for g in changes] == [['approve'], ['approve'], ['read']]
    events = [e for e in entries if e['target'] == decision['actor'] and e['action'].startswith('member.')]
    assert [e['outcome'] for e in events] == ['v' + str(g['revision']) for g in changes]
    assert events[1]['sequence'] < decision['sequence'] < events[2]['sequence']
    assert any(f['id'] == verdict['id'] for f in call(auditor, ctx['path'] + '/findings')['items'])
    call(auditor, casepath + '/members/jd_judge', 'PUT', dict(roles=['approve'], sensitive=[], revision=revision + 1), 403)
    print('PASS A21 auditor links judge grant, assignment, decision and later role loss without write access')
    print('PASS G04/G05 judiciary REST/MCP, basis, lock, inspect, record, decide, permissions, and failure modes')
    switch=casepath+'/automation'
    change=dict(action='stop',revision=0)
    call(auditor,switch,'POST',change,403)
    call(owner,switch,'POST',change)
    paused=call(owner,casepath+'/pmo/completions')['items']
    assert paused and all(not x['candidate'] and x['reason']=='automation_stopped' for x in paused)
    call(owner,switch,'POST',dict(action='resume',revision=1))
    audit=call(auditor,casepath+'/journal/export','POST')['rows']
    actions=[r['entry'] for r in audit if r['entry']['action'].startswith('automation.')]
    assert [e['action'] for e in sorted(actions,key=lambda e:e['sequence'])]==['automation.stop','automation.resume']
    assert actions[0]['actor'] and actions[0]['actor']==actions[1]['actor']
    print('PASS emergency stop excludes PMO candidates and preserves independent audit of stop and resume')
    from audit_decision import reconstruct
    request = urllib.request.Request(
        f'https://127.0.0.1:{port}/api/projects{casepath}/journal/export',
        headers={'Authorization': 'Bearer ' + auditor}, method='POST')
    with urllib.request.urlopen(request, timeout=10, context=tls) as response:
        raw = response.read()
    digest = hashlib.sha256(raw).hexdigest()
    restored = [reconstruct(raw, digest, casepath[1:], e['target'])
                for e in entries if e['action']=='court.decide']
    assert {r['status'] for r in restored} == {'合格','不合格','判定不能','再審議'}
    result, = [r for r in restored if r['finding'] == verdict['id']]
    assert result['issue'] == ctx['issue'] and result['revision'] == before['revision']
    assert result['artifact'] == verdict['artifact'] and result['plan'] == plan_id
    assert result['session'] == ctx['j']['client']['id'] and result['judge'] == decision['actor']
    assert [e['action'] for e in result['timeline']][-2:] == ['automation.stop','automation.resume']
    assert 'client.revoke' in [e['action'] for e in result['timeline']]
    damaged = raw.replace(b'court.decide', b'court.change')
    for content, fingerprint, project, target in [
            (raw, '0'*64, casepath[1:], verdict['id']),
            (raw, digest, str(uuid.uuid4()), verdict['id']),
            (raw, digest, casepath[1:], str(uuid.uuid4())),
            (damaged, hashlib.sha256(damaged).hexdigest(), casepath[1:], verdict['id'])]:
        try:
            reconstruct(content, fingerprint, project, target)
        except ValueError:
            continue
        raise AssertionError('Invalid audit evidence accepted')
    print('PASS offline reconstruction of',len(restored),'decisions, four statuses, revocation and stop history')
    return raw, restored
