"""Run only the installed, fixed acceptance suites. Never interpret ticket text."""
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess as sp
import sys
import tempfile
import time
import uuid
from justice_env import child_env

MODEL = 'gpt-6.2-sol'
CATALOG_PATH = Path(__file__).resolve().parent
CATALOG_PATH = (CATALOG_PATH.parent if CATALOG_PATH.name == 'ops' else CATALOG_PATH / 'suite') / 'src/ReviewCatalog.json'


def read_catalog(raw):
    def unique(pairs):
        if len(pairs) != len(dict(pairs)):
            raise ValueError('Duplicate catalog field')
        return dict(pairs)

    def text(value, maximum):
        return (isinstance(value, str) and value and value == value.strip()
                and len(value.encode('utf-16-le')) <= 2 * maximum
                and not any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value))

    if not 0 < len(raw) <= 524288:
        raise ValueError('Invalid review catalog size')
    doc = json.loads(raw.decode('utf8'), object_pairs_hook=unique)
    if (not isinstance(doc, dict) or set(doc) != {'schema', 'items'} or type(doc['schema']) is not int
            or doc['schema'] != 1 or not isinstance(doc['items'], list) or not 0 < len(doc['items']) <= 4096):
        raise ValueError('Invalid review catalog')
    result = {}
    for row in doc['items']:
        if not isinstance(row, dict) or set(row) != {'number', 'mode', 'scope', 'checks'}:
            raise ValueError('Invalid review definition')
        n, mode, checks = row['number'], row['mode'], row['checks']
        if (type(n) is not int or not 0 < n <= 2147483647 or n in result
                or mode not in ('offline', 'integration', 'project', 'development')
                or not text(row['scope'], 512) or not isinstance(checks, list) or not 0 < len(checks) <= 64):
            raise ValueError('Invalid review number or scope')
        keys, labels = set(), set()
        for i, check in enumerate(checks, 1):
            if not isinstance(check, dict) or set(check) != {'key', 'label'}:
                raise ValueError('Invalid review check')
            key, label = check['key'], check['label']
            if (not text(key, 128) or not text(label, 500) or key == 'assessment' or key.startswith('unmapped')
                    or key in keys or label in labels or mode == 'development' and key != f'#{n} check{i}'):
                raise ValueError('Invalid or duplicate review criterion')
            keys.add(key)
            labels.add(label)
        if (mode == 'offline') != (n in (1, 2, 3)) or (mode == 'offline' and keys != {'offline'}):
            raise ValueError('Invalid offline suite')
        result[n] = row
    return result


# Product workers have an isolated suite and never load the self-development definitions.
def load_catalog():
    if not CATALOG_PATH.exists() and (CATALOG_PATH.parents[1] / 'checks.json').is_file():
        return {}, None
    raw = CATALOG_PATH.read_bytes()
    return read_catalog(raw), hashlib.sha256(raw).hexdigest()


CATALOG, CATALOG_DIGEST = load_catalog()
PROJECT_REVIEWS = tuple(n for n, row in CATALOG.items() if row['mode'] in ('project', 'development'))
SUITES = {n: (row['scope'], [] if row['mode'] == 'offline' else [c['key'] for c in row['checks']])
          for n, row in CATALOG.items()}


def fingerprint(root):
    h = hashlib.sha256()
    for p in sorted(root.rglob('*')):
        if p.is_file() and '__pycache__' not in p.parts:
            h.update(p.relative_to(root).as_posix().encode()+b'\0'+hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def run(args, cwd, seconds, env, data=None, active=lambda: True, capture=None):
    with (capture.open('a+b') if capture else tempfile.TemporaryFile()) as output:
        proc = sp.Popen(args, cwd=cwd, env=env, stdin=sp.PIPE if data else sp.DEVNULL,
                        stdout=output, stderr=sp.STDOUT, creationflags=sp.CREATE_NO_WINDOW)
        try:
            if data:
                proc.stdin.write(data)
                proc.stdin.close()
            until = time.monotonic()+seconds
            while proc.poll() is None:
                try:
                    proc.wait(timeout=15)
                except sp.TimeoutExpired:
                    if time.monotonic() >= until or not active():
                        raise TimeoutError()
        finally:
            if proc.poll() is None:
                sp.run(['taskkill.exe','/T','/F','/PID',str(proc.pid)],env=child_env(),capture_output=True,timeout=15)
                proc.wait(timeout=10)
        output.seek(0)
        return proc.returncode, output.read().decode('utf-8','replace')


def codex(scope, facts, active):
    exe=next((Path(os.environ['APPDATA'])/'npm/node_modules/@openai/codex').rglob('codex.exe'))
    schema=dict(type='object',additionalProperties=False,required=['outcome','summary'],
                properties=dict(outcome=dict(type='string',enum=['pass','fail','inconclusive']),
                                summary=dict(type='string')))
    prompt=('独立した要件適合チェック。与えた合成データによるテストの観測結果だけを評価し、IPAの基本情報技術者試験シラバスの用語（回帰テスト、受入れテストなど）を用い、日本語で根拠と限界を300字以内で報告。'
            'ツールを使わず、実運用・本番の合格を主張しない。検査未完了、証明不足ならinconclusive。'
            '観測した要件違反だけfail。全必須条件を確認できた範囲のみpass。対象と証拠\n'+scope+'\n'+facts)
    env=child_env()
    with tempfile.TemporaryDirectory() as folder:
        d=Path(folder)
        (d/'format.json').write_text(json.dumps(schema))
        args=[str(exe),'exec','--ignore-user-config','--ephemeral','--skip-git-repo-check',
              '--sandbox','read-only','--disable','shell_tool','--disable','apps','--disable','plugins',
              '-c','web_search="disabled"','-c','model_reasoning_effort="low"','-m',MODEL,
              '--output-schema',str(d/'format.json'),'-o',str(d/'result.json'),'-']
        code,log=run(args,d,150,env,prompt.encode(),active)
        if code:
            raise RuntimeError('Codex unavailable')
        answer=json.loads((d/'result.json').read_text(encoding='utf8'))
        if answer['outcome'] not in ('pass','fail','inconclusive') or not answer['summary'].strip():
            raise ValueError()
        return answer


def preflight(env,number,partial,active):
    checks=[['version','--format','{{.Server.Os}}']]
    if number in (4,7,11,66,88,95,97,98,121,137):
        checks.append(['image','inspect','python:3.12-slim-bookworm','--format','{{.Os}}'])
    if number in (4,98):
        checks.append(['image','inspect','nginx:stable-alpine','--format','{{.Os}}'])
    for args in checks:
        for delay in (0,2,5):
            time.sleep(delay)
            if not active():
                raise InterruptedError()
            try:
                proc=sp.run(['docker',*args],env=env,capture_output=True,timeout=12,
                            creationflags=sp.CREATE_NO_WINDOW)
                if proc.returncode==0 and proc.stdout.strip()==b'linux':
                    break
                reason=f'exit={proc.returncode}'
            except sp.TimeoutExpired:
                reason='timeout'
            with partial.open('ab') as log:
                log.write(('preflight '+str(args)+' '+reason+'\n').encode())
        else:
            raise ConnectionError('Docker preflight')


def save_proof(evidence,log):
    proof=hashlib.sha256(log).hexdigest()
    dest=evidence/(proof+'.log')
    if not dest.exists():
        dest.write_bytes(log)
    if hashlib.sha256(dest.read_bytes()).hexdigest()!=proof:
        raise OSError('evidence verification failed')
    return proof


def evaluate(root, expected, number, active, request_id=None, findings=None, captures=None):
    evidence=root.parent/'evidence'
    evidence.mkdir(exist_ok=True)
    partial=evidence/(str(uuid.UUID(request_id) if request_id else uuid.uuid4())+'.partial')
    partial.write_text(f'review={number} suite={expected} request={partial.stem}\n',encoding='ascii')
    try:
        return evaluate_scope(root,expected,number,active,partial,findings,captures)
    except Exception as exc:
        with partial.open('ab') as output:
            output.write(('\ninterrupted: '+type(exc).__name__+'\n').encode())
        proof=save_proof(evidence,partial.read_bytes())
        return 'inconclusive',expected,f'検証中断（{type(exc).__name__}）。検証ログ SHA-256 {proof}'


def offline_results(root, code, log):
    required=(root/'experiments/governance/required-tests.txt').read_text(encoding='utf-8').splitlines()
    cases=re.findall(r'^test_\w+ \(((?:test_independent|test_boundary)\.\w+\.test_\w+)\) \.\.\. ok\s*$',log,re.M)
    independent=sum(name.startswith('test_independent.') for name in required)
    boundary=sum(name.startswith('test_boundary.') for name in required)
    complete=(code==0 and (independent,boundary)==(26,4) and len(set(required))==len(required)
              and sorted(cases)==sorted(required) and re.search(r'\nRan 30 tests in [\d.]+s\s+OK\s*\Z',log) is not None)
    facts='DG-001 独立テスト26件成功、実装側の入力検証の回帰テスト4件成功' if complete else 'DG-001 テスト未完了'
    return complete,facts,'\n'.join(cases)


def integration_summary(count, hits):
    return f'Docker統合テスト PASS {count}行。確認項目 '+', '.join(hits)


def terminology_observations(passes, markers):
    shared = {
        'PASS charter screen: adoption, amendment, mobile read-only history and escaped text',
        'PASS charter permissions: writer isolation, concurrent edits, protected tests and projects',
        'PASS charter rules: quorum, votes, separation, pinned revision and restart',
    }
    end='PASS review scope 93'
    details=[]
    common=checks=unknown=0
    for line in passes:
        if any(line.startswith('PASS '+key+': ') for key in markers):
            checks+=1
        elif line in shared:
            common+=1
        elif line!=end:
            # Unclassified console output may include local identifiers.
            unknown+=1
            line='PASS 未分類（内容非送信）'
        details.append(line[:195])
    facts=(integration_summary(len(details), markers)+f'。必須{len(markers)}項目の成功記録{checks}行、'
           f'共通テスト{common}行、終了記録{passes.count(end)}行、未分類{unknown}行')
    return facts, '\n'.join(details)


def pull_observations(passes,markers):
    checks=[]
    common=[]
    end='PASS review scope 88'
    for line in passes:
        if any(line.startswith('PASS '+m) for m in markers):
            checks.append(line[:195])
        elif re.fullmatch(r'PASS A11 [0-9a-f-]{36} zero automatic posts, one approved, one ambiguous without retry',line):
            common.append('PASS A11 '+line.split(' ',3)[3])
        elif line=='PASS GitHub import, permissions, external ID, MCP, links, failures, posting controls and restart':
            common.append(line)
    ends=passes.count(end)
    extra=len(passes)-len(checks)-len(common)-ends
    # Only fixed test output may cross the model boundary.
    detail=checks+common+['PASS 未分類（内容非送信）']*extra+[end]*ends
    facts=(f'Docker統合テスト PASS {len(detail)}行。内訳は #88 専用テスト{len(checks)}行'
           f'（必須{len(markers)}項目）、共通テスト{len(common)}行、終了記録{ends}行、未分類{extra}行')
    return facts,'\n'.join(detail)


def cleanup_review(root,env,number):
    project='dgtest'+uuid.UUID(env['DG_TEST_UUID']).hex
    def docker(*args,check=True):
        return sp.run(['docker',*args],cwd=root,env=env,capture_output=True,
                      timeout=80,creationflags=sp.CREATE_NO_WINDOW,check=check)

    try:
        if 'DG_REVIEW_LABEL' in env:
            # The proxy, work container and archive are outside Compose.
            label='label='+env['DG_REVIEW_LABEL']
            for resource in ('container','volume'):
                query=(resource,'ls','-q','--filter',label)
                if resource=='container':
                    query+=('-a','--no-trunc')
                for ident in docker(*query).stdout.decode('ascii').split():
                    if not re.fullmatch('[a-f0-9]{64}',ident):
                        raise RuntimeError('Unexpected review resource')
                    docker(resource,'rm',*(['-f'] if resource=='container' else []),ident,check=False)
                if docker(*query).stdout.strip():
                    raise RuntimeError('Review resource still present')
    finally:
        try:
            if number in (4,98):
                docker('compose','-p',project+'restore','down','-v')
        finally:
            cleanup=['compose','-p',project]
            if 'DG_PULL_FIXTURE' in env:
                override=Path(env['DG_PULL_FIXTURE'])/'mock.yaml'
                if override.is_file():
                    cleanup.extend(['-f','compose.yaml','-f',str(override)])
            docker(*cleanup,'down','-v','--rmi','local',check=number in (4,88,95,97,98,99,*PROJECT_REVIEWS))


def evaluate_scope(root, expected, number, active, partial, findings=None, captures=None):
    digest=fingerprint(root)
    if digest!=expected:
        proof=save_proof(partial.parent,partial.read_bytes()+b'fingerprint mismatch')
        return 'inconclusive',digest,'固定した検証環境が変更されたため実行を停止しました。検証ログ SHA-256 '+proof
    scope,markers=SUITES.get(number,('対応する専用テストなし。汎用の回帰テストのみ。証明不足。',[]))
    offline=number in (1,2,3)
    python=Path(sys.executable).with_name('python.exe')
    tests=['ops/justice_scope.py',str(number)] if number in SUITES else ['ops/verify.py']
    if CATALOG.get(number, {}).get('mode') == 'development':
        tests=['ops/development_review_test.py',str(number)]
    if number==96:
        tests=['ops/justice_env_test.py','--scope']
    if number in (69,70):
        tests=['ops/wordmark_test.py' if number==69 else 'ops/issue_agents_test.py','--scope']
    if number==76:
        tests=['ops/issue_flow_test.py','--scope']
    if number==88:
        tests=['ops/github_test.py','--scope']
    if number==89:
        tests=['ops/markdown_test.py','--scope','--comments']
    if number==87:
        tests=['ops/issue_agents_test.py','--scope','--shortcuts']
    if number==86:
        tests=['ops/issue_agents_test.py','--scope','--notice']
    if number==92:
        tests=['ops/issue_agents_test.py','--scope','--display']
    if number==91:
        tests=['ops/issue_agents_test.py','--scope','--member-history']
    if number==90:
        tests=['ops/issue_agents_test.py','--scope','--project-name','--logo']
    if number==85:
        tests=['ops/issue_agents_test.py','--scope','--project-name']
    if number==84:
        tests=['ops/ux_test.py','--workspace','--scope']
    if number==93:
        tests=['ops/issue_agents_test.py','--scope','--charter','--terms']
    if number==83:
        tests=['ops/issue_agents_test.py','--scope','--charter']
    if number==82:
        tests=['ops/issue_flow_test.py','--scope','--titles']
    if number==81:
        tests=['ops/issue_flow_test.py','--scope','--flex']
    if number==80:
        tests=['ops/issue_flow_test.py','--scope','--listing']
    if number==79:
        tests=['ops/wordmark_test.py','--scope','--choices']
    if number==78:
        tests=['ops/issue_agents_test.py','--scope','--invite']
    if number==77:
        tests=['ops/issue_agents_test.py','--scope','--permissions']
    if number==75:
        tests=['ops/wordmark_test.py','--scope','--timeline']
    if number==74:
        tests=['ops/markdown_test.py','--scope','--navigation']
    if number==73:
        tests=['ops/markdown_test.py','--scope']
    if number==72:
        tests=['ops/wordmark_test.py','--scope','--routes']
    if number==71:
        tests=['ops/timeline_test.py','--scope']
    if number==68:
        tests=['ops/justice_test.py','--ui','--scope']
    if number==99:
        tests=['ops/justice_test.py','--acceptance','--scope']
    args=[str(python),'-u','-B','-X','utf8']+(
        ['-m','unittest','discover','-s','experiments/governance','-v'] if offline else tests)
    env=dict(child_env(),DG_WORK_UI='1',PYTHONDONTWRITEBYTECODE='1',PYTHONNOUSERSITE='1')
    env['DOCKER_CONTEXT']='desktop-linux'
    # A killed test process cannot clean up its own isolated Compose project.
    env['DG_TEST_UUID']=uuid.uuid4().hex
    workspace=tempfile.TemporaryDirectory() if number in (4,88,95,96,97,98,121,137) else None
    if number in (88,137):
        env['DG_PULL_FIXTURE']=workspace.name
    elif workspace:
        env.update(TEMP=workspace.name,TMP=workspace.name)
        if number!=96:
            env['DG_REVIEW_LABEL']='io.demiglace.review='+env['DG_TEST_UUID']
    try:
        if not offline and number!=96:
            preflight(env,number,partial,active)
        # Capture files belong only to this fixed suite. They must never enter stdout or the model prompt.
        with tempfile.TemporaryDirectory() as scratch:
            dest=Path(scratch)/'captures.json'
            if captures is not None and number in PROJECT_REVIEWS:
                env['DG_CAPTURE_OUTPUT']=str(dest)
            code,log=run(args,root,850,env,active=active,capture=partial)
            if captures is not None and dest.exists():
                if dest.is_symlink() or dest.stat().st_size>540000:
                    raise ValueError('Invalid capture file')
                items=json.loads(dest.read_bytes())
                if (not isinstance(items,list) or not 1<=len(items)<=12 or
                    len({item['key'] for item in items})!=len(items) or
                    any(item['key'] not in markers for item in items)):
                    raise ValueError('Unmapped captures')
                captures.extend(items)
    finally:
        try:
            if not offline and number!=96:
                cleanup_review(root,env,number)
        finally:
            if workspace:
                workspace.cleanup()
    if not active():
        raise InterruptedError()
    passes=[line for line in log.splitlines() if line.startswith('PASS ')]
    if offline:
        complete,facts,detail=offline_results(root,code,log)
    else:
        hits=[m for m in markers if any(line.startswith('PASS '+m) for line in passes)]
        complete=bool(markers) and code==0 and hits==markers and f'PASS review scope {number}' in passes
        if 66<=number<=99 or number in PROJECT_REVIEWS:
            complete=complete and all(sum(line.startswith('PASS '+m) for line in passes)==1 for m in markers)
        if number==88:
            complete=complete and passes.count('PASS review scope 88')==1
            facts,detail=pull_observations(passes,markers)
        elif number==93:
            complete=complete and passes.count('PASS review scope 93')==1 and passes[-1]=='PASS review scope 93'
            complete=complete and all(any(line.startswith('PASS '+m+': ') for line in passes) for m in markers)
            facts,detail=terminology_observations(passes,markers)
        elif 95<=number<=99 or number in PROJECT_REVIEWS:
            end=f'PASS review scope {number}'
            complete=complete and passes.count(end)==1 and passes[-1]==end
            endings=passes.count(end)
            if number in PROJECT_REVIEWS:
                # Nested suites also report unrelated successes. Only exact, scoped observations may reach the model.
                observations=[line for line in passes if line.startswith('PASS #')]
                passes=[line for line in observations if line[5:].partition(': ')[0] in markers
                        and line.partition(': ')[2].strip() and len(line)<=195]
                complete=complete and len(passes)==len(observations)==len(markers)
                evidence=passes
            else:
                evidence=[line[:195] for line in passes if any(line.startswith('PASS '+m) for m in markers)]
            facts=f'専用の必須検査{len(markers)}項目。該当する成功記録{len(evidence)}行。終了記録{endings}行'
            detail='\n'.join(evidence+[end]*endings)
        else:
            facts=integration_summary(len(passes),hits)
            detail='\n'.join(line[:195] for line in passes if any(line.startswith('PASS '+m) for m in hits))
            if 66<=number<=94:
                detail+='\n'+f'PASS review scope {number}' if complete else '\n検査の欠落・重複または異常終了'
    complete=complete and fingerprint(root)==digest
    facts+=f'。終了コード {code}。必須検査充足={complete}'
    proof=save_proof(partial.parent,partial.read_bytes())
    # Keep the test output until the runner durably records the response.
    try:
        answer=codex(scope,facts+'\n'+detail,active)
        outcome=answer['outcome'] if complete else 'inconclusive'
        summary=answer['summary'][:1100]
    except (RuntimeError,ValueError,OSError,KeyError,TypeError,TimeoutError):
        outcome,summary='inconclusive','Codexの評価を取得できませんでした。再依頼が必要です。'
    if findings is not None:
        if offline:
            findings.append(dict(key='offline',status='pass' if complete else 'inconclusive',evidence=facts[:240]))
        for marker in markers:
            matches=[line for line in passes if line.startswith('PASS '+marker)]
            ok=len(matches)==1
            if not ok:
                outcome='inconclusive'
            findings.append(dict(key=marker,status='pass' if ok else 'inconclusive',
                                 evidence=matches[0][:220] if ok else '成功記録の欠落または重複'))
        findings.append(dict(key='assessment',status=outcome,evidence=summary[:240]))
    return outcome,digest,f'{scope}\n{facts}\n{summary}\n検証ログ SHA-256 {proof}'

