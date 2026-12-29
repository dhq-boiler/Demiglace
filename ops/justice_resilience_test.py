import hashlib
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
import justice_ai as ai
import justice_runner as runner


class Resilience(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/'suite'
        self.root.mkdir()
        self.evidence=self.root.parent/'evidence'
        self.job=dict(available=True,number=7,issue=str(uuid.uuid4()),revision=3,requestId=str(uuid.uuid4()))
        self.config=dict(versions={self.job['issue']:[7,3]},sha256=ai.fingerprint(self.root))
        self.answers=[]

    def post(self,msg):
        if msg['action']=='claim':return self.job
        if msg['action']=='check':return dict(active=True)
        self.answers.append(msg)
        return dict(id=msg['requestId'])

    def proof(self):
        digest=self.answers[0]['report'].split()[-1]
        log=(self.evidence/(digest+'.log')).read_bytes()
        self.assertEqual(digest,hashlib.sha256(log).hexdigest())
        return log

    @patch('justice_runner.evaluate')
    def test_cancelled_lease_never_retries_or_leaves_pending_delivery(self,evaluate):
        evaluate.return_value=('pass','b'*64,'summary')
        for phase in ('check','answer'):
            with self.subTest(phase=phase):
                calls=[]
                def post(msg):
                    calls.append(msg['action'])
                    if msg['action']==phase:
                        raise runner.ReviewCancelled()
                    return self.post(msg)
                self.assertEqual(runner.once(post,self.root,self.config),'cancelled')
                self.assertEqual(calls.count(phase),1)
                self.assertFalse((self.evidence/'pending.json').exists())
                self.assertFalse(self.answers)

    def test_local_interruption_retains_pending_job(self):
        def post(msg):
            if msg['action']=='check':
                raise InterruptedError()
            return self.post(msg)
        with self.assertRaises(InterruptedError):
            runner.once(post,self.root,self.config)
        self.assertEqual(json.loads((self.evidence/'pending.json').read_text()),self.job)

    @patch('justice_ai.sp.run')
    @patch('justice_ai.preflight')
    @patch('justice_ai.run')
    def test_partial_survives_timeout(self,run,*_):
        def interrupt(*args,**kwargs):
            with kwargs['capture'].open('ab') as out:out.write(b'last observation')
            raise TimeoutError()
        run.side_effect=interrupt
        self.assertEqual(runner.once(self.post,self.root,self.config),'inconclusive')
        self.assertIn(b'last observation',self.proof())
        self.assertIn(b'TimeoutError',self.proof())

    @patch('justice_runner.evaluate')
    def test_recovery_never_replays(self,evaluate):
        self.evidence.mkdir()
        (self.evidence/'pending.json').write_text(json.dumps(self.job))
        (self.evidence/(self.job['requestId']+'.partial')).write_bytes(b'partial')
        self.assertEqual(runner.once(self.post,self.root,self.config),'inconclusive')
        self.assertIn(b'partial',self.proof())
        evaluate.assert_not_called()

    @patch('justice_runner.time.sleep')
    @patch('justice_runner.evaluate')
    def test_lost_receipt_retries_only_delivery(self,evaluate,_):
        evaluate.return_value=('pass','b'*64,'summary')
        def fail(msg):
            if msg['action']=='answer':raise ConnectionError()
            return self.post(msg)
        with self.assertRaises(ConnectionError):runner.once(fail,self.root,self.config)
        self.assertEqual(runner.once(self.post,self.root,self.config),'pass')
        evaluate.assert_called_once()

    @patch('justice_runner.evaluate')
    def test_plan_mismatch_never_passes(self,evaluate):
        self.job['criteria']=[dict(key='missing')]
        evaluate.return_value=('pass','b'*64,'summary')
        self.assertEqual(runner.once(self.post,self.root,self.config),'inconclusive')
        self.assertEqual(self.answers[0]['findings'][0]['status'],'inconclusive')

    @patch('justice_ai.sp.run')
    @patch('justice_ai.preflight')
    @patch('justice_ai.run')
    @patch('justice_ai.codex')
    def test_missing_tag_requirement_blocks_positive_model(self,model,run,*_):
        markers=ai.SUITES[67][1]
        self.job.update(number=67,criteria=ai.CATALOG[67]['checks']+[dict(key='assessment')])
        self.config['versions'][self.job['issue']]=[67,3]
        model.return_value=dict(outcome='pass',summary='simulation')
        run.return_value=(0,'\n'.join('PASS '+k for k in markers[1:]+['review scope 67']))
        self.assertEqual(runner.once(self.post,self.root,self.config),'inconclusive')
        rows=self.answers[0]['findings']
        self.assertEqual([r['key'] for r in rows if r['status']=='inconclusive'],[markers[0],'assessment'])
        self.assertEqual(len(rows),len(markers)+1)

    @patch('justice_runner.evaluate')
    def test_changed_label_cannot_run_an_approved_key(self,evaluate):
        checks=[dict(c) for c in ai.CATALOG[7]['checks']]
        checks[0]['label']+=' changed'
        self.job['criteria']=checks+[dict(key='assessment')]
        self.assertEqual(runner.once(self.post,self.root,self.config),'inconclusive')
        evaluate.assert_not_called()
        self.assertTrue(all(r['status']=='inconclusive' for r in self.answers[0]['findings']))

    def test_hidden_powershell_preserves_japanese_criteria(self):
        import subprocess as sp
        script=Path(__file__).with_name("justice_request.ps1").read_text(encoding="utf8")
        setup=script.split("$folder=",1)[0]
        output=script[script.rindex("$result | ConvertTo-Json"):]
        command=setup+"\n$result=[pscustomobject]@{criteria=@([pscustomobject]@{label='要件の確認'})}\n"+output
        result=sp.run(['pwsh.exe','-NoProfile','-NonInteractive','-Command',command],
                      creationflags=sp.CREATE_NO_WINDOW,capture_output=True,check=True,timeout=15)
        self.assertEqual(json.loads(result.stdout.decode('utf8'))['criteria'][0]['label'],'要件の確認')

    @patch('justice_ai.time.sleep')
    @patch('justice_ai.sp.run')
    def test_only_readiness_is_retried(self,run,_):
        from subprocess import CompletedProcess
        run.side_effect=[CompletedProcess([],1,b''),CompletedProcess([],0,b'linux'),CompletedProcess([],0,b'linux')]
        ai.preflight({},7,self.root/'status',lambda:True)
        self.assertEqual(run.call_count,3)
        self.assertTrue(all(c.args[0][1] in ('version','image') for c in run.call_args_list))


if __name__=='__main__':
    unittest.main()

