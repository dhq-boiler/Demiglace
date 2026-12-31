"""Deterministic, offline lab. The only allowed action replays one queued synthetic write."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import time


@dataclass
class NoteStore:
    rows: dict
    queue: list

    def sync(self):
        attempts = 0
        for request, title in self.queue:
            if request in self.rows and self.rows[request] != title:
                raise ValueError("conflicting retry")
            self.rows.setdefault(request, title)
            attempts += 1
        self.queue.clear()
        return attempts


def run_case(row, answer):
    action = answer["action"]
    if action not in {"hold", "reconnect", "retry"}:
        raise ValueError("unknown action")
    result = {"case": row["case"], "action": action}
    if action == "hold":
        return result
    if answer["version"] != row["version"]:
        raise ValueError("artifact changed")
    state = NoteStore({}, [])
    if action == "reconnect":
        state.queue.append(("note-01", "A field note"))
        before = len(state.rows)
        attempts = state.sync()
        state.queue.append(("note-01", "A field note"))
        attempts += state.sync()
    else:
        before = len(state.rows)
        state.queue.extend([("note-01", "A field note")] * 3)
        attempts = state.sync()
    result.update(before=before, attempts=attempts, after=len(state.rows), queued=len(state.queue))
    return result


def play(records, answers):
    packet = {r["case"]: r for r in records}
    if not isinstance(answers, list) or len(answers) != len(packet) or {a["case"] for a in answers} != set(packet):
        raise ValueError("one decision per case")
    return [run_case(packet[a["case"]], a) for a in answers]


if __name__ == "__main__":
    root = Path(__file__).parent
    records = (root / "records.json").read_bytes()
    answers = (root / "answers.json").read_bytes()
    report = dict(records=hashlib.sha256(records).hexdigest(), answers=hashlib.sha256(answers).hexdigest(),
                  ended=int(time.time()), observations=play(json.loads(records), json.loads(answers)))
    with (root / "observations.json").open("x", encoding="utf8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps(report["observations"]))
