"""Child-process boundary checks using synthetic settings and no live requests."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import justice_ai as ai
import justice_runner as runner
from justice_env import child_env
from pull_combination import git


class Isolation(unittest.TestCase):
    def setUp(self):
        self.markers = dict.fromkeys(('DG_OWNER_TOKEN', 'AWS_ACCESS_KEY_ID', 'GITHUB_TOKEN',
            'DOCKER_HOST', 'COMPOSE_FILE', 'GIT_DIR', 'NODE_OPTIONS', 'UNRELATED_SETTING'), 'synthetic-only')
        environment = patch.dict(os.environ, self.markers)
        environment.start()
        self.addCleanup(environment.stop)

    def test_actual_child_has_no_parent_markers(self):
        code = "import os,sys;sys.exit(int(any(k in os.environ for k in sys.argv[1:])))"
        subprocess.run([sys.executable,'-I','-c',code,*self.markers],env=child_env(),check=True)

    def test_git_and_dedicated_request_use_filtered_environment(self):
        with patch('subprocess.run') as run:
            run.return_value.returncode=0
            run.return_value.stdout=b'{}'
            git(Path.cwd(),'status')
            with patch.object(runner,'DEDICATED',True):
                runner.call(dict(action='check'))
            self.assertEqual(run.call_count,2)
            self.assertIn('-Dedicated',run.call_args.args[0])
            for call in run.call_args_list:
                self.assertFalse(self.markers.keys() & call.kwargs['env'].keys())

    def test_preflight_suite_and_cleanup_exclude_parent_markers(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ai,'preflight') as preflight, \
             patch.object(ai,'run',side_effect=InterruptedError) as launch, patch.object(ai.sp,'run') as cleanup:
            root=Path(tmp)
            with self.assertRaises(InterruptedError):
                ai.evaluate_scope(root,ai.fingerprint(root),70,lambda:True,root/'partial')
            env=launch.call_args.args[3]
            self.assertEqual(env['DOCKER_CONTEXT'],'desktop-linux')
            self.assertFalse(self.markers.keys() & env.keys())
            self.assertEqual(preflight.call_args.args[0],env)
            self.assertEqual(cleanup.call_args.kwargs['env'],env)

    def test_dedicated_identity_checks_use_only_synthetic_profile(self):
        source=Path(__file__).with_name('justice_identity.ps1').read_text(encoding='utf8')
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/'Demiglace'
            worker=folder/'justice'
            worker.mkdir(parents=True)
            (worker/'worker.sid').write_text('worker')
            (worker/'worker.thumbprint').write_text('a'*40)
            fixture=source.replace('[Security.Principal.WindowsIdentity]::GetCurrent()',
                '([pscustomobject]@{User=@{Value=$env:ACTOR};IsSystem=$false})')
            fixture=fixture.replace("& (Join-Path ([Environment]::SystemDirectory) 'whoami.exe') /groups /fo csv /nh",
                                    '"Group,Alias,$env:ROLE,Deny only"; $LASTEXITCODE=0')
            fixture=fixture.replace("[Environment]::GetFolderPath('LocalApplicationData')",'$env:LOCALAPPDATA')
            fixture=fixture.replace('$identity.Dispose()','')
            script=Path(tmp)/'check.ps1'
            script.write_text(fixture,encoding='utf8')
            users='S-1-5-32-545'
            for actor,role,owner,allowed in [('worker',users,False,True),('other',users,False,False),
                    ('worker','S-1-5-32-544',False,False),('worker','invalid',False,False),('worker',users,True,False)]:
                if owner:
                    (folder/'owner.thumbprint').touch()
                result=subprocess.run(['pwsh.exe','-NoProfile','-NonInteractive','-File',str(script)],
                    env=dict(child_env(),LOCALAPPDATA=tmp,ACTOR=actor,ROLE=role),capture_output=True,timeout=20)
                self.assertEqual(result.returncode==0,allowed,result.stderr)


if __name__=='__main__':
    unittest.main()
