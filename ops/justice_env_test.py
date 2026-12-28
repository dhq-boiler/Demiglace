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
        print('PASS identity child environment excludes all eight synthetic markers')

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
        print('PASS identity Git and request use filtered settings, dedicated switch retained')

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
        print('PASS identity preflight and cleanup use the same filtered environment as the test')

    def test_partial_provisioning_never_uses_owner_credentials(self):
        ops=Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as tmp:
            worker=Path(tmp)/'Demiglace'/'justice'
            worker.mkdir(parents=True)
            env=dict(child_env(),LOCALAPPDATA=tmp)
            request=(ops/'justice_request.ps1').read_text(encoding='utf8')
            # Stop at credential selection. Never import the real token or HTTP request code.
            header,separator,_=request.partition('$token=')
            self.assertTrue(separator)
            owner=r'Get-Item -LiteralPath "Cert:\CurrentUser\My\$thumb"'
            self.assertEqual(header.count(owner),1)
            (worker.parent/'owner.thumbprint').write_text('b'*40)
            (worker/'justice_identity.ps1').write_text("param([switch]$PassThru)\nif ($PassThru) {'worker'}")
            script=worker/'select.ps1'
            script.write_text(header.replace(owner,"'owner'")+'\n$cert\n')
            for marker in (None,'worker.sid','worker.thumbprint'):
                if marker:
                    (worker/marker).touch()
                mode=subprocess.check_output([sys.executable,'-B','-I','-c',
                    'import sys;sys.path.insert(0,sys.argv[1]);import justice_runner as r;print(int(r.DEDICATED))',
                    str(ops)],env=env,timeout=10).strip()
                self.assertEqual(mode,b'1' if marker else b'0')
                chosen=subprocess.check_output(['pwsh.exe','-NoProfile','-NonInteractive','-File',str(script)],
                    env=env,timeout=10).strip()
                self.assertEqual(chosen,b'worker' if marker else b'owner')
                if marker:
                    (worker/marker).unlink()
        print('PASS identity partial setup selects dedicated mode with either marker alone')

    def test_dedicated_identity_checks_use_only_synthetic_profile(self):
        source=Path(__file__).with_name('justice_identity.ps1').read_text(encoding='utf8')
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/'Demiglace'
            worker=folder/'justice'
            worker.mkdir(parents=True)
            (worker/'worker.sid').write_text('worker')
            fixture=source.replace('[Security.Principal.WindowsIdentity]::GetCurrent()',
                '([pscustomobject]@{User=@{Value=$env:ACTOR};IsSystem=$false})')
            fixture=fixture.replace("& (Join-Path ([Environment]::SystemDirectory) 'whoami.exe') /groups /fo csv /nh",
                                    '"Group,Alias,$env:ROLE,Deny only"; $LASTEXITCODE=0')
            fixture=fixture.replace("[Environment]::GetFolderPath('LocalApplicationData')",'$env:LOCALAPPDATA')
            fixture=fixture.replace('$identity.Dispose()','')
            lookup=r'Get-Item -LiteralPath "Cert:\CurrentUser\My\$thumb"'
            self.assertEqual(fixture.count(lookup),1)
            fixture=fixture.replace(lookup,'$testCertificate')
            script=worker/'justice_identity.ps1'
            script.write_text(fixture,encoding='utf8')
            harness=Path(tmp)/'check.ps1'
            harness.write_text(r'''
using namespace System.Security.Cryptography
using namespace System.Security.Cryptography.X509Certificates
$ErrorActionPreference='Stop'
$worker=Join-Path $env:LOCALAPPDATA 'Demiglace/justice'
$check=Join-Path $worker 'justice_identity.ps1'
$thumb=Join-Path $worker 'worker.thumbprint'
function New-FixtureCertificate([string]$Kind){
    $key=[ECDsa]::Create()
    try {
        $request=[CertificateRequest]::new('CN=fixture',$key,[HashAlgorithmName]::SHA256)
        $usages=[OidCollection]::new()
        $purpose=if($Kind -eq 'server'){'1.3.6.1.5.5.7.3.1'}else{'1.3.6.1.5.5.7.3.2'}
        $null=$usages.Add([Oid]::new($purpose))
        if($Kind -ne 'no-usage'){
            $request.CertificateExtensions.Add([X509EnhancedKeyUsageExtension]::new($usages,$true))
        }
        $request.CertificateExtensions.Add([X509BasicConstraintsExtension]::new(($Kind -eq 'ca'),$false,0,$true))
        $at=[DateTimeOffset]::UtcNow
        if($Kind -eq 'expired'){$at=$at.AddDays(-2)}
        if($Kind -eq 'future'){$at=$at.AddDays(2)}
        $leaf=$request.CreateSelfSigned($at.AddHours(-1),$at.AddHours(1))
        if($Kind -eq 'public'){return [X509Certificate2]::new($leaf.RawData)}
        return $leaf
    } finally { $key.Dispose() }
}
$testCertificate=New-FixtureCertificate 'client'
Set-Content -LiteralPath $thumb -Value $testCertificate.Thumbprint
$actual=& $check -PassThru
if(![object]::ReferenceEquals($actual,$testCertificate)){throw 'wrong certificate'}
if($null -ne (& $check)){throw 'preflight leaked output'}
foreach($kind in 'server','ca','public','expired','future','no-usage','mismatch','invalid','absent'){
    $testCertificate=New-FixtureCertificate $kind
    $pin=switch($kind){'mismatch'{'a'*40} 'invalid'{'*'} default{$testCertificate.Thumbprint}}
    Set-Content -LiteralPath $thumb -Value $pin
    if($kind -eq 'absent'){$testCertificate=$null}
    try { & $check -PassThru } catch {
        if($_.Exception.Message -notmatch '^(Dedicated|Invalid certificate)'){throw}
        continue
    }
    throw "unexpected acceptance: $kind"
}
''',encoding='utf8')
            users='S-1-5-32-545'
            for actor,role,owner,allowed in [('worker',users,None,True),('other',users,None,False),
                    ('worker','S-1-5-32-544',None,False),('worker','invalid',None,False),
                    ('worker',users,'owner.thumbprint',False),('worker',users,'demiglace-owner.dpapi',False),
                    ('worker',users,'demiglace-owner-lightsail.dpapi',False)]:
                if owner:
                    (folder/owner).touch()
                result=subprocess.run(['pwsh.exe','-NoProfile','-NonInteractive','-File',str(harness)],
                    env=dict(child_env(),LOCALAPPDATA=tmp,ACTOR=actor,ROLE=role),capture_output=True,timeout=20)
                self.assertEqual(result.returncode==0,allowed,result.stderr)
                if owner:
                    self.assertIn(b'Owner profile refused',result.stderr)
                    (folder/owner).unlink()
        print('PASS identity account and certificate reject wrong SID, admin group, owner files and invalid client certificates')


if __name__=='__main__':
    if sys.argv[1:]==['--scope']:
        result=unittest.main(argv=sys.argv[:1],exit=False,verbosity=0).result
        if not result.wasSuccessful() or result.skipped or result.expectedFailures:
            raise SystemExit(1)
        print('PASS review scope 96')
    else:
        unittest.main()
