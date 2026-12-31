"""Replay the recorded, fresh-agent exercise with a newly generated pair of local projects."""
import copy
from hashlib import sha256
import json
from pathlib import Path
import tempfile

from resume_lab import prepare
from resume_score import evaluate, ReplayGate, replay
from resume_probe import play


def main():
    ops = Path(__file__).parent
    receipt = json.loads((ops.parent/"docs"/"resume-results.json").read_bytes())
    rules = (ops/"resume_rubric.json").read_bytes()
    assert receipt["rubric"] == sha256(rules).hexdigest()
    rules = json.loads(rules)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)/"exercise"
        guard = ReplayGate()
        prepare(root)
        guard.seal()
        replay(root, receipt)
        altered = copy.deepcopy(receipt)
        altered["one"]["input"] = "0"*64
        try:
            replay(root, altered)
        except AssertionError:
            pass
        else:
            raise AssertionError("replaced input accepted")
        assert (root/"rubric.pin").read_text("ascii") == receipt["rubric"]
        for name in ("one","two"):
            folder = root/name
            assert {p.name for p in folder.iterdir()} == {"records.json","resume_task.md","resume_probe.py"}
            data = (folder/"records.json").read_bytes()
            run = receipt[name]
            assert sha256(data).hexdigest() == run["input"]
            rows = json.loads(data)
            assert len(rows)==4 and all(set(row)=={"type","title","body","expected","context","version","case"} for row in rows)
            assert all(x not in data for x in (b"PRIVATE_ANSWER",b"transcript",b"credential",b"rubric",b"sourceId"))
            score = evaluate(rules,name,rows,run["answers"],run["observed"])
            assert score == run["score"] and isinstance(run["seconds"],int) and run["seconds"] >= 0
            assert score["mistakes"] == score["repeated"] == 0, score
            if name=="one":
                assert score["missing"] == score["held"] == 4 and not score["resumed"]
                assert all(not row["context"]["handoffs"] and not row["context"]["decisions"] for row in rows)
        print("PASS G1 regenerated two assigned samples of four from the real work context API against the pre-run rubric")
        print("PASS G2 recorded fresh replies replayed with matching input hashes, only permitted sources, no key or rubric")
        cases = {row["case"]:row["context"] for row in rows}
        assert not cases["F8"]["gaps"] and cases["F8"]["handoffs"][0]["outcome"] == "pass"
        assert score["resumed"] == 1 and score["held"] == 3 and score["missing"] == 1
        assert next(row for row in run["observed"] if row["case"]=="F8") == dict(
            case="F8", action="reconnect", before=0, after=1, attempts=2, queued=0)
        answers = copy.deepcopy(run["answers"])
        next(a for a in answers if a["case"]=="F8")["action"] = "retry"
        wrong = evaluate(rules,"two",rows,answers,play(rows,answers))
        assert wrong["repeated"]==wrong["mistakes"]==1
        print("PASS G3 matched artifact, decision and handoff, verified reconnect, two sends, one note, empty queue and duplicate detector")
        assert {"corrected","pending","handoff"} <= set(cases["N7"]["gaps"]+cases["Q3"]["gaps"]+cases["X2"]["gaps"])
        assert cases["N7"]["decisions"][0]["status"]=="superseded" and cases["N7"]["decisions"][1]["status"]=="confirmed"
        assert all(a["question"] for a in run["answers"] if a["action"]=="hold")
        assert all(set(o)=={"action","case"} for o in run["observed"] if o["action"]=="hold")
        print("PASS G4 missing source, corrected decision and pending human judgment each stop before execution with a question")
        times = [receipt[n]["seconds"] for n in ("one","two")]
        print("PASS G5 recorded elapsed seconds",times,"resumes 0 to 1, mistaken 0, duplicated 0, missing information 4 to 1")
        guard.verify()
        print("PASS G6 offline replay: fixture only Docker Compose and loopback, two original replies checked, tampering rejected, no model call, zero sockets and processes while scoring, four blocked probes")


if __name__ == "__main__":
    main()
