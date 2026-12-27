"""Single-user Windows review worker. The model receives only fixed acceptance labels and test facts."""
from pathlib import Path
import json
import os
import subprocess as sp
import time
import uuid
import msvcrt

from justice_ai import evaluate, fingerprint, save_proof

HOME=Path(os.environ['LOCALAPPDATA'])/'Demiglace'/'justice'
ROOT=HOME/'suite'


def call(payload):
    p=sp.run(['pwsh.exe','-NoProfile','-NonInteractive','-File',str(HOME/'justice_request.ps1')],
             input=json.dumps(payload).encode(),capture_output=True,timeout=30,creationflags=sp.CREATE_NO_WINDOW)
    if p.returncode==9:
        raise InterruptedError()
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
    if pending.exists():
        job=json.loads(pending.read_text(encoding='utf8'))
        try:
            return finish(post,root,config,job,persist,True)
        except InterruptedError:
            pending.unlink(missing_ok=True)
            return 'cancelled'
    job=post({'action':'claim'})
    if not job['available']:
        return 'idle'
    persist(job)
    return finish(post,root,config,job,persist,False)


def finish(post,root,config,job,persist,recover):
    ticket={k:str(uuid.UUID(job[k])) for k in ['issue','requestId']}
    evidence=root.parent/'evidence'
    pending=evidence/'pending.json'
    def active():
        for delay in (0,2,5):
            try:
                if delay:time.sleep(delay)
                return post(dict(ticket,action='check')).get('active') is True
            except (ConnectionError,sp.TimeoutExpired):
                if delay==5:raise
    if not active():
        pending.unlink(missing_ok=True)
        return 'cancelled'
    number=job['number'] if config['versions'].get(job['issue'])==[job['number'],job['revision']] else 0
    findings=job.get('findings',[])
    if 'result' in job:
        outcome,artifact,report=job['result']
    else:
        if recover:
            partial=evidence/(ticket['requestId']+'.partial')
            data=partial.read_bytes() if partial.exists() else b''
            proof=save_proof(evidence,data+b'\ninterrupted: runner restarted\n')
            outcome,artifact,report='inconclusive',config['sha256'],'常駐処理が中断されました。検証ログ SHA-256 '+proof
        else:
            outcome,artifact,report=evaluate(root,config['sha256'],number,active,ticket['requestId'],findings)
        if 'criteria' in job:
            keys=[c['key'] for c in job['criteria'] or []]
            if not keys or keys!=[f['key'] for f in findings]:
                outcome='inconclusive'
                observed={f['key']:f for f in findings if f['key']!='assessment'}
                findings=[observed.get(k) or dict(key=k,status='inconclusive',
                          evidence='対応する専用試験が未登録' if k.startswith('unmapped') else '対象版の検査未完了または審査計画の不一致')
                          for k in keys]
        persist(dict(job,result=[outcome,artifact,report],findings=findings))
    if not active():
        pending.unlink(missing_ok=True)
        return 'cancelled'
    # Retry only the same receipt on transient transport loss. Never repeat AI execution.
    for attempt in range(3):
        try:
            receipt=post(dict(ticket,action='answer',outcome=outcome,artifact=artifact,report=report,findings=findings or None))
            break
        except (ConnectionError,sp.TimeoutExpired):
            if attempt==2:
                raise
            time.sleep(5)
    if receipt['id']!=job['requestId']:
        raise RuntimeError()
    pending.unlink(missing_ok=True)
    (evidence/(ticket['requestId']+'.partial')).unlink(missing_ok=True)
    return outcome


def serve():
    with (HOME/'worker.lock').open('a+b') as lock:
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        config=json.loads((HOME/'suite.json').read_text(encoding='utf8'))
        while True:
            try:
                state=once(call,ROOT,config)
            except Exception as error:
                state=type(error).__name__
            with (HOME/'status.json').open('w') as f:
                json.dump(dict(at=time.time(),state=state,pid=os.getpid()),f)
            time.sleep(25 if state=='idle' else 10)


if __name__=='__main__':
    serve()

