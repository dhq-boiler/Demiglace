"""#181. Offline process, deadline and recovery tests. Never starts a real model."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch
from uuid import uuid4

import public_translation_runner as runner


def exercise(folder):
    issued = datetime.now(timezone.utc)
    deadline = issued + timedelta(minutes=5)
    job = dict(available=True, request=str(uuid4()), language="en", until=deadline.isoformat(),
               originals=["一覧を表示", "項目は 3 件"])
    pending = folder / "pending-0.json"
    calls, commands = [], []
    reply = dict(safe=True, translation=["Show list", "3 items"])

    def simulate(argv, **options):
        assert argv[1] == "exec" and "--ignore-user-config" in argv and "--ephemeral" in argv
        assert argv[argv.index("-m") + 1] == "gpt-6.2-sol"
        assert 0 < options["timeout"] <= 165 and options["check"]
        assert 'forced_login_method="chatgpt"' in argv and 'web_search="disabled"' in argv
        disabled = {argv[i+1] for i, v in enumerate(argv) if v == "--disable"}
        assert {"apps", "plugins", "hooks", "browser_use", "computer_use", "shell_tool", "image_generation",
                "multi_agent", "multi_agent_v2", "memories"} <= disabled
        assert not {"OPENAI_API_KEY", "CODEX_HOME", "DG_PRIVATE"} & set(options["env"])
        prompt = options["input"].decode()
        assert json.loads(prompt.splitlines()[-1]) == dict(target="en", original=job["originals"])
        assert job["request"] not in prompt and job["until"] not in prompt and "private note" not in prompt
        assert json.loads(pending.read_text()) == {"request": job["request"]}
        dest = Path(argv[argv.index("-o") + 1])
        assert dest.parent == Path(options["cwd"])
        dest.write_text(json.dumps(reply), encoding="utf-8")
        calls.append(1)

    def post(command):
        assert command["request"] == job["request"]
        if command["action"] == "check":
            return dict(request=job["request"], state="running", until=job["until"])
        assert command["action"] == "answer"
        commands.append(command)
        if len(commands) == 1:
            raise ConnectionError()
        return dict(request=job["request"], state=command.get("reason", "published"))

    def invoke(*args):
        return runner.model("synthetic-model", *args)

    def work(payload=job):
        return runner.process(payload, pending, post, invoke)

    with patch.dict(os.environ, OPENAI_API_KEY="test", CODEX_HOME="fake", DG_PRIVATE="private note"), \
            patch.object(subprocess, "run", simulate), patch.object(runner.time, "sleep"):
        assert work() == "published" and calls == [1]
        assert commands == [dict(action="answer", request=job["request"], translations=reply["translation"])] * 2
        assert not pending.exists()
        print("PASS G2 exact originals, signed-in plan, no external tools, G3 lost answer receipt retried once without reinference")
        with patch.object(runner, "now", return_value=deadline - timedelta(microseconds=1)):
            assert work() == "published"
        for at in (deadline, deadline + timedelta(microseconds=1)):
            with patch.object(runner, "now", return_value=at):
                assert work() == "expired"
        assert len(calls) == 2
        with patch.object(runner, "now", side_effect=[issued, deadline]):
            assert work() == "expired" and "translations" not in commands[-1]
        assert len(calls) == 3
        print("PASS G1 299.999999, 300 and 300.000001 seconds, including deadline reached during inference")
        for extra in [dict(notes="private note"), dict(language="fr"), dict(originals=["a"] * 3),
                      dict(originals=["a" * 161]), dict(originals=["a", "b" * 8001])]:
            assert work(dict(job, **extra)) == "failed"
        assert len(calls) == 3
        runner.atomic(pending, {"request": job["request"]})
        assert work() == "interrupted" and len(calls) == 3
        assert runner.process(job, pending, lambda _: dict(state="changed"), invoke) == "cancelled"
        assert len(calls) == 3 and not pending.exists()
        reply["safe"] = False
        assert work() == "uncertain" and "translations" not in commands[-1]
        reply.pop("safe")
        assert work() == "failed"
        reply.update(safe="true")
        assert work() == "failed"
        reply.update(safe=True, translation=["One part only"])
        assert work() == "failed"
        print("PASS G2 G4 unexpected source, wrong language, ambiguous or incomplete answer, cancellation and crash")
        commands.clear()
        reply.update(translation=["Show list", "3 items"])
        lost = 0

        def disconnect(command):
            nonlocal lost
            if command["action"] == "check":
                return post(command)
            lost += 1
            raise ConnectionError()

        count = len(calls)
        try:
            runner.process(job, pending, disconnect, invoke)
            raise AssertionError("Lost answer must retain receipt")
        except ConnectionError:
            assert lost == 3 and json.loads(pending.read_text()) == {"request": job["request"]}
        assert work() == "interrupted" and len(calls) == count + 1 and not pending.exists()
        assert "translations" not in commands[-1]
        print("PASS G4 outage keeps only the request ID, recovery discards unknown answers without replay")


def service(folder):
    jobs = [dict(available=True, request=str(uuid4()), originals=[s], language="en",
                 until=(datetime.now(timezone.utc) + timedelta(minutes=4)).isoformat()) for s in ("一", "二", "三")]
    sent = []
    requests = {job["request"]: job for job in jobs}
    calls = 0

    def worker(payload):
        nonlocal calls
        action = payload["action"]
        if action == "claim":
            calls += 1
            if calls > 6 or len(sent) == 3:
                raise runner.Revoked()
            return jobs.pop(0) if jobs else dict(available=False)
        key = payload["request"]
        if action == "check":
            return dict(request=key, state="running", until=requests[key]["until"])
        assert payload["translations"] == ["Test"]
        sent.append(key)
        return dict(request=key, state="published")

    runner.run(folder, worker, lambda: "mock", lambda _: True, lambda *args: dict(translations=["Test"]))
    assert sorted(sent) == sorted(requests)
    state = json.loads((folder / "status.json").read_text())
    assert state["state"] == "revoked" and not list(folder.glob("pending-*.json"))
    print("PASS G4 queued work drains once per issue, credential revocation exits the worker")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(tmp))
        service(Path(tmp))
