"""Offline contract for one synthetic guest run. No AWS client or network transport."""
from datetime import datetime, timedelta, timezone
from ipaddress import IPv4Address, IPv4Network
import re
import time
from uuid import UUID

from aws_rates import REGIONS

EXE = r"C:\Work\Demiglace\Fixture.exe"
WINDOW = "Demiglace · 保存テスト"
BUTTON = dict(automationId="SaveFixture", controlType="Button", name="保存")
PRIVATE = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def tunnel(account, region, endpoint, zone, guest_zone, address, submitted, now, deadline):
    ip = IPv4Address(address)
    if (not re.fullmatch("[0-9]{12}", account) or region not in REGIONS or
            not re.fullmatch("eice-[0-9a-f]{17}", endpoint) or zone != guest_zone or
            not re.fullmatch(region+"[a-z]", zone) or not any(ip in net for net in PRIVATE) or
            any(t.utcoffset() != timedelta(0) for t in (submitted, now, deadline)) or
            not submitted <= now < deadline <= submitted+timedelta(minutes=30)):
        raise ValueError("Invalid endpoint binding")
    cutoff = deadline-timedelta(minutes=5)
    # A late connection would otherwise survive the start of cleanup.
    seconds = min(60, int((cutoff-now).total_seconds())-5)
    if seconds < 1:
        raise ValueError("Hand over to recovery")
    expiry = (cutoff-timedelta(seconds=seconds)).replace(microsecond=0)
    if now >= expiry:
        raise ValueError("Expired")
    return dict(Version="2012-10-17", Statement=[dict(
        Effect="Allow", Action="ec2-instance-connect:OpenTunnel",
        Resource=f"arn:aws:ec2:{region}:{account}:instance-connect-endpoint/{endpoint}",
        Condition={
            "NumericEquals":{"ec2-instance-connect:remotePort":8443},
            "IpAddress":{"ec2-instance-connect:privateIpAddress":f"{ip}/32"},
            "NumericLessThanEquals":{"ec2-instance-connect:maxTunnelDuration":seconds},
            "DateLessThan":{"aws:CurrentTime":expiry.isoformat().replace("+00:00","Z")}
        })])


def target(node):
    return (all(node.get(k)==v for k,v in BUTTON.items()) and node.get("isEnabled") is True
            and node.get("isOffscreen") is False and node.get("invoke") is True)


def replay(call, attempt: UUID, clock, cutoff, wait=time.sleep):
    if not isinstance(attempt, UUID) or not attempt.int:
        raise ValueError("Missing attempt")
    sid = str(attempt)

    def send(method, path, **query):
        if clock() >= cutoff:
            raise TimeoutError("Recovery due")
        result = call(method, "/api/"+path, query)
        if clock() >= cutoff:
            raise TimeoutError("Recovery due")
        return result

    app = send("POST", "desktop/session/init", sessionId=sid, executablePath=EXE)
    pid = app.get("processId")
    if (app.get("status")!="initialized" or app.get("sessionId")!=sid or
            app.get("executablePath")!=EXE or type(pid) is not int or pid<=0):
        raise ValueError("Unbound session")
    scope = dict(sessionId=sid, windowTitle=WINDOW)
    tree = send("GET", "desktop/ui-tree", **scope, maxDepth=3, maxChildrenPerNode=10)
    if tree.get("name")!=WINDOW or tree.get("controlType")!="Window":
        raise ValueError("Unexpected window")
    nodes = [tree]
    matches = []
    for node in nodes:
        if node.get("automationId")==BUTTON["automationId"]:
            matches.append(node)
        nodes.extend(node.get("children", []))
        if len(nodes)>64:
            raise ValueError("Unexpected tree")
    if len(matches)!=1 or not target(matches[0]):
        raise ValueError("Ambiguous target")
    since = clock()
    result = send("POST", "desktop/input/invoke", **scope, **BUTTON)
    if (result.get("success") is not True or result.get("method")!="Invoke" or
            not target(result["element"])):
        raise ValueError("Invocation unconfirmed")
    for poll in range(3):
        if poll:
            if clock()+timedelta(seconds=5) >= cutoff:
                break
            wait(5)
        events = send("GET", "eventlog/crashes", since=since.astimezone(timezone.utc).isoformat(),
                      processName="Fixture.exe", take=10)
        # Event provider PID may differ from the crashing PID. Never infer identity from text alone.
        for event in events:
            if (event.get("processId")==pid and event.get("provider")==".NET Runtime" and
                    event.get("eventId")==1026 and
                    since <= datetime.fromisoformat(event["timeCreatedUtc"]) <= clock() and
                    all(fragment in (event.get("message") or "") for fragment in
                        ("Fixture.exe", "System.InvalidOperationException: Draft title is empty.",
                         "Demiglace.Fixture.Program.SaveDraft"))):
                return {"attempt":sid, "status":"matched", "element":"SaveFixture",
                        "exception":"System.InvalidOperationException", "event":1026}
    return {"attempt":sid, "status":"diagnosis-pending"}
