"""Single-user Windows review worker. The model receives only fixed acceptance labels and test facts."""
from pathlib import Path
from datetime import datetime, timezone
import json
import os
import subprocess as sp
import time
import uuid
import msvcrt
import hashlib
import tempfile
import sys

from justice_ai import CATALOG, CATALOG_DIGEST, FIXTURES, evaluate, fingerprint, save_proof
from justice_env import child_env

HOME=Path(os.environ['LOCALAPPDATA'])/'Demiglace'/'justice'
ROOT=HOME/'suite'
DEDICATED='--dedicated' in sys.argv or any((HOME/name).exists() for name in ('worker.sid','worker.thumbprint'))


class ReviewCancelled(Exception):
    """The server no longer accepts this lease. Transport errors must retain the receipt."""


class CaptureRejected(Exception):
    """Validation and quota refusals roll back the whole answer."""


def call(payload,project=None):
    p=sp.run(['pwsh.exe','-NoProfile','-NonInteractive','-File',str(HOME/'justice_request.ps1'),
              *(['-Project',project] if project else []),
              *(['-Dedicated'] if DEDICATED else [])],
             input=json.dumps(payload).encode(),env=child_env(),capture_output=True,timeout=30,creationflags=sp.CREATE_NO_WINDOW)
    if p.returncode==8 and payload.get('captures'):
        raise CaptureRejected()
    if p.returncode==9:
        raise ReviewCancelled()
    if p.returncode:
        raise ConnectionError()
    return json.loads(p.stdout.decode('utf-8-sig'))


def once(post,root,config):
    evidence=root.parent/'evidence'
    evidence.mkdir(exist_ok=True)
    pending=evidence/'pending.json'
    def persist(value):
        temp=pending.with_suffix('.tmp')
        temp.write_text(json.dumps(value),encoding='utf8')
        temp.replace(pending)
    recovering=pending.exists()
    if recovering:
        job=json.loads(pending.read_text(encoding='utf8'))
    else:
        claim={'action':'claim'}
        if not config.get('project'):
            claim['catalogDigest']=CATALOG_DIGEST
        job=post(claim)
        if not job['available']:
            return 'idle'
        persist(job)
    try:
        return finish(post,root,config,job,persist,recovering)
    except ReviewCancelled:
        pending.unlink(missing_ok=True)
        return 'cancelled'


def match_candidate(root, config, job, active):
    from pull_combination import build, git, oid
    basis=job['combination']
    approved=config['combinations'][job['issue']]
    prefix='https://github.com/'+approved['repository']+'/pull/'
    source=Path(approved['source'])
    if (not source.is_absolute() or str(source).startswith(('\\','//'))
            or not all(part['pin']['url'].startswith(prefix) for part in basis['parts'])
            or approved['suite']!=config['sha256'] or fingerprint(root)!=config['sha256']):
        raise ValueError('unapproved candidate')
    with tempfile.TemporaryDirectory() as tmp:
        dest=Path(tmp)/'candidate'
        proof=build(source,dest,dict(job,id=job['requestId']),active=active,single=job.get('single') is True)
        if proof['combinedTree']!=oid(approved['tree']):
            raise ValueError('unapproved tree')
        objects={}
        for entry in git(dest,'ls-tree','-rz','HEAD').rstrip('\0').split('\0'):
            fields,path=entry.split('\t',1)
            mode,kind,sha=fields.split()
            objects[path]=(mode,kind,sha)
        # Never execute files supplied by a PR. Only the preinstalled suite can run.
        checked=set()
        # Historical fixtures are absent from Git. They are pinned independently of the candidate tree.
        fixtures={f'artifacts/review-{n}.zip': sha for n,sha in FIXTURES.items()}
        for file in root.rglob('*'):
            name=file.relative_to(root).as_posix()
            if not file.is_file() or '__pycache__' in file.parts or name.startswith('artifacts/ui/node_modules/'):
                continue
            data=file.read_bytes()
            if name in fixtures:
                if file.is_symlink() or name in objects or hashlib.sha256(data).hexdigest()!=fixtures[name]:
                    raise ValueError('suite fixture mismatch')
                continue
            if name not in objects:
                raise ValueError('suite coverage mismatch')
            digest=hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
            mode,kind,sha=objects[name]
            if mode not in ('100644','100755') or kind!='blob' or digest!=sha:
                raise ValueError('suite content mismatch')
            checked.add(name)
        if not checked or any(n not in checked for n in objects if n.startswith(('src/','experiments/governance/'))):
            raise ValueError('suite coverage mismatch')
        return proof


def verified_log(root,number,request,artifact,report,binding=None):
    proof=report.rsplit('検証ログ SHA-256 ',1)[-1]
    if not number or len(proof)!=64 or any(c not in '0123456789abcdef' for c in proof):
        return None
    try:
        log=(root.parent/'evidence'/(proof+'.log')).read_bytes()
        header=f'review={number} suite={artifact} request={request}'.encode('ascii')
        if (log and log.splitlines()[0]==header and (not binding or log.splitlines()[1:2]==[binding.encode('ascii')])
                and hashlib.sha256(log).hexdigest()==proof
                and fingerprint(root)==artifact):
            return proof
    except OSError:
        pass
    return None


def lease_open(until,now):
    return datetime.fromisoformat(until)>now


def finish(post,root,config,job,persist,recover):
    ticket={k:str(uuid.UUID(job[k])) for k in ['issue','requestId']}
    product=config.get('project')
    binding=None
    if product:
        if job.get('project')!=product:
            raise ValueError('Wrong project in claim or pending receipt')
        binding=f"project={product} issue={ticket['issue']} revision={job['revision']}"
    evidence=root.parent/'evidence'
    pending=evidence/'pending.json'
    cancelled=False
    def active():
        nonlocal cancelled
        if cancelled or (product and not lease_open(job['until'],datetime.now(timezone.utc))):
            return False
        for delay in (0,2,5):
            try:
                if delay:time.sleep(delay)
                return post(dict(ticket,action='check')).get('active') is True
            except ReviewCancelled:
                cancelled=True
                return False
            except (ConnectionError,sp.TimeoutExpired):
                if delay==5:raise
    if not active():
        pending.unlink(missing_ok=True)
        return 'cancelled'
    number=job['number'] if config['versions'].get(job['issue'])==[job['number'],job['revision']] else 0
    findings=job.get('findings',[])
    combined=job.get('verifiedCombination')
    captures=job.get('captures',[])
    if 'result' in job:
        outcome,artifact,report=job['result']
    else:
        if job.get('acceptanceArtifact') and (not number or job['acceptanceArtifact']!=config['sha256']):
            outcome,artifact,report='inconclusive',config['sha256'],'PMOが指定した課題版または検証一式と一致しません。'
        elif (not product and number and job.get('criteria') and
              (number not in CATALOG or job['criteria'][:-1]!=CATALOG[number]['checks'] or
               job['criteria'][-1].get('key')!='assessment')):
            outcome,artifact,report='inconclusive',config['sha256'],'審査項目が検証一式の対応表と一致しません。'
        elif recover:
            partial=evidence/(ticket['requestId']+'.partial')
            data=partial.read_bytes() if partial.exists() else b''
            proof=save_proof(evidence,data+b'\ninterrupted: runner restarted\n')
            outcome,artifact,report='inconclusive',config['sha256'],'常駐処理が中断されました。検証ログ SHA-256 '+proof
        elif product:
            from postwp_media import evaluate_product
            outcome,artifact,report=evaluate_product(root,config,job,binding,active,findings)
        else:
            linked=job.get('multiple') or job.get('single')
            if linked and number:
                try:
                    combined=match_candidate(root,config,job,active)
                except (ValueError,KeyError,TypeError,AttributeError,OSError,sp.TimeoutExpired):
                    combined=None
            if linked and not combined:
                report='PRの検証対象を確認できません。課題版、PRの照合・順序、手元の承認済みツリーとテスト一式を確認してください。'
                outcome,artifact='inconclusive',config['sha256']
                findings=[dict(key=c['key'],status=outcome,evidence=report) for c in job.get('criteria') or []]
            else:
                outcome,artifact,report=evaluate(root,config['sha256'],number,active,ticket['requestId'],findings,captures)
        if 'criteria' in job:
            keys=[c['key'] for c in job['criteria'] or []]
            if not keys or keys!=[f['key'] for f in findings]:
                outcome='inconclusive'
                observed={f['key']:f for f in findings if f['key']!='assessment'}
                findings=[observed.get(k) or dict(key=k,status='inconclusive',
                          evidence='対応する専用テストが未登録' if k.startswith('unmapped') else '対象版の検査未完了または審査計画の不一致')
                          for k in keys]
        persist(dict(job,verifiedCombination=combined,result=[outcome,artifact,report],findings=findings,captures=captures))
    proof=None
    if job.get('acceptanceArtifact') and outcome=='pass':
        if artifact==job['acceptanceArtifact']==config['sha256']:
            proof=verified_log(root,number,ticket['requestId'],artifact,report,binding)
        if proof is None:
            outcome='inconclusive'
            report='PMOによる受入れに必要な検証ログまたは成果物を再確認できません。'
            findings=[dict(key=c['key'],status=outcome,evidence=report) for c in job['criteria']]
    if not active():
        pending.unlink(missing_ok=True)
        return 'cancelled'
    # Retry only the same receipt on transient transport loss. Never repeat AI execution.
    for attempt in range(3):
        try:
            payload=dict(ticket,action='answer',outcome=outcome,artifact=artifact,report=report,findings=findings or None)
            if proof:
                payload['evidence']=proof
            if combined:
                payload['combined']=combined
            if captures:
                payload['captures']=dict(sequence=job['sequence'],revision=job['revision'],synthetic=True,items=captures)
            receipt=post(payload)
            break
        except CaptureRejected:
            if not captures:
                raise
            captures,combined,proof=[],None,None
            outcome='inconclusive'
            report='画像・DB照合結果の検査または容量制限により証跡を登録できません。'
            findings=[dict(key=c['key'],status=outcome,evidence=report) for c in job['criteria']]
            persist(dict(job,verifiedCombination=None,result=[outcome,artifact,report],findings=findings,captures=[]))
            if attempt==2:
                raise ConnectionError('Capture rejection persisted for recovery')
        except (ConnectionError,sp.TimeoutExpired):
            if attempt==2:
                raise
            time.sleep(5)
    if receipt['id']!=job['requestId']:
        raise RuntimeError()
    pending.unlink(missing_ok=True)
    (evidence/(ticket['requestId']+'.partial')).unlink(missing_ok=True)
    return receipt.get("outcome",outcome)


def serve(project=None):
    if DEDICATED:
        sp.run(['pwsh.exe','-NoProfile','-NonInteractive','-File',str(HOME/'justice_identity.ps1')],
               env=child_env(),check=True,timeout=20,creationflags=sp.CREATE_NO_WINDOW)
    with (HOME/'worker.lock').open('a+b') as lock:
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        config=json.loads((HOME/'suite.json').read_text(encoding='utf8'))
        if config.get('project')!=project:
            raise ValueError('Suite project mismatch')
        while True:
            try:
                state=once(lambda payload:call(payload,project),ROOT,config)
            except Exception as error:
                state=type(error).__name__
            with (HOME/'status.json').open('w') as f:
                json.dump(dict(at=time.time(),state=state,pid=os.getpid()),f)
            time.sleep(25 if state=='idle' else 10)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--dedicated',action='store_true')
    parser.add_argument('--project',type=uuid.UUID)
    args=parser.parse_args()
    if args.project:
        HOME=HOME/'projects'/str(args.project)
        ROOT=HOME/'suite'
    if Path(__file__).resolve().parent!=HOME.resolve():
        raise ValueError('Start the installed project worker')
    serve(str(args.project) if args.project else None)

