"""Synthetic audit retention drill. No access to the live project or its credentials."""
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp


def docker(*args, data=None):
    return sp.run(['docker', *args], input=data, stdout=sp.PIPE, check=True, timeout=90).stdout.strip()


class AuditArchive:
    def __init__(self):
        self.image = docker('image', 'inspect', 'python:3.12-slim-bookworm', '--format', '{{.Id}}').decode()
        self.labels = ['--label',os.environ['DG_REVIEW_LABEL']] if 'DG_REVIEW_LABEL' in os.environ else []
        self.volume = docker('volume', 'create', *self.labels).decode()

    def run(self, *args, data, write=False):
        mount = 'type=volume,src='+self.volume+',dst=/archive,volume-nocopy'
        return docker('run', '--pull=never', '--rm', '-i', *self.labels, '--network=none', '--read-only',
                      '--cap-drop=ALL', '--security-opt=no-new-privileges', '--pids-limit=32',
                      '--mount', mount if write else mount+',readonly', *args, data=data)

    def save(self, raw, reports):
        self.digest = hashlib.sha256(raw).hexdigest()
        self.expected = reports
        self.run(self.image, 'python', '-B', '-c',
                 "import sys; open('/archive/audit.json','xb').write(sys.stdin.buffer.read())",
                 data=raw, write=True)

    def verify(self, project):
        label = 'label=com.docker.compose.project='+project
        assert not docker('ps','-aq','--filter',label)
        assert not docker('volume','ls','-q','--filter',label)
        mounts = []
        for name in ('audit_decision.py','work_usage.py'):
            source = Path(__file__).resolve().with_name(name)
            mounts.extend(['--mount',f'type=bind,src={source},dst=/tools/{name},readonly'])
        data = dict(digest=self.digest, project=self.expected[0]['project'],
                    findings=[r['finding'] for r in self.expected])
        restored = self.run('--user=65534:65534', *mounts, self.image, 'python','-B','-c', RESTORE,
                            data=json.dumps(data).encode())
        assert json.loads(restored) == self.expected
        print('PASS read-only offline CLI recovery after source containers and volumes removed:',
              len(self.expected), 'decisions; wrong receipt refused', flush=True)

    def close(self):
        removed = docker('volume','rm',self.volume).decode()
        assert removed == self.volume
        assert not docker('volume','ls','-q','--filter','name=^'+self.volume+'$')
        print('PASS isolated audit archive cleanup', flush=True)


RESTORE = """
import errno,json,os,subprocess,sys
request=json.load(sys.stdin)
assert os.geteuid() == 65534
assert os.statvfs('/archive').f_flag & os.ST_RDONLY
try:
    open('/archive/audit.json','ab').close()
except OSError as error:
    assert error.errno in (errno.EROFS, errno.EACCES)
else:
    raise AssertionError('writable archive')

def read(finding,digest,code):
    p=subprocess.run([sys.executable,'-B','-X','utf8','/tools/audit_decision.py','/archive/audit.json',
                      '--project',request['project'],'--finding',finding,'--sha256',digest],
                     stdout=subprocess.PIPE,timeout=15)
    assert p.returncode == code
    return json.loads(p.stdout)

assert read(request['findings'][0],'0'*64,2)=={'status':'indeterminate'}
print(json.dumps([read(f,request['digest'],0) for f in request['findings']]))
"""
