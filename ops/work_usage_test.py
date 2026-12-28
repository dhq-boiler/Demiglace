"""Offline CLI contract for usage evidence from retries and quota stops."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4


class Usage(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.project, self.issue, self.order = [str(uuid4()) for _ in range(3)]
        self.rows = []
        self.usage = []

    def event(self, action, state, calls, tokens, yen):
        seq = len(self.rows)+1
        entry = dict(project=self.project, target=self.order, sequence=seq, action='work.'+action,
                     previous=self.rows[0]['digest'] if self.rows else '',
                     outcome=f'{self.issue} v{seq} {state} 0 {calls} {tokens} {yen}')
        digest = hashlib.sha256(json.dumps(entry, separators=(',', ':')).encode()).hexdigest().upper()
        self.rows.insert(0, dict(entry=entry, digest=digest))

    def check(self, code, status, project=None):
        head = dict(sequence=len(self.rows), digest=self.rows[0]['digest'])
        audit = dict(schema='demiglace.audit.v1', project=self.project, rows=self.rows, head=head)
        (self.root/'audit').write_text(json.dumps(audit, separators=(',', ':')))
        (self.root/'usage').write_text(json.dumps(dict(project=project or self.project, usage=self.usage)))
        run = subprocess.run([sys.executable, str(Path(__file__).with_name('work_usage.py').resolve()),
                              'audit', 'usage', '--head', head['digest']], cwd=self.root,
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, code, run.stderr)
        result = json.loads(run.stdout)
        self.assertEqual(result['status'], status)
        return result

    def test_retry_and_quota_stop_are_charged_once(self):
        self.event('plan','waiting',0,0,0)
        self.event('claim','active',0,0,0)
        self.event('fail','waiting',1,10,1)
        self.event('claim','active',1,10,1)
        self.event('stop','stopping',2,35,5)
        self.event('stopped','cancelled',2,35,5)
        self.usage = [dict(order=self.order, call=1, tokens=10, yen=1),
                      dict(order=self.order, call=2, tokens=25, yen=4)]
        self.check(0,'match')
        self.check(2,'indeterminate',str(uuid4()))
        self.usage.pop()
        self.assertEqual(self.check(1,'mismatch')['differences'],
                         [dict(order=self.order, call=2, reported=[25,4], provider=None)])

    def test_empty_saturated_and_unexplained_usage_are_indeterminate(self):
        self.event('plan','waiting',0,0,0)
        self.check(2,'indeterminate')
        self.event('claim','active',0,0,0)
        self.event('stop','stopping',1,2147483647,0)
        self.check(2,'indeterminate')
        self.rows.pop(0)
        self.event('interrupt','stopping',0,5,0)
        self.check(2,'indeterminate')


if __name__ == '__main__':
    unittest.main()
