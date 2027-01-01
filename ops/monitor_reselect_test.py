"""C05: isolated, monitored reservations across three synthetic providers."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import subprocess
import time
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from uuid import uuid4

import backup
import dispatch_restore_test as stack
from cloud_quote_test import sample_launch_checks, sample_quote
from rehearsal_monitor import CapacityHold, monitored_rehearsal


def now():
    return datetime.now(timezone.utc)


def restore_watch(binding):
    with TemporaryDirectory() as folder:
        archive=Path(folder)/"watch.dgb"
        key=secrets.token_bytes(32)
        backup.create(SimpleNamespace(project=stack.source,archive=archive),key)
        stack.compose(stack.source,"stop")
        backup.restore(SimpleNamespace(project=stack.target,archive=archive,engine="docker"),key)
        override=Path(folder)/"images.yaml"
        override.write_text(f"services:\n  silverhamu:\n    image: {stack.source}-silverhamu:latest\n"
                            f"  web:\n    image: {stack.source}-web:latest\n")
        stack.compose(stack.target,"-f","compose.yaml","-f",str(override),
                      "up","--no-build","--pull","never","--wait","web")
        stack.connect(stack.target)
        stack.bind(stack.target,binding)


def exercise():
    api = stack.api
    name = stack.source
    stack.connect(name)
    stack.owner = stack.compose(name,"exec","-T","web","dotnet","Demiglace.dll","user","create-admin","switcher")
    project = api("",dict(name="C05"))["id"]
    root = "/"+project
    prices = root+"/cloud/quotes"
    ledger = root+"/cloud/rehearsals"
    recipient = next(iter(api(root+"/members")["members"]))
    auditor=stack.compose(name,"exec","-T","web","dotnet","Demiglace.dll","user","create","switch_audit")
    api(root+"/members/switch_audit",dict(revision=1,roles=["audit"],sensitive=[]),204,stack.owner,"PUT")
    api(root+"/accept?revision=2",{},204,auditor)
    def screen(**data):
        if os.getenv("DG_WORK_UI")=="1":
            subprocess.run(["node","ops/monitor_reselect_ux.cjs"],check=True,text=True,
                env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())),
                input=json.dumps(dict(port=stack.port,owner=stack.owner,**data)))
    issue, other = [api(root+"/issues",dict(fields=dict(title=label)))["id"] for label in ("C05","Other")]
    start = now()
    month = start.astimezone(timezone(timedelta(hours=9))).date().replace(day=1).isoformat()
    sample = sample_quote(start,month)
    sample["demand"]["gpu"] = False
    sample["offers"][2]["rate"]["computePerMinute"] = 30
    gained_quota, changed_machine = (deepcopy(sample["offers"][2]) for _ in range(2))
    gained_quota["scope"].update(id="W",sku="quota-test")
    gained_quota["fit"]["quota"] = False
    gained_quota["rate"]["computePerMinute"] = 17
    changed_machine["scope"].update(id="V",sku="hardware-test")
    changed_machine["rate"]["computePerMinute"] = 70
    sample["offers"].extend((gained_quota,changed_machine))

    def candidate(provider,quote=None):
        quote = quote or api(prices,sample)
        sample["previous"] = quote["id"]
        token = secrets.token_hex(32)
        binding = dict(project=project,issue=issue,recipient=recipient,attempt=str(uuid4()),run=str(uuid4()),
                       region="test",provider=provider,tokenHash=sha256(token.encode()).hexdigest(),
                       until=(now()+timedelta(hours=1)).isoformat(),rehearsalQuote=quote["id"])
        return binding, token

    def hold(binding):
        return dict(quote=binding["rehearsalQuote"],attempt=binding["attempt"],
                    monitorRun=binding["run"],replaces=binding.get("replaces"))

    def readiness(actor=None,index=0):
        row=api(ledger+"/history",actor=actor)["items"][index]
        return row.get("readiness")

    first, old_token = candidate("azure")
    stack.bind(name,first)
    initial = api(ledger,hold(first))
    assert initial["heldYen"]==15
    assert readiness() is None
    original=api(prices+"/"+initial["quote"])
    original_rows={row["id"]:row for row in original["rows"]}
    assert original["selected"]=="Y" and original_rows["W"]["excluded"]=="capacity"
    assert original_rows["V"].get("excluded") is None and original_rows["X"].get("excluded") is None
    revised=deepcopy(sample)
    revised["offers"][3]["fit"]["quota"] = True
    revised["offers"][4]["fit"]["cpu"] *= 2
    revised["offers"][4]["rate"]["computePerMinute"] = 18
    refreshed=api(prices,revised)
    refreshed_rows={row["id"]:row for row in refreshed["rows"]}
    assert refreshed["selected"]=="Y"
    assert refreshed_rows["W"].get("excluded") is None and refreshed_rows["V"].get("excluded") is None
    assert [refreshed_rows[key]["totalYen"] for key in ("Y","W","V","X")]==[15,17,18,20]
    initial_refresh=refreshed["id"]
    sample["offers"][1]["fit"]["capacity"] = False
    unchecked, _ = candidate("aws")
    unchecked["replaces"]=first["attempt"]
    stack.bind(name,unchecked)
    api(ledger,hold(unchecked),409)
    stack.bind(name,first)
    assert api(ledger)["own"]==initial
    first_probe={k:first[k] for k in ("attempt","run","region","provider")}
    first_probe["refresh"]=initial_refresh
    challenge=api("/recovery-ready",first_probe,200,old_token)
    assert challenge["scope"]==initial["scope"]
    assert readiness()["state"]=="checking"
    # Synthetic replies can use the exact lower bound, independent of host/container clock skew.
    no_space=dict(scope=initial["scope"],observed=challenge["issued"],availableVms=0,quotaVms=1,
                  checks=sample_launch_checks())
    reply=api("/recovery-ready",dict(first_probe,challenge=challenge["challenge"],observation=no_space),200,old_token)
    assert reply=={"reason":"capacity"}
    report=readiness()
    assert report["reason"]=="capacity" and report["state"]=="observed"
    assert report["refresh"]==initial_refresh and report["checks"]==sample_launch_checks()
    assert 0<report["remainingMs"]<=15000 and report["upperSeconds"]==300
    view=readiness(auditor)
    assert not view.get("observationId") and view["reason"]==report["reason"]
    for data in (report,view):
        assert not set(data)&{"challenge","process","tick","consentVersion","watchSilence"}
        assert all(x not in json.dumps(data) for x in (challenge["challenge"],old_token,first["tokenHash"]))
    alt_path=ledger+"/"+first["attempt"]+"/capacity-quote"
    stale_request=dict(refresh=initial_refresh,observationId=report["observationId"])
    api(alt_path,stale_request,403,auditor)
    challenge=api("/recovery-ready",first_probe,200,old_token)
    assert readiness()["state"]=="checking" and not readiness().get("observed")
    no_space["observed"]=challenge["issued"]
    api("/recovery-ready",dict(first_probe,challenge=challenge["challenge"],observation=no_space),200,old_token)
    api(alt_path,stale_request,409)
    assert readiness()["observationId"]!=report["observationId"] and not readiness().get("requote")
    print("PASS fresh monitor observation, restricted audit view and stale estimate refusal",flush=True)
    screen(auditor=auditor,trial=initial,preflight="capacity")
    if os.getenv("DG_WORK_UI")=="1":
        assert readiness()["requote"] and api(ledger)["own"]==initial
    next_quote=api(ledger+"/"+first["attempt"]+"/capacity-quote",dict(refresh=initial_refresh))
    assert readiness(auditor)["requote"]==next_quote["id"] and not readiness().get("observationId")
    assert next_quote["selected"]=="X" and next_quote["capacityBasis"]["attempt"]==first["attempt"]
    alternate_rows={row["id"]:row for row in next_quote["rows"]}
    assert alternate_rows["Y"]["excluded"]=="capacity"
    assert alternate_rows["W"]["excluded"]=="initiallyIneligible" and alternate_rows["W"]["totalYen"]==17
    assert alternate_rows["V"]["excluded"]=="machineChanged" and alternate_rows["V"]["totalYen"]==18
    before_switch=api(ledger)
    assert before_switch["own"]==initial and before_switch["balance"]["reserved"]==15
    print("PASS initial Azure replacement needs the monitor report, edited availability alone cannot switch",flush=True)
    def reject_stale_replacement(quote, state):
        binding, _ = candidate("aws",quote)
        binding["replaces"] = first["attempt"]
        stack.bind(name,binding)
        try:
            assert readiness()["state"]==state
            api(ledger,hold(binding),409)
            balance=api(ledger)
            assert balance["own"]==initial and balance["balance"]["reserved"]==15
            assert api(ledger+"/history")["total"]==1
            assert api(prices+"/"+quote["id"],actor=auditor)==quote
            api(ledger+"/"+binding["attempt"],expect=404)
        finally:
            stack.bind(name,first)
        print("PASS",state,"observation cannot replace the reservation, old quote remains auditable",flush=True)
        challenge=api("/recovery-ready",first_probe,200,old_token)
        renewed=dict(no_space,observed=challenge["issued"])
        api("/recovery-ready",dict(first_probe,challenge=challenge["challenge"],observation=renewed),200,old_token)
        refreshed=api(alt_path,dict(refresh=initial_refresh,observationId=readiness()["observationId"]))
        assert refreshed["id"]!=quote["id"] and refreshed["selected"]=="X"
        return refreshed
    stack.compose(name,"restart","web")
    stack.compose(name,"up","--wait","--no-recreate","web")
    next_quote=reject_stale_replacement(next_quote,"restarted")
    time.sleep(readiness()["remainingMs"]/1000+.2)
    next_quote=reject_stale_replacement(next_quote,"expired")
    second, middle_token = candidate("aws",next_quote)
    second["replaces"] = first["attempt"]
    api(ledger,hold(second),409)
    api(ledger,dict(hold(second),monitorRun=None),409)
    for invalid in (dict(replaces=None),dict(run=first["run"]),dict(tokenHash=first["tokenHash"].upper()),
                    dict(provider="gcp"),dict(issue=other),dict(region="elsewhere"),dict(until=start.isoformat())):
        bad = dict(second,**invalid)
        stack.bind(name,bad)
        api(ledger,hold(bad),409)
        assert api(ledger)["own"]==initial
    print("PASS binding required, downgrade, identity reuse, wrong issue, scope and expiry denied",flush=True)
    stack.bind(name,second)
    replacement = api(ledger,hold(second))
    assert replacement["heldYen"]==20 and replacement["monitorRun"]==second["run"]
    assert replacement["state"]=="held" and replacement["scope"]["id"]=="X"
    after_switch=api(ledger)
    assert after_switch["own"]==replacement and after_switch["balance"]["reserved"]==20
    assert api(ledger,hold(second))==replacement
    assert api(ledger+"/"+first["attempt"])["state"]=="void"
    assert readiness(auditor,1)["state"]=="history" and readiness() is None
    print("PASS monitored replacement ranks candidates eligible in the initial quote with unchanged hardware",flush=True)
    def available(scope,issued=None):
        return dict(scope=scope,observed=issued or now().isoformat(),availableVms=1,quotaVms=1,
                    checks=sample_launch_checks())
    check=api(prices,sample)
    assert check["selected"]=="X"
    second_path=ledger+"/"+second["attempt"]
    options={k:second[k] for k in ("attempt","run","region","provider")}
    options.update(refresh=check["id"],token=middle_token,pin=stack.pin,port=stack.port)
    if os.getenv("DG_WORK_UI")=="1":
        request={k:options[k] for k in ("attempt","run","region","provider","refresh")}
        for condition,checks in (("unknown",None),("recovery-window",sample_launch_checks(workSeconds=571)),
                                 ("expires",sample_launch_checks())):
            challenge=api("/recovery-ready",request,200,middle_token)
            seen=dict(available(replacement["scope"],challenge["issued"]),quotaVms=0,checks=checks)
            api("/recovery-ready",dict(request,challenge=challenge["challenge"],observation=seen),200,middle_token)
            screen(auditor=auditor,trial=replacement,preflight=condition)
        assert readiness()["state"]=="expired" and not readiness().get("observationId")
        api(second_path+"/capacity-quote",dict(refresh=check["id"]),409)
    def unexpected():
        raise AssertionError("Sent before capacity confirmation")
    unavailable=deepcopy(sample)
    unavailable["offers"][2]["fit"]["capacity"]=False
    unavailable["offers"][3]["fit"]["quota"]=True
    unavailable["offers"][3]["rate"]["computePerMinute"]=21
    unavailable["offers"][4]["fit"]["cpu"]*=2
    temporary=api(prices,unavailable)
    assert temporary["selected"]=="X"
    try:
        with monitored_rehearsal(dict(options,refresh=temporary["id"]),unexpected,lambda s:dict(available(s),quotaVms=0)):
            raise AssertionError("Unexpected ready")
    except CapacityHold as error:
        assert str(error)=="quota"
    exhausted=api(second_path+"/capacity-quote",dict(refresh=temporary["id"]))
    assert exhausted.get("selected") is None and all(row["excluded"] for row in exhausted["rows"])
    assert api(ledger)["own"]==replacement and api(ledger)["balance"]["reserved"]==20
    print("PASS no eligible alternative preserves the current slot and budget",flush=True)
    for reason, values in (("unknown",dict(availableVms=None)),("unknown",dict(quotaVms=None)),("capacity",dict(availableVms=0)),
                           ("quota",dict(quotaVms=0))):
        try:
            with monitored_rehearsal(options,unexpected,lambda s:dict(available(s),**values)):
                raise AssertionError("Unexpected ready")
        except CapacityHold as error:
            assert str(error)==reason
        api(second_path,dict(action="submit",revision=1,refresh=check["id"]),409)
        assert api(ledger)["own"]==replacement
        quote_request=dict(refresh=check["id"])
        if reason=="unknown":
            api(second_path+"/capacity-quote",quote_request,409)
            continue
        alternate=api(second_path+"/capacity-quote",quote_request)
        basis=alternate["capacityBasis"]
        assert basis["attempt"]==second["attempt"] and basis["refresh"]==check["id"]
        assert basis["observation"]["scope"]==replacement["scope"]
        assert basis["observation"]["checks"]==sample_launch_checks()
        assert all(basis["observation"][k]==v for k,v in values.items())
        assert not any(k in json.dumps(basis) for k in ("tokenHash","challenge",middle_token))
        if reason=="capacity":
            superseded=alternate
        assert alternate["selected"]=="Z" and alternate["rows"][0]["excluded"]=="capacity"
        assert next(row for row in alternate["rows"] if row["id"]=="V").get("excluded") is None
        assert api(second_path+"/capacity-quote",quote_request)==alternate
        assert api(prices+"/"+check["id"])==check
    print("PASS unknown holds, zero availability or quota reselects GCP without duplicate or automatic dispatch",flush=True)
    sample["offers"][0]["fit"]["quota"] = False
    third, token = candidate("gcp",alternate)
    third["replaces"] = second["attempt"]
    stale=dict(third,rehearsalQuote=superseded["id"])
    stack.bind(name,stale)
    api(ledger,hold(stale),409)
    for invalid in (dict(tokenHash=first["tokenHash"]),dict(run=first["run"])):
        bad = dict(third,**invalid)
        stack.bind(name,bad)
        api(ledger,hold(bad),409)
    stack.bind(name,third)
    last = api(ledger,hold(third))
    assert last["initialQuote"]==first["rehearsalQuote"] and last["heldYen"]==30
    assert api(ledger)["balance"]["reserved"]==30
    print("PASS Azure to AWS to GCP, original monitor cannot return, single reservation",flush=True)
    screen(held=third["attempt"])
    path = ledger+"/"+third["attempt"]
    refresh = api(prices,sample)["id"]
    send = dict(action="dispatch",revision=1,run=third["run"],refresh=refresh)
    stack.bind(name,dict(third,tokenHash=first["tokenHash"]))
    api(path,send,409)
    stack.bind(name,third)
    api(path,send,409)
    scope={k:third[k] for k in ("attempt","run","region","provider")}
    probe=dict(scope,refresh=refresh)
    route="/recovery-ready"
    api(route,probe,403,old_token)
    api(route,dict(probe,run=first["run"]),403,token)
    api(route,dict(probe,refresh=first["rehearsalQuote"]),409,token)
    def probe_response(request):
        challenge=api(route,request,200,token)
        assert challenge["scope"]==last["scope"]
        return dict(request,challenge=challenge["challenge"],observation=available(last["scope"],challenge["issued"]))
    response=probe_response(probe)
    api(route,dict(probe,challenge=str(uuid4())),409,token)
    api(path,send,409)
    observed=response.pop("observation")
    api(route,response,400,token)
    for bad, status in ((dict(availableVms=-1),400),(dict(observed=start.isoformat()),409),
                        (dict(observed=(now()+timedelta(hours=1)).isoformat()),409),
                        (dict(scope=initial["scope"]),409)):
        api(route,dict(response,observation=dict(observed,**bad)),status,token)
    response["observation"]=observed
    api(route,response,204,token)
    api(route,response,409,token)
    api(path,send,409)
    detail=prices+"/"+refresh+"?withTrial=true"
    confirm=ledger+"/confirmation"
    consent=api(detail)["confirmation"]
    def target(actor=None):
        row=api(ledger+"/history",actor=actor)["items"][0]
        assert row["trial"]["attempt"]==third["attempt"]
        return row.get("confirmationTarget")
    assert target()==dict(refresh=refresh,confirmed=False)
    assert not target(auditor)
    expensive=json.loads(json.dumps(sample))
    expensive["offers"][2]["rate"]["computePerMinute"]=40
    over=api(prices,expensive)
    assert over["selected"]=="Z" and over["rows"][2]["upperYen"]>last["heldYen"]
    assert api(prices+"/"+over["id"]+"?withTrial=true")["monitoredRefresh"]
    api(confirm,dict(consent,refresh=over["id"]),409)
    assert target()==dict(refresh=refresh,confirmed=False)
    for override in (dict(issue=other),dict(run=first["run"]),dict(attempt=second["attempt"]),
                     dict(issueRevision=2),dict(action="withdraw")):
        api(confirm,dict(consent,**override),409)
    if os.getenv("DG_WORK_UI")=="1":
        screen(approve=refresh)
    else:
        api(confirm,consent)
    undo=api(detail)["confirmation"]
    assert undo["action"]=="withdraw"
    shorter=json.loads(json.dumps(sample))
    shorter["offers"][2].update(seconds=59,upperSeconds=59)
    newer=api(prices,shorter)["id"]
    assert target()==dict(refresh=refresh,confirmed=True) and not target(auditor)
    assert api(prices+"/"+newer+"?withTrial=true")["monitoredRefresh"]
    shorter_probe=dict(probe,refresh=newer)
    result=api(route,probe_response(shorter_probe),200,token)
    assert result=={"reason":"recovery-window"}
    print("PASS recovery limit comes from the refreshed 59-second offer, not the original 60 seconds",flush=True)
    api(confirm,consent,409)
    api(path,send,409)
    def ready(quote):
        request=dict(probe,refresh=quote)
        api(route,probe_response(request),204,token)
    ready(refresh)
    next_consent=api(confirm,undo)["confirmation"]
    assert target()==dict(refresh=newer,confirmed=False)
    api(path,send,409)
    api(confirm,consent,409)
    api(confirm,next_consent)
    api(path,send,409)
    ready(refresh)
    api(root+"/issues/"+issue,dict(revision=1,fields=dict(title="C05 changed")),method="PUT")
    api(path,send,409)
    revised=api(detail)["confirmation"]
    assert revised["issueRevision"]==2 and revised["action"]=="confirm"
    api(confirm,revised)
    another=api(prices,sample)["id"]
    ready(another)
    api(path,dict(send,refresh=another),409)
    ready(refresh)
    stack.compose(name,"restart","web")
    stack.compose(name,"up","--wait","--no-recreate","web")
    assert readiness()["state"]=="restarted" and readiness()["remainingMs"]==0
    api(path,send,409)
    api(route,response,409,token)
    ready(refresh)
    api(path,send,409)
    assert api(detail)["confirmation"]["action"]=="confirm"
    assert target()==dict(refresh=another,confirmed=False)
    print("PASS latest eligible quote, confirmed quote pinned, withdrawal, restart and auditor isolation",flush=True)
    api(confirm,api(detail)["confirmation"])
    api(path,send,409)
    api(root+"/journal",expect=403)
    actions=[r["entry"]["action"] for r in api(root+"/journal",actor=auditor)["rows"]]
    assert "cloud.rehearsal.confirm" in actions and "cloud.rehearsal.withdraw" in actions
    print("PASS monitored consent bound to issue revision, exact quote, new probe, restart and withdrawal",flush=True)
    assert api(prices+"/"+superseded["id"])==superseded
    assert api(prices+"/"+alternate["id"])==alternate
    config=dict(probe,token=token,pin=stack.pin,port=stack.port)
    submissions=[]
    def no_delete(scope):
        return dict(available(scope),checks=sample_launch_checks(canDelete=False))
    def refused_dispatch():
        result=api(path,send)
        raise AssertionError("Missing recovery permission allowed simulated dispatch: "+result["state"])
    try:
        with monitored_rehearsal(config,refused_dispatch,no_delete):
            raise AssertionError("Missing recovery permission accepted")
    except CapacityHold as error:
        assert str(error)=="permission"
    assert api(path)==last
    denied=readiness(auditor)
    assert denied["reason"]=="permission" and denied["checks"]["canDelete"] is False
    screen(auditor=auditor,trial=last,preflight="permission")
    print("PASS independent monitor prevents dispatch without delete permission",flush=True)
    ready(refresh)
    def blocked(reason,checks,capacity=1):
        response=probe_response(probe)
        sample=response["observation"]
        sample["availableVms"]=capacity
        if checks is None:
            del sample["checks"]
        else:
            sample["checks"]=checks
        assert api(route,response,200,token)=={"reason":reason},sample
        api(path,send,409)
        api(path+"/capacity-quote",dict(refresh=refresh),409)
        assert api(path)==last
    blocked("unknown",None,0)
    for field in sample_launch_checks():
        checks=sample_launch_checks()
        del checks[field]
        blocked("unknown",checks)
    for field in ("canCreate","canInspect","canDelete"):
        blocked("permission",sample_launch_checks(**{field:False}),0)
    for work,recovery in ((0,30),(1,29),(31,30),(30,31),(2147483647,30),(1,2147483647)):
        blocked("recovery-window",sample_launch_checks(workSeconds=work,recoverySeconds=recovery))
    blocked("recovery-window",sample_launch_checks(recoverySeconds=29),0)
    assert readiness()["minRecoverySeconds"]==30
    assert not readiness().get("observationId")
    assert api(ledger)["balance"]["reserved"]==last["heldYen"]
    entries=[r["entry"] for r in api(root+"/journal/export",actor=auditor,method="POST")["rows"]]
    notices=[e for e in entries if e["target"]==third["attempt"] and e["action"].startswith("cloud.rehearsal.monitor.")]
    assert all(any(e["action"]=="cloud.rehearsal.monitor."+reason and refresh.replace("-","") in e["outcome"]
                   for e in notices) for reason in ("permission","unknown","recovery-window","ready"))
    assert any("delete=False" in e["outcome"] for e in notices)
    assert any("work=31 recovery=30 upper=60" in e["outcome"] for e in notices)
    assert token not in json.dumps(notices)
    print("PASS missing checks, all permissions, recovery interval, overflow, budget, no reroute and audit",flush=True)
    try:
        with monitored_rehearsal(dict(config,pin="0"*64),lambda: submissions.append("unexpected"),available):
            raise AssertionError("Accepted wrong server")
    except RuntimeError as error:
        assert str(error)=="Monitor stopped"
    assert not submissions
    def interrupted():
        submissions.append("interrupted")
        raise InterruptedError("cancelled before sending")
    try:
        with monitored_rehearsal(config,interrupted,available) as (_, state):
            assert state=="unknown"
            raise InterruptedError("stop observer")
    except InterruptedError as error:
        assert str(error)=="stop observer"
    assert submissions==["interrupted"]
    time.sleep(15.2)
    assert readiness()["state"]=="expired" and readiness()["remainingMs"]==0
    api(path,send,409)
    assert api(path)==last
    print("PASS no response, wrong identity, stale refresh, replay, restart and stopped monitor",flush=True)
    alert = dict(attempt=third["attempt"],run=third["run"],region="test",provider="gcp",
                 reason="cleanup-failed",remaining=["Disk"],elapsedSeconds=1,at=now().isoformat())
    for prior in (old_token,middle_token):
        api("/recovery-alerts",alert,403,prior)
    stack.bind(name,dict(third,tokenHash=first["tokenHash"]))
    api("/recovery-alerts",alert,409,old_token)
    stack.bind(name,third)
    def submit():
        submissions.append("sent")
        assert api(path,send)["state"]=="submitted"
        raise TimeoutError("lost response after commit")
    if os.getenv("DG_MONITOR_RELAY")=="1":
        from rehearsal_alerts_test import outage
        outage(config,submit,available,name,root,path,ledger,last["heldYen"])
        assert submissions==["interrupted","sent"]
        return
    restore=os.getenv("DG_MONITOR_BLOCKED_RESTORE")=="1"
    blocked_gap=restore or os.getenv("DG_MONITOR_BLOCKED_GAP")=="1"
    no_report=os.getenv("DG_MONITOR_NO_REPORT")=="1"
    if blocked_gap or no_report or os.getenv("DG_MONITOR_SILENT")=="1":
        api(route,dict(probe_response(probe),watchSilence=True),204,token)
        pulse="/recovery-progress"
        api(pulse,dict(scope,observed=now().isoformat()),409,token)
        assert api(path,send)["state"]=="submitted"
        start=time.monotonic()
        api(pulse,dict(scope,observed=now().isoformat()),403,old_token)
        api(pulse,dict(scope,observed=(now()+timedelta(seconds=60)).isoformat()),409,token)
        if blocked_gap:
            api("/recovery-alerts",dict(alert,at=now().isoformat()),204,token)
            assert api(path)["state"]=="blocked"
            started_scan=time.monotonic()
            first=now().isoformat()
            api(pulse,dict(scope,observed=first),204,token)
            if restore:
                restore_watch(third)
            else:
                stack.compose(name,"restart","web")
                stack.compose(name,"up","--wait","--no-recreate","web")
                time.sleep(max(0,started_scan+83-time.monotonic()))
            def close(first_empty,status):
                stamp=now().isoformat()
                api("/recovery-alerts",dict(scope,at=stamp,elapsedSeconds=int(time.monotonic()-start),
                    reason="closed",firstEmpty=first_empty,observed=stamp,remaining=[],creationSettled=True),status,token)
            close(first,409)
            held=api(ledger)
            assert api(path)["state"]=="blocked" and held["busy"] and held["balance"]["reserved"]==last["heldYen"]
            api(path,send,409)
            if restore:
                print("PASS encrypted restore retains the blocked reservation without the prior empty scan",flush=True)
            else:
                events=[r["entry"]["action"] for r in api(root+"/journal",actor=auditor)["rows"]]
                assert events.count("recovery.inventory-stale")==1
                screen(auditor=auditor,trial=api(path),warning="照会が60秒以上途絶")
                print("PASS previously blocked reservation rejects stale empty evidence across restart",flush=True)
            renewed=now().isoformat()
            delayed=(datetime.fromisoformat(renewed)-timedelta(milliseconds=1)).isoformat()
            api(pulse,dict(scope,observed=renewed),204,token)
            api(pulse,dict(scope,observed=renewed),409,token)
            api("/recovery-alerts",dict(alert,at=now().isoformat(),observed=delayed),204,token)
            close(first,409)
            close(renewed,409)
            assert api(ledger)["busy"]
            time.sleep(30.2)
            close(first,409)
            close((datetime.fromisoformat(renewed)+timedelta(milliseconds=1)).isoformat(),409)
            close(renewed,204)
            released=api(ledger)
            assert api(path)["state"]=="pending" and not released["busy"]
            assert released["balance"]["reserved"]==0 and released["balance"]["pending"]==last["heldYen"]
            print("PASS only two fresh empty scans release the reservation")
            return
        if not no_report:
            time.sleep(20)
            sample=dict(scope,observed=now().isoformat())
            api(pulse,sample,204,token)
            api(pulse,sample,409,token)
        else:
            sample=dict(scope,observed=now().isoformat())
        stack.compose(name,"restart","web")
        stack.compose(name,"up","--wait","--no-recreate","web")
        time.sleep(max(0,start+(69 if no_report else 85)-time.monotonic()))
        def timer_events():
            return [r["entry"]["action"] for r in api(root+"/journal",actor=auditor)["rows"]]
        assert api(path)["state"]=="blocked"
        events=timer_events()
        assert events.count("recovery.deadline")==1 and "recovery.inventory-stale" not in events
        while "recovery.inventory-stale" not in timer_events():
            assert time.monotonic()<start+110,"missing server fallback"
            time.sleep(1)
        assert api(ledger)["busy"]
        api(path,send,409)
        stamp=now().isoformat()
        api("/recovery-alerts",dict(scope,at=stamp,elapsedSeconds=100,reason="closed",
            firstEmpty=sample["observed"],observed=stamp,remaining=[],creationSettled=True),409,token)
        events=timer_events()
        assert events.count("recovery.deadline")==events.count("recovery.inventory-stale")==1
        print("PASS server retains progress across restart and independently detects deadline and silence")
        return
    stalled=os.getenv("DG_MONITOR_STALL")=="1"
    if stalled or os.getenv("DG_MONITOR_KILL")=="1":
        from subprocess import Popen
        from unittest.mock import patch
        children=[]
        def tracked(command,**kwargs):
            if stalled:
                fixture="""
import sys,json,time
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1]).parent))
import rehearsal_monitor as monitor
def stall(scope,scans,post,progress):
    next(scans)
    print('observing',flush=True)
    time.sleep(90)
monitor.observe_inventory=stall
monitor.run(json.loads(sys.stdin.readline()),sys.stdin)
"""
                command=[command[0],'-I','-c',fixture,command[2]]
            child=Popen(command,**kwargs)
            children.append(child)
            return child
        try:
            with patch("rehearsal_monitor.subprocess.Popen",side_effect=tracked):
                with monitored_rehearsal(config,submit,available) as (scan,state):
                    assert state=="unknown"
                    assert scan(dict(scope,remaining=[],complete=True,creationSettled=True))=="observing"
                    assert len(children)==1
                    if not stalled:
                        children[0].kill()
                        children[0].wait(timeout=5)
                    try:
                        until=time.monotonic()+(66 if stalled else 5)
                        while True:
                            events=[r["entry"]["action"] for r in api(root+"/journal",actor=auditor)["rows"]]
                            if "recovery.monitor-unreachable" in events:
                                break
                            assert time.monotonic()<until,"missing observer loss alert"
                            time.sleep(.5)
                        assert api(path)["state"]=="blocked"
                        if stalled:
                            assert children[0].poll() is None
                        assert events.count("recovery.monitor-unreachable")==1
                    finally:
                        if children[0].poll() is None:
                            children[0].kill()
                            children[0].wait(timeout=5)
        except RuntimeError as error:
            assert str(error)=="Monitor did not confirm closure"
        else:
            raise AssertionError("monitor death confirmed closure")
        assert submissions==["interrupted","sent"] and api(ledger)["busy"]
        stack.compose(name,"restart","web")
        stack.compose(name,"up","--wait","--no-recreate","web")
        api(path,send,409)
        assert api(path)["state"]=="blocked" and api(ledger)["busy"]
        print("PASS", "stalled" if stalled else "killed", "monitor blocks without further scans, survives restart and prevents resend")
        return
    if os.getenv("DG_MONITOR_ABORT")=="1":
        try:
            with monitored_rehearsal(config,submit,available) as (scan,state):
                assert state=="unknown"
                assert scan(dict(scope,remaining=[],complete=True,creationSettled=True))=="observing"
                raise InterruptedError("inventory producer stopped")
        except InterruptedError as error:
            assert str(error)=="inventory producer stopped"
        assert submissions==["interrupted","sent"]
        assert api(path)["state"]=="blocked", "input interrupt lost its alert"
        assert api(ledger)["busy"]
        def latest_break():
            return api(ledger+"/history",actor=auditor)["items"][0]["lastInterruption"]
        warning=latest_break()
        assert warning["reason"]=="invalid-input" and warning["remaining"]==["Unknown"]
        stack.compose(name,"restart","web")
        stack.compose(name,"up","--wait","--no-recreate","web")
        api(path,send,409)
        assert api(path)["state"]=="blocked" and api(ledger)["busy"] and latest_break()==warning
        screen(auditor=auditor,trial=api(path),warning="照会結果が不完全")
        print("PASS input interruption after lost submission reply blocks once, survives restart and prevents resend")
        return
    with monitored_rehearsal(config,submit,available) as (scan, state):
        assert state=="unknown"
        api(route,probe,409,token)
        stack.compose(name,"restart","web")
        stack.compose(name,"up","--wait","--no-recreate","web")
        api(path,send,409)
        inventory=dict(scope,remaining=[],complete=True,creationSettled=True)
        if os.getenv("DG_MONITOR_FIRST_GAP")=="1":
            assert api(path)["state"]=="submitted"
            time.sleep(61)
            assert api(path)["state"]=="blocked" and api(ledger)["busy"]
            assert scan(inventory)=="uncertain"
            assert api(path)["state"]=="blocked" and api(ledger)["busy"]
            print("PASS first inventory timeout blocks before any scan despite lost submission reply",flush=True)
        if os.getenv("DG_MONITOR_INVALID")=="1":
            if os.getenv("DG_MONITOR_FIRST_GAP")!="1":
                assert api(path)["state"]=="submitted"
            assert scan(inventory)=="observing"
            assert scan({k:v for k,v in inventory.items() if k!="remaining"})=="uncertain"
            assert api(path)["state"]=="blocked" and api(ledger)["busy"]
            assert scan(dict(inventory,remaining=["private-id"]))=="uncertain"
            assert api(path)["state"]=="blocked" and api(ledger)["busy"]
            print("PASS malformed inventory blocks the reservation and keeps the observer alive",flush=True)
        if os.getenv("DG_MONITOR_GAP")=="1":
            assert scan(inventory)=="observing"
            time.sleep(61)
            assert api(path)["state"]=="blocked" and api(ledger)["busy"]
            assert api(ledger+"/history",actor=auditor)["items"][0]["lastInterruption"]["reason"]=="inventory-stale"
            assert scan(inventory)=="uncertain"
            assert api(path)["state"]=="blocked" and api(ledger)["busy"]
            print("PASS 60s silent pipe blocks before resumption and discards prior empty scan",flush=True)
        assert scan(dict(inventory,remaining=["Disk"]))=="blocked"
        assert api(path)["state"]=="blocked"
        def interruption():
            return api(ledger+"/history",actor=auditor)["items"][0]["lastInterruption"]
        disk=interruption()
        assert disk["remaining"]==["Disk"] and disk["reason"]=="resources-present"
        screen(auditor=auditor,trial=api(path),warning="残存資源を検出")
        api(path,dict(action="released",revision=3),409)
        assert scan(inventory)=="observing"
        assert scan(dict(inventory,complete=False))=="uncertain"
        assert interruption()["reason"]=="invalid-input"
        screen(auditor=auditor,trial=api(path),warning="照会結果が不完全")
        assert scan(inventory)=="observing"
        assert scan(inventory)=="observing"
        assert api(ledger)["busy"]
        time.sleep(30.2)
        assert scan(inventory)=="closed"
    assert submissions==["interrupted","sent"]
    assert api(path)["state"]=="pending"
    final = api(path,dict(action="settle",revision=4,actualYen=23))
    assert final["state"]=="settled" and api(ledger)["balance"]["remaining"]==2977
    assert target() is None
    history = api(ledger+"/history")
    assert all(not row.get("lastInterruption") for row in history["items"])
    assert history["total"]==3 and old_token not in json.dumps(history)
    archived, previous, initial = api(ledger+"/history?withRecovery=true", actor=auditor)["items"]
    assert archived["trial"]["attempt"] == final["attempt"]
    assert archived["recoveryTiming"]["elapsedSeconds"] >= 30
    assert all(item.get("recoveryTiming") is None for item in (initial,previous))
    assert previous["recoveryWarnings"] == initial["recoveryWarnings"] == []
    reasons = [w["reason"] for w in archived["recoveryWarnings"]]
    assert reasons.count("resources-present") == reasons.count("invalid-input") == 1
    assert "cleanup-failed" not in reasons
    assert len(reasons) == len(set(reasons)) and "closed" not in reasons
    print("PASS warnings preserved once per reason and isolated from both superseded reservations")
    for item in history["items"]:
        archived=item["readiness"]
        assert archived["state"]=="history" and not archived.get("observationId") and archived["remainingMs"]==0
    print("PASS restart, duplicate dispatch and old credential rejected, new monitor closes and settles")
    if os.getenv("DG_WORK_UI")=="1":
        screen(auditor=auditor,refresh=check["id"],trial=final)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    os.environ["DEMIGLACE_PORT"]="0"
    if os.getenv("DG_MONITOR_RELAY")=="1":
        # The monitor must reach the original pinned endpoint after the database restarts.
        import socket
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            os.environ["DEMIGLACE_PORT"]=str(sock.getsockname()[1])
    try:
        stack.compose(stack.source,"up","--build","--wait","--wait-timeout","90")
        try:
            exercise()
        finally:
            if os.getenv("DG_MONITOR_BLOCKED_RESTORE")=="1":
                stack.compose(stack.target,"down","-v")
    finally:
        stack.compose(stack.source,"down","-v","--rmi","local")
