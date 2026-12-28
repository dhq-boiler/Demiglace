"""Local rehearsal worker. Consume synthetic scans over a private pipe, never a cloud endpoint."""
from datetime import datetime, timezone
from contextlib import contextmanager
from pathlib import Path
from queue import Empty, Queue
from threading import Thread, Timer
import hashlib
import http.client
import json
import ssl
import subprocess
import sys
import time


class CapacityHold(RuntimeError):
    pass


class ReportedStop(ValueError):
    exit_code = 20


def heartbeat_scans(scans):
    # Only the observation loop may signal liveness while waiting for inventory.
    lines = Queue(maxsize=1)
    def receive():
        line = None
        try:
            line = next(scans, None)
        finally:
            lines.put(line)

    while True:
        Thread(target=receive, daemon=True).start()
        while True:
            try:
                line = lines.get(timeout=10)
                break
            except Empty:
                print("heartbeat", flush=True)
        if line is None:
            return
        yield line


def watch_observer(child, config, started, progress):
    # A producer can be idle indefinitely, so waiting for its next write misses a dead observer.
    while True:
        remaining = max(started, progress()) + 60 - time.monotonic()
        if remaining <= 0:
            code = child.poll()
            break
        try:
            code = child.wait(timeout=remaining)
            break
        except subprocess.TimeoutExpired:
            continue
    if code in (0, ReportedStop.exit_code):
        return
    try:
        _, post = recovery_client(config)
        post("recovery-alerts", dict(at=datetime.now(timezone.utc).isoformat(),
             elapsedSeconds=int(time.monotonic()-started), reason="monitor-unreachable", remaining=["Unknown"]))
    except Exception:
        print("Monitor loss alert not confirmed", file=sys.stderr, flush=True)


@contextmanager
def monitored_rehearsal(config, submit, check_capacity):
    """Start the loopback observer, submit once, then feed it synthetic inventory."""
    command = [sys.executable, "-I", str(Path(__file__).resolve())]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
        replies = Queue()
        watcher = None
        last_progress = time.monotonic()

        def read_replies():
            nonlocal last_progress
            for line in child.stdout:
                last_progress = time.monotonic()
                if line.strip() != "heartbeat":
                    replies.put(line.strip())
            replies.put(None)

        reader = Thread(target=read_replies, daemon=True)
        reader.start()

        def exchange(data):
            child.stdin.write(json.dumps(data)+"\n")
            child.stdin.flush()
            result = replies.get(timeout=14)
            if result is None:
                raise RuntimeError("Monitor stopped")
            return result

        try:
            scope = json.loads(exchange(config))
            answer = exchange(check_capacity(scope))
            if answer in ("capacity","quota","unknown","permission","recovery-window"):
                raise CapacityHold(answer)
            if answer!="ready" or child.poll() is not None:
                raise RuntimeError("Monitor not ready")
            observer_config = config.copy()
            started = time.monotonic()
            # Never retry a submission whose response might have been lost.
            try:
                try:
                    submit()
                    state = "submitted"
                except (OSError, http.client.HTTPException):
                    state = "unknown"
                finally:
                    # The server cannot accept a warning against an unsubmitted reservation.
                    watcher = Thread(target=watch_observer, args=(child,observer_config,started,lambda: last_progress), daemon=True)
                    watcher.start()
                yield exchange, state
            finally:
                # Killing the observer here would discard its incomplete-inventory alert.
                try:
                    child.stdin.close()
                except OSError:
                    pass
                try:
                    child.wait(timeout=14)
                except subprocess.TimeoutExpired:
                    pass
            if child.returncode!=0:
                raise RuntimeError("Monitor did not confirm closure")
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
            reader.join(timeout=2)
            if watcher is not None:
                watcher.join(timeout=16)


def recovery_client(config):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    scope = {field:config[field] for field in ("attempt","run","region","provider")}

    def post(route, body, expected=204):
        connection = http.client.HTTPSConnection("127.0.0.1",config["port"],context=context,timeout=5)
        try:
            connection.connect()
            pin = hashlib.sha256(connection.sock.getpeercert(binary_form=True)).hexdigest()
            if pin != config["pin"].lower():
                raise ValueError("Unexpected server certificate")
            connection.request("POST","/api/projects/"+route,json.dumps({**scope,**body}),
                               {"Authorization":"Bearer "+config["token"],"Content-Type":"application/json"})
            response = connection.getresponse()
            if response.status == 200 and expected == 204 and route=="recovery-ready":
                return json.load(response)["reason"]
            if response.status != expected:
                raise ValueError("Monitor request rejected")
            if expected == 200:
                return json.load(response)
        finally:
            connection.close()

    return scope, post


def run(config, scans):
    scope, post = recovery_client(config)
    probe = dict(refresh=config["refresh"])
    challenge = post("recovery-ready",probe,200)
    print(json.dumps(challenge["scope"]), flush=True)
    observation = json.loads(next(scans))
    reason = post("recovery-ready",dict(probe,challenge=challenge["challenge"],observation=observation,watchSilence=True))
    if reason:
        print(reason,flush=True)
        return
    print("ready",flush=True)
    observe_inventory(scope, heartbeat_scans(scans), post,
                      lambda stamp: post("recovery-progress",dict(observed=stamp)))


RESOURCE_KINDS = frozenset(("Vm","Disk","NetworkInterface","Address","Snapshot","Unknown"))


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields)!=len(pairs):
        raise ValueError("Ambiguous inventory")
    return fields


def observe_inventory(scope, scans, post, progress=None):
    started = time.monotonic()
    # Submission can succeed without a reply, so waiting for its acknowledgement leaves a blind spot.
    previous = started
    first = None
    scans = iter(scans)
    while True:
        alarms = []
        def warn():
            try:
                post("recovery-alerts",dict(at=datetime.now(timezone.utc).isoformat(),
                     elapsedSeconds=int(time.monotonic()-started),reason="inventory-stale",remaining=["Unknown"]))
                alarms.append(True)
            except Exception as exc:
                alarms.append(exc)

        # The pipe can stay open indefinitely after the producer stops sending scans.
        timer = Timer(max(0,60-(time.monotonic()-previous)),warn)
        timer.start()
        try:
            try:
                line = next(scans,None)
            except (OSError,UnicodeError):
                line = None
        finally:
            timer.cancel()
            timer.join()
        if alarms and alarms[0] is not True:
            raise alarms[0]
        tick = time.monotonic()
        stamp = datetime.now(timezone.utc).isoformat()
        report = dict(at=stamp,elapsedSeconds=int(tick-started),observed=stamp)
        if line is None:
            post("recovery-alerts",dict(report,reason="invalid-input",remaining=["Unknown"]))
            break
        try:
            scan = json.loads(line,object_pairs_hook=unique_fields)
        except (ValueError,RecursionError):
            scan = None
        if isinstance(scan,dict) and any(k in scan and scan[k]!=v for k,v in scope.items()):
            post("recovery-alerts",dict(report,reason="invalid-input",remaining=["Unknown"]))
            raise ReportedStop("Wrong trial")
        stale = bool(alarms) or tick-previous >= 60
        previous = tick
        if stale:
            first = None
            if not alarms:
                post("recovery-alerts",dict(at=stamp,elapsedSeconds=report["elapsedSeconds"],
                                            reason="inventory-stale",remaining=["Unknown"]))
        remaining = scan.get("remaining") if isinstance(scan,dict) else None
        if (not isinstance(remaining,list) or len(remaining)>6 or
                any(not isinstance(kind,str) or kind not in RESOURCE_KINDS for kind in remaining) or
                not scope.keys()<=scan.keys() or scan.get("complete") is not True or
                scan.get("creationSettled") is not True):
            first = None
            post("recovery-alerts",dict(report,reason="invalid-input",remaining=["Unknown"]))
            print("uncertain",flush=True)
        elif remaining:
            first = None
            post("recovery-alerts",dict(report,reason="cleanup-failed",remaining=remaining))
            print("blocked",flush=True)
        elif stale:
            # A scan at the warning timestamp cannot also start the new clean sequence.
            print("uncertain",flush=True)
        elif first is None or tick-first[0]<30:
            if progress:
                progress(stamp)
            first = first or (tick,stamp)
            print("observing",flush=True)
        else:
            post("recovery-alerts",dict(report,reason="closed",remaining=[],creationSettled=True,firstEmpty=first[1]))
            print("closed",flush=True)
            return
    raise ReportedStop("Input stopped before confirmation")


if __name__=="__main__":
    try:
        run(json.loads(sys.stdin.readline()),sys.stdin)
    except ReportedStop:
        sys.exit(ReportedStop.exit_code)
    except Exception:
        sys.exit("Rehearsal monitor stopped without confirmation")
