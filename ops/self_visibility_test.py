"""Disposable integration proof for the actual self-work PowerShell paths."""
from pathlib import Path
import json
import re
import shutil
import ssl
import subprocess as sp
import tempfile
from urllib.request import urlopen
from public_directory_test import compose, files, root, project_api


def verify(folder):
    compose('up','--build','--wait','web')
    port=compose('port','silverhamu','8443').rsplit(':',1)[1]
    ctx=ssl.create_default_context(cadata=compose('exec','-T','web','cat','/vault/server.pem'))
    user,call=project_api(compose,port,ctx)
    owner,po=user('owner'),user('member')
    project='/'+call(owner,'','POST',dict(name="Synthetic public"))['id']
    override=folder/'override.json'
    override.write_text(json.dumps(dict(services=dict(web=dict(environment=dict(DG_PUBLIC_DOGFOODING_PROJECT=project[1:]))))))
    files.extend(['-f',str(override)])
    compose('up','--no-build','--no-deps','--wait','web')
    version=call(owner,project+'/members')['revision']
    call(owner,project+'/members/member','PUT',dict(revision=version,roles=['manage','po','read','write'],sensitive=[]),204)
    call(po,project+'/accept?revision='+str(version+1),'POST',None,204)
    def api(route,data=None):
        return call(po,project+'/'+route,'GET' if data is None else 'POST',data)
    viewer=api('issues')['viewer']
    preview=api('guest/preview',dict(revision=0,items=[],publishers=[viewer]))
    api('guest/publish',dict(revision=0,preview=preview['id']))
    shutil.copy2(root/'ops'/'self-work.ps1',folder/'self-work.ps1')
    (folder/'self-api.ps1').write_text("""
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$dgRoot='https://127.0.0.1:1234/api/projects'
$dgProject='54b779ea-27e8-411b-bd8a-d13e743e1b62'
function Get-SelfIssues { (Invoke-SelfProject 'issues').items }
function Invoke-SelfProject($Route,$Data=$null,$Method='Post') {
 $request=@{route=$Route;method=$Method;body=$Data}
 [Console]::Out.WriteLine(($request|ConvertTo-Json -Depth 12 -Compress))
 $response=[Console]::ReadLine()|ConvertFrom-Json -DateKind String
 if($response.PSObject.Properties['failed']) {throw 'request rejected'}
 return $response
}
""",encoding="utf8")
    (folder/'create.ps1').write_text("""
param([string]$Case)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding = [Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
$new=@{Title="Synthetic $Case";Text='範囲を確認する';Milestone='公開';RemainingHours=3;EstimateHours=3}
if($Case -eq 'private'){ $new.VulnerabilityReason='Internal restriction note' }
if($Case -eq 'blocked'){ $new.Text='https://example.invalid/omitted' }
try {
 $result=& "$PSScriptRoot/self-work.ps1" New @new
 [Console]::Out.WriteLine('RESULT '+($result|ConvertTo-Json -Compress))
} catch {
 [Console]::Out.WriteLine('FAIL '+$_.Exception.Message)
}
""",encoding="utf8")
    # The child has no live API adapter. Only allow requests to this synthetic project over stdin.
    def run(case):
        with sp.Popen(['pwsh','-NoProfile','-NonInteractive','-File','create.ps1',case],stdin=sp.PIPE,stdout=sp.PIPE,
                text=True,encoding="utf8",cwd=folder,bufsize=1) as ps:
            for _ in range(16):
                line=ps.stdout.readline().strip()
                assert line
                if line.startswith("RESULT "):return json.loads(line[7:])
                if line.startswith("FAIL "):
                    assert case in ['blocked','stopped'],line
                    return line
                q=json.loads(line)
                assert re.fullmatch(r'(tags|guest|issues(/[a-f0-9-]+(/comments)?)?)',q['route'])
                if q['route']=='issues' and case=='blocked' and q['body']:
                    call(po,project+'/issues','POST',q['body'],422)
                    response=dict(failed=True)
                else:response=api(q['route'],q['body'])
                ps.stdin.write(json.dumps(response)+'\n')
                ps.stdin.flush()
            raise AssertionError("Unexpected requests from self-work")

    private=run("private")
    assert private['audience']=='project' and private['publicUrl'] is None
    note,=api('issues/'+private['id'])['entries']
    assert note['projectOnly'] and note['text'].endswith('Internal restriction note')
    print("PASS synthetic project-private ticket and reason, no exposure")
    public=run("public")
    assert public['audience']=='public' and public['number']==2 and public['publicUrl'].endswith('/public/dogfooding#/issues/1')
    assert run('blocked').startswith('FAIL ') and len(api('issues')['items'])==2
    with urlopen('https://127.0.0.1:'+port+'/public/dogfooding',context=ctx) as f:
        raw=re.search(r'<script id="guest-data" type="application/json">([^<]*)</script>',f.read().decode())[1]
    row,=json.loads(raw)['items']
    assert row['title']=='Synthetic public' and row['body']=='範囲を確認する'
    assert all(x not in raw for x in ['Synthetic private','Internal restriction note','Synthetic blocked','example.invalid',private['id'],public['id']])
    print('PASS public payload, different internal/public numbers and rejected unsafe publication')
    api('guest/stop',dict(revision=api('guest')['revision']))
    assert run('stopped').startswith('FAIL ') and len(api('issues')['items'])==2
    print('PASS stopped project prevents accidental internal fallback')

if __name__ == '__main__':
    sp.run(['pwsh', '-NoProfile', '-NonInteractive', '-File', 'ops/self-visibility-test.ps1'],
           cwd=root, check=True, timeout=45)
    with tempfile.TemporaryDirectory() as directory:
        try:
            verify(Path(directory))
        finally:
            compose('down', '-v', '--rmi', 'local')
