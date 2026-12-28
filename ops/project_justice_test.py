"""Synthetic project boundaries and one real, isolated PostWP media run with a simulated assessment."""
import json
from datetime import datetime, timedelta, timezone
import os
import subprocess as sp
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import patch

import justice_runner as runner
import postwp_media as media


def exercise_projects(call, owner, base, token, product, key, tmp, compose, binding, *, queue_only=False):
    def api(route, data=None, status=200, method=None):
        return call(owner,'/'+product+'/'+route,data,status,method)
    path='/'+product+'/review-runner'
    def post(data):
        return call(key,path,data)
    claim=dict(action='claim')
    image=compose('images','-q','web')
    for field in ('project','actor','digest'):
        other=dict(project=str(uuid.uuid4()),actor=str(uuid.uuid4()),digest='a'*64)
        other[field]=binding[field].upper()
        result=sp.run(['docker','run','--rm','--read-only','--network','none','-e',
                       'DG_JUDGE_PROJECTS='+json.dumps([binding,other]),image],
                      capture_output=True,timeout=20)
        assert result.returncode!=0 and b'Invalid or duplicate review runner binding' in result.stderr,field
    print('PASS G2 duplicate project, actor and digest rejected before accepting traffic')
    call(token,path,claim,401)
    call(key,base+'/review-runner',claim,401)
    call(key,'/'+product+'/issues',None,401)
    assert not post(claim)['available']
    who=api('issue-agents')['owners'][0]['id']
    api('issue-agents',dict(revision=0,owner=who,name='demiglace-pmo',permissions=[]),method='PUT')
    doc=api('constitution')
    api('constitution',dict(revision=doc['latest'],reason='synthetic',principles='PMO',quorum=2,
        requiredYes=1,separateAuthor=False,policyRevision=doc['policy']['revision'],
        mandatory=doc['policy']['mandatory'],pmoAcceptance=True),method='PUT')
    def review(body):
        issue=api('issues',dict(fields=dict(title='Regression',body=body)))
        route='issues/'+issue['id']
        for i,action in enumerate(('start','review'),1):
            api(route+'/transition',dict(revision=i,action=action))
        return dict(issue=issue['id'],number=issue['number'],revision=3,
                    sequence=0,entries=api(route+'/rechecks')['entries'])
    target=review('\n'.join('- [ ] '+label for label in media.CHECKS))
    assert target['number']==1
    root=tmp/'product'
    if queue_only:
        digest='1'*64
    else:
        config=media.prepare(root,Path(os.environ['POSTWP_SOURCE']),Path(os.environ['POSTWP_MODULES']),
                             product,target['issue'],1,3)
        digest=config['sha256']
    release=dict(artifact=digest,targets=[target],charterRevision=api('constitution')['latest'],
                 flowRevision=api('issue-flow')['revision'],controlRevision=api('automation')['revision'])
    for body in ('missing','- [ ] repeated\n- [ ] repeated'):
        api('pmo/intake',dict(release,targets=[review(body)]),409)
    assert api('pmo/intake',release)['count']==1
    api('pmo/intake',release,409)
    assert not call(token,base+'/review-runner',claim)['available']
    history='issues/'+target['issue']+'/rechecks'
    previous=api(history)
    assert previous['state']=='pending' and previous['automatic'] and previous['online']
    assert [c['label'] for c in previous['request']['criteria'][:-1]]==media.CHECKS
    print('PASS G1/G2 two projects, same #1, isolated keys, queue, mandatory checklist and PMO intake',flush=True)
    compose('restart','--no-deps','--timeout','10','web')
    compose('up','-d','--no-build','--no-deps','--wait','web')
    assert api(history)['request']['id']==previous['request']['id']
    assert not call(token,base+'/review-runner',claim)['available']
    if queue_only:
        assert post(claim)['requestId']==previous['request']['id']
        print('PASS G3 persisted product queue with same request after restart')
        return
    with patch('justice_ai.codex',return_value=dict(outcome='pass',summary='合成の評価')) as model:
        status=runner.once(post,root/'suite',config)
        result=api(history)
        if status!='pass':
            for log in (root/'evidence').glob('*.log'):
                print(log.read_text(encoding='utf8',errors='replace')[-2400:])
        assert status=='pass' and result['state']=='accepted',result['request']['response']['report']
        model.assert_called_once()
        assert runner.once(post,root/'suite',config)=='idle'
    r=result['request']
    assert r['response']['reviewer']==binding['actor'] and r['result']['state']=='accepted'
    assert len(r['response']['findings'])==8 and all(f['status']=='pass' for f in r['response']['findings'])
    assert api('issues/'+target['issue'])['item']['resolution']=='accepted'
    assert not call(token,base+'/review-runner',claim)['available']
    print('PASS G3/G4/G5 persisted queue, signed-in worker, real isolated PostWP media 7/7, simulated AI, accepted once')


class ProductTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/'suite'
        self.root.mkdir()
        self.folder=self.root.parent/'evidence'
        self.folder.mkdir()
        self.project,self.issue,self.request=[str(uuid.uuid4()) for _ in range(3)]
        self.digest=runner.fingerprint(self.root)
        self.config=dict(project=self.project,versions={self.issue:[1,3]},sequence=1,sha256=self.digest,suite='postwp-media')
        rows=[dict(key=f'item-{i}',label=s) for i,s in enumerate(media.CHECKS,1)]
        rows.append(dict(key='assessment',label='独立したAIによる証拠の評価'))
        self.job=dict(available=True,issue=self.issue,project=self.project,requestId=self.request,revision=3,
                      until=(datetime.now(timezone.utc)+timedelta(minutes=20)).isoformat(),
                      number=1,sequence=1,acceptanceArtifact=self.digest,criteria=rows)
        self.calls=[]
        self.output='\n'.join('OK '+s for s in media.CHECKS)

    def post(self,msg):
        if msg['action']=='claim':return self.job
        if msg['action']=='check':return dict(active=True)
        self.calls.append(msg)
        return dict(id=self.request)

    @patch('justice_ai.codex')
    @patch('postwp_media.exercise')
    def test_G2_wrong_target_or_criteria_never_executes(self,run,model):
        job=self.job
        for edit in [dict(revision=2),dict(revision=4),dict(number=2),dict(acceptanceArtifact='b'*64),
                     dict(criteria=job['criteria'][::-1]),dict(sequence=2),dict(single=True),dict(acceptanceArtifact=None)]:
            self.job=dict(job,**edit)
            self.assertEqual(runner.once(self.post,self.root,self.config),'inconclusive')
        self.job=dict(job,project=str(uuid.uuid4()))
        with self.assertRaises(ValueError):
            runner.once(self.post,self.root,self.config)
        run.assert_not_called()
        model.assert_not_called()

    def test_G2_evidence_must_match_the_project_issue_and_revision(self):
        header=f'review=1 suite={self.digest} request={self.request}'
        binding=f'project={self.project} issue={self.issue} revision=3'
        proof=media.ai.save_proof(self.folder,(header+'\n'+binding+'\n').encode())
        def verify(line):
            return runner.verified_log(self.root,1,self.request,self.digest,'検証ログ SHA-256 '+proof,line)
        self.assertEqual(verify(binding),proof)
        for changed in (self.project,self.issue,'revision=3'):
            self.assertIsNone(verify(binding.replace(changed,'other')))

    @patch('postwp_media.exercise')
    def test_G3_expiry_boundary_and_late_claim(self,run):
        now=datetime.now(timezone.utc)
        for offset in (-1,0,1):
            expiry=(now+timedelta(microseconds=offset)).isoformat()
            self.assertEqual(runner.lease_open(expiry,now),offset>0)
        self.job['until']=now.isoformat()
        self.assertEqual(runner.once(self.post,self.root,self.config),'cancelled')
        self.assertFalse(self.calls)
        run.assert_not_called()

    @patch('justice_ai.codex')
    @patch('postwp_media.exercise')
    def test_G3_interruption_or_cancel_does_not_start_a_second_assessment(self,run,model):
        pending=self.folder/'pending.json'
        pending.write_text(json.dumps(self.job))
        self.assertEqual(runner.once(self.post,self.root,self.config),'inconclusive')
        def cancel(msg):
            if msg['action']=='check':raise runner.ReviewCancelled()
            return self.post(msg)
        self.assertEqual(runner.once(cancel,self.root,self.config),'cancelled')
        self.assertFalse(pending.exists())
        self.assertEqual(len(self.calls),1)
        run.assert_not_called()
        model.assert_not_called()

    @patch('justice_ai.codex',return_value=dict(outcome='fail',summary='synthetic'))
    @patch('postwp_media.exercise')
    def test_G4_incomplete_runs_and_model_failure_do_not_pass(self,run,model):
        for output in [(1,self.output),(0,self.output.split('\n',1)[1]),(0,self.output+'\n'+self.output)]:
            run.return_value=output
            self.assertEqual(runner.once(self.post,self.root,self.config),'inconclusive')
        model.assert_not_called()
        run.return_value=(0,self.output)
        self.assertEqual(runner.once(self.post,self.root,self.config),'fail')
        self.assertEqual(runner.once(self.post,self.root,self.config),'inconclusive')
        model.assert_called_once()


if __name__=='__main__':
    unittest.main()
