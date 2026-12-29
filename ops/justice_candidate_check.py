"""Execute the candidate without a live dispatcher, credential, or model call."""
import json
from pathlib import Path
import sys
from unittest.mock import patch
from uuid import uuid4


def verify_worker(target):
    # Importing a mismatched launcher first would let it decide its own verification result.
    source=Path(__file__).resolve().parent
    for name in ('justice_ai.py','justice_runner.py','justice_request.ps1','pull_combination.py',
                 'justice_env.py','justice_identity.ps1'):
        expected=(source/name).read_bytes()
        for file in (target/name,target/'suite'/'ops'/name):
            if not file.is_file() or file.is_symlink() or file.read_bytes()!=expected:
                raise RuntimeError('Worker mismatch: '+name)


def installed_catalog(live):
    from justice_ai import fingerprint, read_catalog
    verify_worker(live)
    config = json.loads((live/'suite.json').read_bytes())
    root = live/'suite'
    if config.get('project') or fingerprint(root) != config['sha256']:
        raise ValueError('Unexpected installed suite')
    rows = read_catalog((root/'src/ReviewCatalog.json').read_bytes())
    from development_review_test import check_implementations
    check_implementations(root, rows)
    if any(number not in rows for number, revision in config['versions'].values()):
        raise ValueError('Missing registered review')
    return config['sha256']


def check(target, pins):
    if (target/'evidence'/'pending.json').exists() or (target/'runner.dpapi').exists():
        raise RuntimeError("Only use a separate candidate")
    verify_worker(target)
    sys.path.insert(0, str(target))
    import justice_runner as runner
    import justice_ai as ai
    if any(Path(m.__file__).resolve().parent != target for m in (runner, ai)):
        raise RuntimeError("Wrong runner")
    config = json.loads((target/'suite.json').read_bytes())
    root = target/'suite'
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
        verify_worker(target)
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
