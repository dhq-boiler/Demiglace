"""Execute the candidate without a live dispatcher, credential, or model call."""
import json
from pathlib import Path
import sys
from unittest.mock import patch
from uuid import uuid4


def check(target, pins):
    sys.path.insert(0, str(target))
    import justice_runner as runner
    import justice_ai as ai
    if any(Path(m.__file__).resolve().parent != target for m in (runner, ai)):
        raise RuntimeError("Wrong runner")
    config = json.loads((target/'suite.json').read_bytes())
    root = target/'suite'
    if (target/'evidence'/'pending.json').exists() or (target/'runner.dpapi').exists():
        raise RuntimeError("Only use a separate candidate")
    if not pins or ai.fingerprint(root) != config['sha256']:
        raise RuntimeError("Missing pins or changed suite")
    for issue, pair in pins.items():
        if config['versions'].get(issue) != pair:
            raise RuntimeError("Wrong pin")
        request = str(uuid4())
        answers = []
        def post(msg):
            if msg['action'] == 'claim':
                return dict(available=True,issue=issue,number=pair[0],revision=pair[1],requestId=request)
            if msg['action'] == 'check':
                return dict(active=True)
            if msg['action'] != 'answer' or msg['issue'] != issue or msg['requestId'] != request:
                raise RuntimeError("Wrong receipt")
            answers.append(msg)
            return dict(id=request)
        with patch.object(ai,'codex',return_value=dict(outcome='pass',summary='stub')) as model:
            result = runner.once(post,root,config)
            model.assert_called_once()
        answer, = answers
        proof = answer['report'].split()[-1]
        log = (target/'evidence'/(proof+'.log')).read_text(encoding='utf8',errors='replace')
        if (result != 'pass' or answer['outcome'] != result or answer['artifact'] != config['sha256']
                or not log.startswith(f"review={pair[0]} suite={config['sha256']}")
                or ai.fingerprint(root) != config['sha256']):
            raise RuntimeError("Candidate review incomplete")
        print('PASS simulated review',*pair,proof,flush=True)


if __name__ == '__main__':
    check(Path(sys.argv[1]).resolve(), json.loads(Path(sys.argv[2]).read_bytes()))
