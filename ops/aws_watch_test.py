"""Isolated Web/SilverHamu, separate monitor process and loopback TLS webhook."""
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess as sp
import tempfile
import threading
import time
import uuid

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
import requests


ROOT = Path(__file__).resolve().parents[1]
POC = ROOT/"experiments/aws-poc"


def utc():
    return datetime.now(timezone.utc)


def stamp(dt):
    return dt.isoformat()


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf8")
    tmp.replace(path)


def webhook(folder, secret):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(utc()-timedelta(minutes=1))
            .not_valid_after(utc()+timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),False)
            .sign(key,hashes.SHA256()))
    pem = folder/"hook.pem"
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM)+key.private_bytes(
        serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(pem)

    class Sink(BaseHTTPRequestHandler):
        def log_message(self,*args): pass

        def do_POST(self):
            assert self.headers["Authorization"]=="Bearer "+secret
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.server.events.append((self.headers["Idempotency-Key"],data))
            self.send_response(self.server.status)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1",0),Sink)
    server.events = []
    server.status = 503
    server.socket = ctx.wrap_socket(server.socket,server_side=True)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return server, cert.fingerprint(hashes.SHA256()).hex()


def exercise(compose, folder, hook, hookpin, secret):
    url = "https://"+compose("port","silverhamu","8443")
    public = compose("exec","-T","web","cat","/vault/server.pem")
    cert = folder/"web.pem"
    cert.write_text(public+"\n",encoding="ascii")
    session = requests.Session()
    session.trust_env=False
    session.verify=str(cert)

    def api(path, token, data=None, method=None, expect=200):
        r = session.request(method or ("POST" if data is not None else "GET"),url+"/api/projects"+path,
                            headers={"Authorization":"Bearer "+token},json=data,timeout=10)
        if r.status_code!=expect:
            raise RuntimeError((path,r.status_code,expect))
        if r.content and expect==200: return r.json()

    owner,other = [compose("exec","-T","web","dotnet","Demiglace.dll","user","create-admin" if name=="owner" else "create",name)
                   for name in ("owner","other")]
    project = api("",owner,dict(name="監視試験"))["id"]
    path = "/"+project
    api(path+"/members/other",owner,dict(revision=1,roles=["read","manage"],sensitive=[]),"PUT",204)
    api(path+"/accept?revision=2",other,{},"POST",204)
    members = api(path+"/members",owner)["members"]
    recipient = next(k for k,v in members.items() if v["name"]=="owner")
    issue = api(path+"/issues",owner,dict(fields=dict(title="監視試験")))["id"]
    attempt,run = str(uuid.uuid4()),str(uuid.uuid4())
    region="ap-northeast-1"
    token=secrets.token_hex(32)
    binding=dict(project=project,issue=issue,recipient=recipient,attempt=attempt,run=run,region=region,
                 tokenHash=hashlib.sha256(token.encode()).hexdigest(),until=stamp(utc()+timedelta(hours=1)))
    compose("exec","-T","-u","0","web","sh","-ec",
            "mkdir -p /run/secrets && cat > /run/secrets/demiglace-recovery.json",stdin=json.dumps(binding))
    admin=dict(url=url+"/api/projects/recovery-alerts",token=token,
               certificateSha256=hashlib.sha256(ssl.PEM_cert_to_DER_cert(public)).hexdigest())
    routes=dict(admin=admin,webhook=dict(url=f"https://127.0.0.1:{hook.server_port}/test",
                                        token=secret,certificateSha256=hookpin))
    write(folder/"routes.json",routes)
    scope=dict(provider="Aws",accountRef="demiglace-trial",region=region,zone="mock")
    key=dict(project=project,run=run,id=attempt,scope=scope)
    start=utc()-timedelta(minutes=3)
    plan=dict(key=key,sku="t3.medium",purchase="OnDemand",imageId="ami-test",recipeDigest="recipe",
              artifactDigest="app",symbolDigest="symbols",policyDigest="policy",quoteId="quote",
              quoteExpires=stamp(start+timedelta(minutes=10)),deadline=stamp(start+timedelta(minutes=30)))
    lease=dict(plan=plan,account="mock-account",submitted=stamp(start),instanceId="i-test",
               rootDiskId="vol-test",primaryNicId="eni-test")
    write(folder/"lease.json",lease)
    write(folder/"control.json",dict(attempt=attempt,heartbeat=stamp(start),stop=False,cleanupFailed=False))
    tags=dict(Project=project.replace("-",""),Run=run.replace("-",""),Attempt=attempt.replace("-",""),
              Expires=str(int((start+timedelta(minutes=30)).timestamp())))
    vm=dict(kind="Vm",id="i-test",state="running",attached=False,tags=[dict(key=k,value=v) for k,v in tags.items()])
    scan=dict(key=key,account="mock-account",at=stamp(utc()),complete=True,creationSettled=True,
              instanceGone=False,resources=[vm])
    write(folder/"scan.json",scan)
    exe=["dotnet",str(POC/"bin/Release/net10.0/AwsPoc.dll")]
    def once(code=0):
        p=sp.run([*exe,"watch-once",folder],timeout=20)
        assert p.returncode==code,(p.returncode,code)
    def journal():
        return json.loads((folder/"journal.json").read_text())
    def inbox(user=owner): return api(path+"/notifications",user)
    worker=sp.Popen([*exe,"watch",folder])
    try:
        for _ in range(100):
            if hook.events and (folder/"journal.json").exists() and journal()["deliveries"][0]["admin"]: break
            if worker.poll() is not None: raise RuntimeError("monitor stopped")
            time.sleep(.1)
        assert hook.events and journal()["decision"]["action"]=="Terminate",journal()["decision"]
        once(2)
        assert inbox()["total"]==1 and inbox(other)["total"]==0
        assert inbox()["items"][0]["notice"]["action"]=="recovery"
    finally:
        if worker.poll() is None: worker.kill()
        worker.wait(timeout=10)
    (folder/"control.json").unlink()
    hook.status=204
    once()
    assert journal()["decision"]["action"]=="Terminate"
    assert hook.events[0]==hook.events[1] and journal()["deliveries"][0]["webhook"]
    once()
    assert len(hook.events)==2 and inbox()["total"]==1
    data=hook.events[0][1]
    assert set(data)=={"attempt","run","region","reason","at","elapsedSeconds","remaining","observed"}
    for body,auth,status in [(data,token,204),(data,owner,403),(dict(data,attempt=str(uuid.uuid4())),token,403),
                             (dict(data,reason="free text"),token,400)]:
        api("/recovery-alerts",auth,body,expect=status)
    assert inbox()["total"]==1
    print("PASS independent worker, lock, HTTP 503 retry, persistence, dedupe and recipient",flush=True)
    write(folder/"routes.json",dict(routes,admin=dict(admin,certificateSha256="0"*64)))
    write(folder/"control.json",dict(attempt=attempt,heartbeat=stamp(utc()),stop=True,cleanupFailed=True))
    once(3)
    assert hook.events[-1][1]["reason"]=="cleanup-failed" and inbox()["total"]==1
    write(folder/"routes.json",routes)
    once()
    assert len(hook.events)==3 and inbox()["total"]==2
    write(folder/"scan.json",dict(scan,resources=[],at=stamp(utc()),instanceGone=True))
    once()
    assert journal()["decision"]["action"]=="Inspect"
    time.sleep(30.1)
    write(folder/"scan.json",dict(scan,resources=[],at=stamp(utc()),instanceGone=True))
    once()
    assert journal()["decision"]["action"]=="Closed"
    assert inbox()["total"]==3 and hook.events[-1][1]["reason"]=="closed"
    assert inbox(other)["total"]==0
    print("PASS wrong certificate, independent webhook, recovery after restart and confirmed closure")
    folder=folder/"overdue"
    folder.mkdir()
    attempt=str(uuid.uuid4())
    binding["attempt"]=attempt
    compose("exec","-T","-u","0","web","sh","-ec",
            "cat > /run/secrets/demiglace-recovery.json",stdin=json.dumps(binding))
    key["id"]=attempt
    plan["deadline"]=stamp(utc()-timedelta(seconds=1))
    write(folder/"lease.json",lease)
    write(folder/"routes.json",routes)
    write(folder/"scan.json",dict(scan,resources=[dict(vm,kind="untrusted text")]))
    once()
    assert [event[1]["reason"] for event in hook.events[-2:]]==["invalid-input","deadline"]
    assert all(event[1]["remaining"]==["Unknown"] for event in hook.events[-2:])
    assert journal()["decision"]["action"]=="Escalate"
    once()
    assert len(hook.events)==6 and inbox()["total"]==5 and inbox(other)["total"]==0
    print("PASS invalid inventory, deadline, redaction and dedupe")
    folder=folder.parent/"interrupted"
    folder.mkdir()
    key["id"]=binding["attempt"]=str(uuid.uuid4())
    compose("exec","-T","-u","0","web","sh","-ec",
            "cat > /run/secrets/demiglace-recovery.json",stdin=json.dumps(binding))
    plan["deadline"]=stamp(start+timedelta(minutes=30))
    next_vm=dict(vm,tags=[dict(key=t["key"],value=key["id"].replace("-",""))
                          if t["key"]=="Attempt" else t for t in vm["tags"]])
    write(folder/"lease.json",lease)
    write(folder/"routes.json",routes)
    write(folder/"control.json",dict(attempt=key["id"],heartbeat=stamp(utc()),stop=False,cleanupFailed=False))
    write(folder/"scan.json",dict(scan,resources=[next_vm],at=stamp(utc())))
    once()
    assert journal()["decision"]["action"]=="Monitor"
    (folder/"monitor.failed").write_text("stopped")
    once()
    once()
    assert journal()["decision"]["action"]=="Terminate"
    assert len(hook.events)==7 and hook.events[-1][1]["reason"]=="monitor-stopped"
    assert inbox()["total"]==6 and inbox(other)["total"]==0
    print("PASS monitor interruption forces drain and two deduplicated notification routes")
    folder=folder.parent/"observer"
    folder.mkdir()
    write(folder/"lease.json",lease)
    write(folder/"routes.json",routes)
    def observe(code):
        result=sp.run([*exe,"observe-once",folder],timeout=15)
        assert result.returncode==code,(result.returncode,code)
        return json.loads((folder/"observer.json").read_text())
    def cleanup(expected,prior=key["id"]):
        check=sp.run([*exe,"cleanup-check",folder,prior],timeout=10)
        assert check.returncode==expected,(check.returncode,expected)
    cleanup(5)
    pulse=dict(attempt=key["id"],run=run,at=stamp(utc()),closed=False)
    write(folder/"pulse.json",dict(pulse,closed=True))
    assert observe(0)["closed"]
    cleanup(0)
    cleanup(5,str(uuid.uuid4()))
    write(folder/"pulse.json",pulse)
    cleanup(5)
    (folder/"observer.json").write_text("{")
    cleanup(5)
    (folder/"observer.json").unlink()
    for bad in (dict(pulse,attempt=str(uuid.uuid4())),dict(pulse,run=str(uuid.uuid4())),
                dict(pulse,at=stamp(utc()+timedelta(minutes=2))),dict(pulse,at=stamp(utc()-timedelta(seconds=65)))):
        write(folder/"pulse.json",dict(bad,closed=True))
        hook.status=503
        state=observe(3)
        assert not state["closed"] and state["alarm"]["admin"] and not state["alarm"]["webhook"]
    (folder/"pulse.json").write_text("{")
    hook.status=204
    alarm=observe(4)["alarm"]
    assert alarm["webhook"] and alarm["body"]["remaining"]==["Unknown"]
    write(folder/"pulse.json",dict(pulse,at=stamp(utc())))
    assert observe(4)["alarm"]==alarm
    cleanup(5)
    write(folder/"pulse.json",dict(pulse,at=stamp(utc()),closed=True))
    after=observe(4)
    assert after["closed"] and after["alarm"]==alarm
    cleanup(5)
    print("PASS cleanup veto for missing, corrupt, mismatched and late recovery after delivered alarm")
    assert len(hook.events)==12 and len({e[0] for e in hook.events[-5:]})==1
    assert hook.events[-1][1]["reason"]=="monitor-unreachable"
    assert inbox()["total"]==7 and inbox(other)["total"]==0
    print("PASS observer rejects mismatched pulses, preserves incident, retries failed route only")
    from cloud_quote_test import sample_launch_checks, sample_quote
    folder=folder.parent/"monitored"
    folder.mkdir()
    key["id"]=binding["attempt"]=str(uuid.uuid4())
    key["run"]=binding["run"]=str(uuid.uuid4())
    now=utc()
    month=now.astimezone(timezone(timedelta(hours=9))).date().replace(day=1).isoformat()
    sample=sample_quote(now,month)
    sample["demand"]["manual"]="X"
    sample["demand"]["workloadDigest"]=hashlib.sha256(b"synthetic-job-01").hexdigest()
    sample["offers"][0]["scope"].update(region=region,sku=plan["sku"],image=plan["imageId"])
    prices=path+"/cloud/quotes"
    ledger=path+"/cloud/rehearsals"
    trial=ledger+"/"+key["id"]
    original=api(prices,owner,sample)
    assert original["selected"]=="X"
    binding["rehearsalQuote"]=original["id"]
    compose("exec","-T","-u","0","web","sh","-ec",
            "cat > /run/secrets/demiglace-recovery.json",stdin=json.dumps(binding))
    hold=dict(attempt=key["id"],quote=original["id"],monitorRun=key["run"])
    api(ledger,owner,dict(hold,monitorRun=str(uuid.uuid4())),expect=409)
    api(ledger,owner,dict(hold,monitorRun=None),expect=409)
    api(ledger,owner,dict(hold,attempt=str(uuid.uuid4()),monitorRun=None),expect=409)
    assert api(ledger,owner,hold)["state"]=="held"
    api(ledger,owner,dict(hold,monitorRun=None),expect=409)
    fresh=api(prices,owner,dict(sample,previous=original["id"]))
    send=dict(action="submit",revision=1,refresh=fresh["id"])
    api(trial,owner,send,expect=409)
    probe=dict(attempt=hold["attempt"],run=hold["monitorRun"],provider="aws",region=region,refresh=fresh["id"])
    route="/recovery-ready"
    first=sample["offers"][0]
    changed=api(prices,owner,dict(sample,previous=original["id"],
        offers=[dict(first,fit=dict(first["fit"],cpu=8)),*sample["offers"][1:]]))
    assert changed["selected"]=="X"
    assert not api(prices+"/"+changed["id"]+"?withTrial=true",owner).get("confirmation")
    api(route,token,dict(probe,refresh=changed["id"]),expect=409)
    api(trial,owner,dict(send,refresh=changed["id"]),expect=409)
    assert api(trial,owner)["state"]=="held"
    confirm=api(prices+"/"+fresh["id"]+"?withTrial=true",owner)["confirmation"]
    assert confirm["action"]=="confirm"
    assert api(ledger+"/confirmation",owner,confirm)["confirmation"]["action"]=="withdraw"
    challenge=api(route,token,probe)
    # The Windows test host and Compose clock may straddle the issuance time by milliseconds.
    denied=dict(scope=challenge["scope"],observed=challenge["issued"],availableVms=1,quotaVms=1,
                checks=sample_launch_checks(canInspect=False))
    for offset in (-1, 60):
        wrong = datetime.fromisoformat(challenge["issued"].replace("Z","+00:00")) + timedelta(seconds=offset)
        api(route,token,dict(probe,challenge=challenge["challenge"],observation=dict(denied,observed=wrong.isoformat())),expect=409)
    assert api(route,token,dict(probe,challenge=challenge["challenge"],observation=denied))=={"reason":"permission"}
    api(trial,owner,send,expect=409)
    assert api(ledger,owner)["own"]["state"]=="held"
    print("PASS AWS submit blocked without inspection permission",flush=True)
    for available in (0,1):
        challenge=api(route,token,probe)
        assert challenge["scope"]==sample["offers"][0]["scope"]
        observation=dict(scope=challenge["scope"],observed=challenge["issued"],availableVms=available,quotaVms=1,
                         checks=sample_launch_checks(workSeconds=570))
        answer=api(route,token,dict(probe,challenge=challenge["challenge"],observation=observation),
                   expect=204 if available else 200)
        if not available:
            assert answer=={"reason":"capacity"}
            api(trial,owner,send,expect=409)
            seen=api(ledger+"/history",owner)["items"][0]["readiness"]
            assert seen["manual"] and seen["reason"]=="capacity" and not seen.get("observationId")
            fallback=api(trial+"/capacity-quote",owner,dict(refresh=fresh["id"]))
            assert not fallback.get("selected") and fallback["rows"][0]["excluded"]=="capacity"
            assert api(ledger,owner)["own"]["state"]=="held"
    print("PASS AWS initial submit requires observed availability, manual selection never reroutes",flush=True)
    sent=api(trial,owner,dict(action="submit",revision=1,refresh=fresh["id"]))
    assert sent["state"]=="submitted"
    measured=dict(sample, offers=[dict(sample["offers"][0],timingSource="measured",
                  timingAttempt=key["id"],seconds=1),*sample["offers"][1:]])
    api(prices,owner,measured,expect=409)
    api(trial,owner,dict(action="released",revision=2),expect=409)
    lease["submitted"]=sent["submittedAt"]
    plan.update(deadline=sent["deadline"],quoteId=original["id"],quoteExpires=stamp(now+timedelta(minutes=10)))
    write(folder/"lease.json",lease)
    write(folder/"routes.json",dict(routes,reportClosure=True))
    write(folder/"control.json",dict(attempt=key["id"],heartbeat=stamp(utc()),stop=True,cleanupFailed=False))
    before = inbox()["total"]
    observed = utc()
    write(folder/"scan.json", dict(scan, resources=[], instanceGone=True, at=stamp(observed)))
    once()
    baseline = journal()["inventoryBaseline"]
    for elapsed in (31, 61):
        time.sleep(max(0,elapsed-(utc()-observed).total_seconds()))
        write(folder/"control.json",dict(attempt=key["id"],heartbeat=stamp(utc()),stop=False,cleanupFailed=False))
        if elapsed == 61:
            hook.status = 503
            write(folder/"scan.json", dict(scan, complete=False, resources=[], at=stamp(utc())))
        once(0 if elapsed == 31 else 3)
        assert journal()["inventoryBaseline"] == baseline
        assert journal()["decision"]["action"] == "Inspect"
        assert journal()["decision"]["state"].get("firstEmpty") is None
        if elapsed == 31:
            assert not journal()["deliveries"] and api(trial,owner)["state"]=="submitted"
    alarm, = journal()["deliveries"]
    assert alarm["admin"] and not alarm["webhook"]
    assert alarm["body"]["reason"]=="inventory-stale"
    assert alarm["body"]["remaining"]==["Unknown"] and not alarm["body"]["observed"]
    assert api(trial,owner)["state"]=="blocked" and api(ledger,owner)["busy"]
    assert inbox()["total"]==before+1 and inbox(other)["total"]==0
    hook.status=204
    once()
    once()
    assert journal()["deliveries"][0]["webhook"]
    assert hook.events[-1]==hook.events[-2] and hook.events[-1][1]["reason"]=="inventory-stale"
    assert inbox()["total"]==before+1
    print("PASS stale inventory with live heartbeat, persisted timer, slot blocked, admin and webhook retry",flush=True)
    signals = ["vm-held","vm-unknown","disk-held","disk-unknown"]
    prefix = f"reclaim-{uuid.UUID(key['id']).hex}-{uuid.UUID(key['run']).hex}-"
    (folder/(prefix+"other.alert")).touch()
    (folder/(prefix.replace(uuid.UUID(key["run"]).hex,uuid.uuid4().hex)+"vm-held.alert")).touch()
    once()
    assert inbox()["total"]==before+1
    old_events=len(hook.events)
    for name in signals:
        (folder/(prefix+name+".alert")).write_text("never-forward-private-details")
    hook.status=503
    once(3)
    assert all(d["admin"] and not d["webhook"] for d in journal()["deliveries"][1:])
    assert inbox()["total"]==before+5 and inbox(other)["total"]==0
    notices=[item["notice"]["by"] for item in inbox()["items"][:4]][::-1]
    for notice, expected in zip(notices, ["VM終了の送信を保留","VM終了の受付結果が不明",
                                         "ディスク削除の送信を保留","ディスク削除の受付結果が不明"], strict=True):
        assert notice.startswith(expected)
    hook.status=204
    once()
    once()
    delivered=hook.events[old_events:]
    assert [body["reason"] for _,body in delivered]==signals*2
    assert delivered[:4]==delivered[4:] and "never-forward-private-details" not in str(delivered)
    assert inbox()["total"]==before+5 and api(ledger,owner)["busy"]
    print("PASS recovery holds and unknown outcomes, scoped alerts, redaction and route-specific retry",flush=True)
    gap = folder/"pre-bind"
    gap.mkdir()
    write(gap/"routes.json",routes)
    notice=dict(attempt=key["id"],run=key["run"],region=region,submitted=sent["submittedAt"])
    unknown=dict(notice,reason="creation-unknown",at=stamp(utc()),remaining=["Unknown"],elapsedSeconds=0)
    for bad in (dict(unknown,remaining=[]),dict(unknown,observed=unknown["at"]),
                dict(unknown,creationSettled=True),dict(unknown,firstEmpty=unknown["at"])):
        api("/recovery-alerts",token,bad,expect=400)
    hook.status=503
    baseline_events=len(hook.events)
    for expected in [3,0,0]:
        child=sp.run(exe+["notify-creation",gap],input=json.dumps(notice),text=True,timeout=15)
        assert child.returncode==expected
        gap_delivery=json.loads((gap/"creation-warning.json").read_bytes())
        assert gap_delivery["admin"] and gap_delivery["webhook"]==(expected==0)
        hook.status=204
    first_attempt, second_attempt=hook.events[baseline_events:]
    assert first_attempt==second_attempt and first_attempt[1]["remaining"]==["Unknown"]
    assert inbox()["total"]==before+6 and inbox(other)["total"]==0
    assert inbox()["items"][0]["notice"]["by"].startswith("VMの起動結果が不明")
    assert not (gap/"lease.json").exists() and api(ledger,owner)["busy"]
    assert api(ledger,owner)["balance"]["reserved"]==sent["heldYen"]
    if os.getenv("DG_WORK_UI")=="1":
        sp.run(["node","ops/trial_monitor_ux.cjs"],check=True,
               env=dict(os.environ,NODE_PATH=str(ROOT/"artifacts/ui/node_modules")),
               input=json.dumps(dict(url=url,owner=owner,creationGap=True)).encode())
    print("PASS unbound launch alert, reserved budget, one admin notice and only failed webhook retried",flush=True)
    def ledger_time():
        return api(ledger+"/history?withRecovery=true",owner)["asOf"]
    def residual():
        return dict(attempt=key["id"],run=key["run"],region=region,reason="cleanup-failed",
                    at=ledger_time(),elapsedSeconds=1,remaining=["Disk"])
    notices_before=inbox()["total"]
    early=residual()
    api("/recovery-alerts",token,early,expect=204)
    time.sleep(.01)
    later=residual()
    later["observed"]=later["at"]
    api("/recovery-alerts",token,dict(later,observed=stamp(utc()+timedelta(minutes=1))),expect=409)
    for report in (later,early,later):
        api("/recovery-alerts",token,report,expect=204)
    assert inbox()["total"]==notices_before+1
    time.sleep(.01)
    conflict_time=ledger_time()
    write(folder/"inventory-conflict.json",dict(key=key,account=lease["account"],at=conflict_time))
    time.sleep(.01)
    before_unknown=ledger_time()
    time.sleep(.01)
    uncertain=dict(residual(),remaining=["Unknown"])
    uncertain["observed"]=uncertain["at"]
    api("/recovery-alerts",token,dict(uncertain,at=stamp(utc()+timedelta(minutes=1))),expect=409)
    for report in (uncertain,later,uncertain):
        api("/recovery-alerts",token,report,expect=204)
    assert inbox()["total"]==notices_before+1
    time.sleep(.01)
    empty=dict(scan,resources=[],instanceGone=True,at=ledger_time())
    write(folder/"scan.json",empty)
    hook.status=503
    once(3)
    assert inbox()["total"]==notices_before+2 and inbox(other)["total"]==0
    assert inbox()["items"][0]["notice"]["by"].startswith("監視データの確認が必要")
    assert hook.events[-1][1]["reason"]=="contradictory-inventory"
    warning=hook.events[-1][1]
    assert warning["remaining"]==["Unknown"]
    assert datetime.fromisoformat(warning["observed"])==datetime.fromisoformat(conflict_time)
    assert datetime.fromisoformat(journal()["decision"]["state"]["firstEmpty"])==datetime.fromisoformat(empty["at"])
    hook.status=204
    once()
    once()
    assert hook.events[-1]==hook.events[-2]
    assert inbox()["total"]==notices_before+2 and api(ledger,owner)["busy"]
    print("PASS inventory conflict persists across restart, scoped notice and webhook retry",flush=True)
    once()
    assert journal()["decision"]["action"]=="Inspect"
    incident=dict(attempt=key["id"],run=key["run"],region=region,reason="monitor-unreachable",
                  at=ledger_time(),elapsedSeconds=1,remaining=["Unknown"],observed=None)
    for _ in range(2):
        api("/recovery-alerts",token,incident,expect=204)
    assert api(trial,owner)["state"]=="blocked"
    api(trial,owner,dict(action="released",revision=3),expect=409)
    instant=ledger_time()
    close=dict(incident,reason="closed",remaining=[],firstEmpty=empty["at"],observed=instant,at=instant)
    for bad in (close,dict(close,firstEmpty=None),dict(close,firstEmpty=stamp(now-timedelta(minutes=2))),
                dict(close,remaining=["Disk"]),dict(close,observed=None)):
        api("/recovery-alerts",token,bad,expect=409)
    assert api(ledger,owner)["busy"]
    compose("restart","web")
    compose("up","--wait","--no-recreate","web")
    assert api(ledger,owner)["own"]["state"]=="blocked"
    def check_screen(confirmed):
        if os.getenv("DG_WORK_UI")=="1":
            sp.run(["node","ops/trial_monitor_ux.cjs"],check=True,
                   env=dict(os.environ,NODE_PATH=str(ROOT/"artifacts/ui/node_modules")),
                   input=json.dumps(dict(url=url,owner=owner,confirmed=confirmed)).encode())
            print("PASS monitored budget mobile confirmed="+str(confirmed),flush=True)
    check_screen(False)
    time.sleep(max(0,30.2-(utc()-datetime.fromisoformat(empty["at"])).total_seconds()))
    write(folder/"control.json",dict(attempt=key["id"],heartbeat=stamp(utc()),stop=True,cleanupFailed=False))
    write(folder/"scan.json",dict(empty,at=stamp(utc())))
    instant=ledger_time()
    valid=dict(close,observed=instant,at=instant)
    api("/recovery-alerts",token,dict(valid,firstEmpty=before_unknown),expect=409)
    assert api(ledger,owner)["busy"]
    print("PASS unknown cleanup failure survives restart without duplicate notice",flush=True)
    api("/recovery-alerts",token,dict(valid,firstEmpty=later["observed"]),expect=409)
    assert api(ledger,owner)["balance"]["reserved"]==sent["heldYen"]
    print("PASS newer residual survives duplicate, late arrival and restart, stale closure denied",flush=True)
    for bad in (dict(valid,remaining=["Disk"]),dict(valid,firstEmpty=None),dict(valid,observed=None),
                dict(valid,observed=stamp(utc()+timedelta(minutes=1)))):
        api("/recovery-alerts",token,bad,expect=409)
    assert api(ledger,owner)["busy"]
    once()
    assert [d["body"]["reason"] for d in journal()["deliveries"]]==["inventory-stale",*signals,"contradictory-inventory","closed"]
    proof=hook.events[-1][1]
    assert proof["reason"]=="closed" and proof["firstEmpty"] and proof["remaining"]==[]
    assert len(journal()["deliveries"])==7
    api("/recovery-alerts",token,proof,expect=204)
    check_screen(True)
    api("/recovery-alerts",token,dict(incident,reason="heartbeat"),expect=204)
    pending=api(trial,owner)
    assert pending["state"]=="pending" and pending["revision"]==4 and pending["confirmedAt"]
    summary=api(ledger,owner)
    assert not summary["busy"] and summary["balance"]["pending"]==sent["heldYen"]
    assert api(trial,owner,dict(action="settle",revision=4,actualYen=17))["state"]=="settled"
    import math
    def moment(value):
        return datetime.fromisoformat(value.replace("Z","+00:00"))
    duration=math.ceil((moment(pending["confirmedAt"])-moment(sent["submittedAt"])).total_seconds())
    measured["demand"]=dict(sample["demand"],manual=None,count=2)
    estimate=api(prices,owner,measured)
    timing=estimate["input"]["offers"][0]
    assert timing["seconds"]==duration and duration>30 and timing["timingAttempt"]==key["id"]
    assert estimate["rows"][0]["totalYen"]==math.ceil(duration/60)*2*2
    assert estimate["selected"]=="X" and estimate["simulationOnly"]
    assert api(prices+"/"+estimate["id"],owner)==estimate
    if os.getenv("DG_WORK_UI")=="1":
        sp.run(["node","ops/trial_monitor_ux.cjs"],check=True,
               env=dict(os.environ,NODE_PATH=str(ROOT/"artifacts/ui/node_modules")),
               input=json.dumps(dict(url=url,owner=owner,timing=dict(seconds=duration,attempt=key["id"]))).encode())
    original_offer=measured["offers"][0]
    def variant(**changes):
        return dict(measured,offers=[dict(original_offer,**changes),*measured["offers"][1:]])
    short=api(prices,owner,variant(upperSeconds=duration-1))
    assert short["rows"][0]["excluded"]=="timing" and short["selected"]=="Y"
    for changes in (dict(workloadDigest="f"*64),dict(debugger=False),dict(memoryMiB=2048)):
        api(prices,owner,dict(measured,demand=dict(measured["demand"],**changes)),expect=409)
    api(prices,owner,variant(scope=dict(original_offer["scope"],image="different")),expect=409)
    for field,value in (("cpu",8),("memoryMiB",8192),("windows","other"),("architecture","arm64"),
                        ("gpu",False),("interactive",False),("debugger",False)):
        api(prices,owner,variant(fit=dict(original_offer["fit"],**{field:value})),expect=409)
    for field in ("quota","capacity"):
        unavailable=api(prices,owner,variant(fit=dict(original_offer["fit"],**{field:False})))
        assert unavailable["rows"][0]["excluded"]=="capacity" and unavailable["selected"]=="Y"
    print("PASS VM profile fixed across confirmation, readiness and timing reuse, live capacity still rechecked",flush=True)
    api(prices,owner,variant(timingSource="assumption"),expect=400)
    api(prices,owner,variant(timingAttempt=None),expect=400)
    foreign=api("",owner,dict(name="別案件の料金"))["id"]
    api("/"+foreign+"/cloud/quotes",owner,measured,expect=404)
    print("PASS monitored duration overrides input, repeat billing, scope, upper bound and isolation",flush=True)
    print("PASS monitored ledger, manual bypass refused, restart, two scans, release and delayed alert",flush=True)
    session.close()


if __name__=="__main__":
    if not __debug__: raise RuntimeError("assertions required")
    sp.run(["dotnet","run","--project",POC,"-c","Release","--no-restore"],check=True)
    project="dgwatch"+uuid.uuid4().hex
    def compose(*args,stdin=None):
        return sp.check_output(["docker","compose","-p",project,*args],cwd=ROOT,input=stdin,text=True,
                               env=dict(os.environ,DEMIGLACE_PORT="0")).strip()
    try:
        compose("up","--build","--wait","--wait-timeout","90")
        with tempfile.TemporaryDirectory() as tmp:
            secret=secrets.token_hex(32)
            server,pin=webhook(Path(tmp),secret)
            try: exercise(compose,Path(tmp),server,pin,secret)
            finally:
                server.shutdown()
                server.server_close()
    finally:
        compose("down","-v","--rmi","local")
