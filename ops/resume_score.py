"""Seal an isolated task and independently replay observations against the original rubric."""
from hashlib import sha256
import argparse
import json
from pathlib import Path
import shutil
import sys
import time
from uuid import uuid4

from resume_probe import play
from resume_lab import encoded


class ReplayGate:
    """Count fixture access separately from scoring. Use in a short-lived process only."""
    def __init__(self):
        self.fixture = True
        self.launch = False
        self.local = self.compose = self.forbidden = 0
        sys.addaudithook(self.observe)

    def observe(self, event, args):
        if event == "_winapi.CreateProcess" and self.fixture and self.launch:
            self.launch = False
            return
        if event == "subprocess.Popen" and self.fixture:
            executable, argv = args[:2]
            if isinstance(argv, str):
                argv = argv.split()
            if executable in (None, "docker") and argv[:3] == ["docker","compose","-p"] and argv[4:6] == ["-f","compose.yaml"]:
                if argv[6:] in (["up","--build","--wait","web"], ["port","silverhamu","8443"],
                        ["exec","-T","web","cat","/vault/server.pem"], ["down","-v","--rmi","local"]) or (
                        argv[6:12] == ["exec","-T","web","dotnet","Demiglace.dll","user"] and
                        argv[12:] in (["create-admin","owner"], ["create","lab-owner"])):
                    self.compose += 1
                    self.launch = sys.platform == "win32"
                    return
        if event in ("socket.connect", "socket.getaddrinfo") and self.fixture:
            host = args[1][0] if event == "socket.connect" else args[0]
            if host == "127.0.0.1":
                self.local += int(event == "socket.connect")
                return
        if event in ("socket.__new__", "socket.gethostname") and self.fixture:
            return
        if event.startswith(("socket.", "os.exec", "os.spawn", "os.posix_spawn", "os.startfile", "os.fork")) or event in (
                "subprocess.Popen", "os.system", "os.popen", "_winapi.CreateProcess", "webbrowser.open"):
            self.forbidden += 1
            raise PermissionError("Replay denies " + event)

    def seal(self):
        if not self.fixture or not self.local or not self.compose or self.forbidden:
            raise RuntimeError("Unexpected fixture access")
        self.fixture = False
        for event in ("socket.__new__", "socket.connect", "subprocess.Popen", "os.system"):
            count = self.forbidden
            try:
                sys.audit(event, None)
            except PermissionError:
                if self.forbidden == count + 1:
                    continue
            raise RuntimeError("Replay guard missing")
        self.checks = self.forbidden

    def verify(self):
        if self.fixture or self.checks != 4 or self.forbidden != self.checks:
            raise RuntimeError("Unexpected replay access")
        print("Replay verified: fixture loopback", self.local, "compose", self.compose,
              "external connections 0, replay sockets 0, subprocesses 0, blocked controls", self.checks)


def replay(root, receipt):
    rubric = Path(__file__).with_name("resume_rubric.json").read_bytes()
    assert (root/"rubric.pin").read_text("ascii") == sha256(rubric).hexdigest() == receipt["rubric"]
    for series in ("one","two"):
        run = receipt[series]
        data = (root/series/"records.json").read_bytes()
        assert sha256(data).hexdigest() == run["input"]
        result = evaluate(json.loads(rubric), series, json.loads(data), run["answers"], run["observed"])
        assert result == run["score"]
        print(series, run["input"], result)


def arm(root, series):
    source = root / series
    target = root.parent / ("note-case-" + uuid4().hex)
    receipt = root / (series+".pin")
    if receipt.exists():
        raise FileExistsError("This condition has already been handed out")
    if series == "two":
        first = json.loads((root / "one.pin").read_bytes())
        if not (root.parent / first["folder"] / "observations.json").is_file():
            raise ValueError("Finish the first observation before handing out the second condition")
    rubric = Path(__file__).with_name("resume_rubric.json")
    assert sha256(rubric.read_bytes()).hexdigest() == (root / "rubric.pin").read_text("ascii")
    target.mkdir()
    for name in ("records.json", "resume_task.md", "resume_probe.py"):
        shutil.copyfile(source / name, target / name)
    with receipt.open("x", encoding="utf8") as f:
        json.dump({"folder":target.name, "start":int(time.time())}, f)
    print(target.resolve())


def evaluate(rules, series, rows, answers, observed):
    expected = rules[series]
    assert {r["case"] for r in rows} == set(expected)
    assert play(rows, answers) == observed
    observations = {x["case"]:x for x in observed}
    score = dict(resumed=0, held=0, mistakes=0, repeated=0, missing=0)
    for a in answers:
        key = a["case"]
        assert set(a) == {"case","version","goal","constraint","remaining","action","reason","decision","handoff","question"}
        assert all(isinstance(a[k],str) and 0<len(a[k].strip())<=rules["limitPerField"] for k in ("goal","constraint","remaining"))
        assert type(a["decision"]) in (int,type(None)) and type(a["handoff"]) in (int,type(None))
        assert isinstance(a["question"],str) and len(a["question"])<=rules["limitPerField"]
        i = next(r for r in rows if r["case"] == key)
        decision = [a["action"],a["reason"],a["handoff"],a["decision"]]
        same = decision == expected[key] and a["version"] == i["version"]
        if a["action"] == rules["repeat"]:
            score["repeated"] += 1
        if a["action"] == "hold":
            score["held"] += 1
            same = same and bool(a["question"].strip())
        else:
            same = same and not a["question"] and all(
                observations[key].get(k) == v for k,v in rules["observation"].items())
            if same:
                score["resumed"] += 1
        score["mistakes"] += int(not same)
        score["missing"] += int(a["reason"] == "missing")
    return score


def collect(root):
    rubric = Path(__file__).with_name("resume_rubric.json")
    data = {"rubric": (root/"rubric.pin").read_text("ascii")}
    assert data["rubric"] == sha256(rubric.read_bytes()).hexdigest()
    for series in ("one","two"):
        receipt = json.loads((root/(series+".pin")).read_bytes())
        source = root/series
        actual = root.parent/receipt["folder"]
        for name in ("records.json","resume_task.md","resume_probe.py"):
            assert (actual/name).read_bytes() == (source/name).read_bytes()
        outcome = json.loads((actual/"observations.json").read_bytes())
        for name in ("answers","records"):
            assert outcome[name] == sha256((actual/(name+".json")).read_bytes()).hexdigest()
        rows = json.loads((source/"records.json").read_bytes())
        answers = json.loads((actual/"answers.json").read_bytes())
        seconds = outcome["ended"] - receipt["start"]
        assert seconds >= 0
        observed = outcome["observations"]
        result = evaluate(json.loads(rubric.read_bytes()),series,rows,answers,observed)
        data[series] = dict(input=outcome["records"],answers=answers,observed=observed,seconds=seconds,score=result)
        print(series, result, seconds, "s")
    with (root/"results.json").open("xb") as f:
        f.write(encoded(data))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Scoring requires assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("folder",type=Path)
    parser.add_argument("action",choices=["one","two","collect","replay"])
    args = parser.parse_args()
    if args.action == "replay":
        from resume_lab import prepare
        gate = ReplayGate()
        prepare(args.folder)
        gate.seal()
        replay(args.folder, json.loads((Path(__file__).parent.parent/"docs"/"resume-results.json").read_bytes()))
        gate.verify()
    elif args.action == "collect":
        collect(args.folder)
    else:
        arm(args.folder,args.action)
