"""Owner-operated Lightsail snapshot. Stops only the demiglace Compose project."""
import os
from pathlib import Path
import re
import subprocess as sp
from datetime import datetime, timezone
import sys

import backup

HOST = 'lightsail-web'
HOME = Path(os.environ['LOCALAPPDATA']) / 'Demiglace'
SSH = ['ssh', '-o', 'BatchMode=yes', HOST]


def remote(command, **kwargs):
    return sp.check_output([*SSH, command], **kwargs)


def protected_key(path, create=False):
    # Nothing secret crosses a command line or a PowerShell text pipeline.
    action = """
$key=[Security.Cryptography.RandomNumberGenerator]::GetBytes(32)
$sealed=[Security.Cryptography.ProtectedData]::Protect($key,$null,'CurrentUser')
$file=[IO.File]::Open($env:DG_KEY_PATH,'CreateNew','Write','None')
try { $file.Write($sealed) } finally { $file.Dispose() }
""" if create else """
$key=[Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes($env:DG_KEY_PATH),$null,'CurrentUser')
"""
    data = sp.check_output(['pwsh','-NoProfile','-Command',
        "$ErrorActionPreference='Stop'\n"+action+"\n[Console]::OpenStandardOutput().Write($key)"],
        env={**os.environ, 'DG_KEY_PATH': str(path)})
    if len(data) != 32:
        raise RuntimeError('Invalid key length')
    return data


def capture():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    path = HOME / 'snapshots' / (stamp + '.dgb')
    path.parent.mkdir(exist_ok=True)
    key = protected_key(path.with_suffix('.dpapi'), True)
    if key != protected_key(path.with_suffix('.dpapi')):
        raise RuntimeError('DPAPI round trip failed')
    tmp = remote('umask 077; mktemp -d /dev/shm/demiglace.XXXXXXXX').decode().strip()
    if not re.fullmatch(r'/dev/shm/demiglace\.[a-zA-Z0-9]{8}', tmp):
        raise RuntimeError('Invalid stage')
    print('Stage', tmp, 'target', path, flush=True)
    remote(f'set -e; mkdir {tmp}/ops; cd /opt/demiglace; docker compose config -q; docker image inspect python:3.12-slim-bookworm >/dev/null; test "$(docker compose ps --services --status running | sort | xargs)" = "silverhamu web worker"')
    sp.run(['scp','-q','ops/backup.py','ops/volume_archive.py',HOST+':'+tmp+'/ops/'],check=True,cwd=backup.ROOT)
    script = f"""set -eu
umask 077
cd {tmp}
export COMPOSE_FILE=/opt/demiglace/compose.yaml
cleanup() {{
    rm -f {tmp}/key
    if [ "$(docker compose -p demiglace ps --services --status running | sort | xargs)" != "silverhamu web worker" ]; then
        docker compose -p demiglace up -d --no-recreate --no-build --pull never --wait --wait-timeout 90
    fi
}}
trap cleanup EXIT
python3 -B ops/backup.py create --project demiglace --key key --archive snapshot.dgb
"""
    remote(f'cat > {tmp}/job',input=script.encode())
    # Pass the key to the service itself so a dropped SSH session cannot strand it on disk before startup.
    unit = 'dg-snapshot-'+stamp
    command = f"sudo -n systemd-run --unit={unit} --uid=ubuntu --gid=ubuntu --collect --pipe --wait /bin/bash -ec 'umask 077; cd {tmp}; cat >key; exec bash job >result 2>&1'"
    result = sp.run([*SSH,command],input=key)
    print(remote(f'cat {tmp}/result').decode())
    result.check_returncode()
    partial = path.with_suffix('.partial')
    with partial.open('xb') as out:
        sp.run([*SSH,'cat '+tmp+'/snapshot.dgb'],stdout=out,check=True)
    with partial.open('rb') as stream:
        backup.decrypt(stream,key)
    partial.rename(path)
    remote(f'cd {tmp} && rm -f ops/backup.py ops/volume_archive.py job result snapshot.dgb && rmdir ops && rmdir {tmp}')
    print('Verified',path)


if __name__ == '__main__':
    if sys.argv[1:] != ['--stop-demiglace']:
        sys.exit('Explicit --stop-demiglace required')
    capture()
