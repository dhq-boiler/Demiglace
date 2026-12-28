"""Exercise cancellation against disposable Docker resources with a second review present."""
from pathlib import Path
import subprocess as sp
import tempfile
import unittest
from unittest.mock import patch
import uuid

import justice_ai as ai
from justice_runner import once, ReviewCancelled


class Cleanup(unittest.TestCase):
    def test_cancel_during_restore_removes_only_this_reviews_resources(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'suite'
            (root/'ops').mkdir(parents=True)
            (root/'compose.yaml').write_text("""services:
  test:
    image: python:3.12-slim-bookworm
    network_mode: none
    command: sleep 120
    volumes: [data:/data]
volumes:
  data: {}
""")
            (root/'ops/justice_scope.py').write_text(
                "import tempfile,time,pathlib\n(pathlib.Path(tempfile.gettempdir())/'running').touch()\ntime.sleep(100)")

            def docker(*args):
                return sp.check_output(['docker','--context','desktop-linux',*args],cwd=root,
                                       text=True,timeout=45).strip()

            job=dict(available=True,issue=str(uuid.uuid4()),number=98,revision=3,requestId=str(uuid.uuid4()))
            config=dict(versions={job['issue']:[98,3]},sha256=ai.fingerprint(root))
            peer=docker('volume','create','--label','io.demiglace.review='+uuid.uuid4().hex)
            run=ai.run
            resources={}
            actions=[]

            def setup(args,cwd,seconds,env,**kwargs):
                label=env['DG_REVIEW_LABEL']
                project='dgtest'+env['DG_TEST_UUID']
                resources.update(label=label,folder=Path(env['TEMP']),project=project)
                for suffix in ('','restore'):
                    docker('compose','-p',project+suffix,'up','-d','--pull','never','--no-build')
                volume=docker('volume','create','--label',label)
                resources['volume']=volume
                resources['helper']=docker('run','-d','--rm','--network=none','--pull=never',
                    '--label',label,'-v',volume+':/archive','python:3.12-slim-bookworm','sleep','120')
                return run(args,cwd,seconds,env,**kwargs)

            def post(msg):
                actions.append(msg['action'])
                if msg['action']=='claim':
                    return job
                self.assertEqual(msg['action'],'check')
                if resources and (resources['folder']/'running').exists():
                    raise ReviewCancelled()
                return dict(active=True)

            try:
                with patch.object(ai,'run',setup),patch.object(ai,'codex') as model:
                    self.assertEqual(once(post,root,config),'cancelled')
                    model.assert_not_called()
                self.assertNotIn('answer',actions)
                self.assertFalse((root.parent/'evidence'/'pending.json').exists())
                self.assertFalse(resources['folder'].exists())
                for label in (resources['label'],
                              'com.docker.compose.project='+resources['project'],
                              'com.docker.compose.project='+resources['project']+'restore'):
                    self.assertFalse(docker('ps','-aq','--filter','label='+label))
                    self.assertFalse(docker('volume','ls','-q','--filter','label='+label))
                self.assertEqual(docker('volume','inspect','--format','{{.Name}}',peer),peer)
            finally:
                if 'project' in resources:
                    for suffix in ('','restore'):
                        docker('compose','-p',resources['project']+suffix,'down','-v')
                    if docker('ps','-aq','--filter','label='+resources['label']):
                        docker('rm','-f',resources['helper'])
                    if docker('volume','ls','-q','--filter','label='+resources['label']):
                        docker('volume','rm',resources['volume'])
                docker('volume','rm',peer)


if __name__=='__main__':
    unittest.main()
