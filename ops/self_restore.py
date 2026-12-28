"""Restore a known self-development snapshot in a networkless Docker namespace."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import secrets
import subprocess as sp
import tempfile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization as ser
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID as EKU, NameOID

import backup
from self_snapshot import HOME, protected_key

DOMAIN = "demiglace.dhq-boiler.dev"
PYTHON = "python:3.12-slim-bookworm"


def issue(label, issuer=None, server=False):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, label)])
    now = datetime.now(timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(name)
        .issuer_name(issuer[0].subject if issuer else name)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(hours=1))
        .add_extension(x509.BasicConstraints(ca=not issuer, path_length=None), True))
    if issuer:
        builder = builder.add_extension(x509.ExtendedKeyUsage([EKU.SERVER_AUTH if server else EKU.CLIENT_AUTH]), False)
    if server:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(DOMAIN)]), False)
    return builder.sign(issuer[1] if issuer else key, hashes.SHA256()), key


def pem(pair, private=False):
    data = pair[0].public_bytes(ser.Encoding.PEM)
    if private:
        data += pair[1].private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
    return data.decode()


def docker(*args, data=None):
    return sp.check_output(['docker', *args], input=data).decode().strip()


def check(project, compose, ux, synthetic=None):
    db = docker(*compose, 'ps', '-q', 'silverhamu')
    if not db or docker('inspect', '-f', '{{.HostConfig.NetworkMode}}', db) != 'none':
        raise RuntimeError('Network isolation required')
    upstream = docker(*compose, 'exec', '-T', 'web', 'cat', '/vault/server.pem')
    server_ca = issue('test-server')
    server = pem(issue(DOMAIN, server_ca, True), True)
    issuers = [issue('old'), issue('new')]
    clients = [pem(issue('owner', ca), True) for ca in issuers]
    probe = Path(__file__).with_name('self_probe.py').read_text(encoding='utf-8-sig')
    owner = synthetic[0] if synthetic else sp.check_output(['pwsh','-NoProfile','-Command',
        "$ErrorActionPreference='Stop';$s=Get-Content -Raw ($env:LOCALAPPDATA+'\\Demiglace\\demiglace-owner-lightsail.dpapi')|ConvertTo-SecureString;[Console]::Write(([Net.NetworkCredential]::new('', $s)).Password)"]).decode()
    phases = [(0, pem(issuers[0]), None), (1, pem(issuers[1]), None)]
    if synthetic:
        laptop = issue('laptop')
        extra = [pem(issue('owner-laptop', laptop), True),
                 pem(issue('worker', issue('worker-ca')), True)]
        phases[0:1] = [(0, pem(issuers[0]), [extra, False]),
                       (0, pem(issuers[0])+pem(laptop), [extra, True]),
                       (0, pem(issuers[0]), [extra, False])]
    labels=['--label',os.environ['DG_REVIEW_LABEL']] if synthetic and 'DG_REVIEW_LABEL' in os.environ else []
    for phase,(index, trust, devices) in enumerate(phases):
        # Destroy the previous proxy namespace member to invalidate old TLS sessions.
        proxy = docker('run','-d','--rm',*labels,'--network','container:'+db,'--tmpfs','/trial:mode=700',
                       '--entrypoint','sleep','nginx:stable-alpine','300')
        try:
            for name, content in [('server', server), ('client', trust), ('upstream', upstream),
                                  ('nginx.conf', CONFIG)]:
                docker('exec','-i',proxy,'sh','-ec','umask 077; cat > /trial/'+name,data=content.encode())
            docker('exec',proxy,'nginx','-c','/trial/nginx.conf')
            payload = json.dumps([pem(server_ca), clients, index, owner, ux, synthetic[1:] if synthetic else None,devices]).encode()
            print(docker('run','-i','--rm',*labels,'--network','container:'+db,'--tmpfs','/trial:mode=700',
                         PYTHON,'python','-c',probe,data=payload))
        finally:
            docker('rm','-f',proxy)
        if devices:
            print('PASS device', ('before enrollment: laptop denied',
                  'after enrollment: session accepted, missing key and worker with session denied',
                  'after removal: laptop denied')[phase], 'primary retained and worker denied', flush=True)


CONFIG = """
events {}
http {
  access_log off;
  server {
    listen 443 ssl;
    server_name demiglace.dhq-boiler.dev;
    ssl_certificate /trial/server;
    ssl_certificate_key /trial/server;
    ssl_client_certificate /trial/client;
    ssl_verify_client on;
    ssl_session_tickets off;
    if ($ssl_client_verify != SUCCESS) { return 403; }
    if ($ssl_server_name != demiglace.dhq-boiler.dev) { return 403; }
    location / {
      proxy_pass https://127.0.0.1:8443;
      proxy_ssl_verify on;
      proxy_ssl_trusted_certificate /trial/upstream;
      proxy_ssl_name localhost;
    }
  }
}
"""


def drill(path, ux=False):
    project = 'dgdrill'+secrets.token_hex(6)
    print('Isolated project', project, flush=True)
    key = protected_key(path.with_suffix('.dpapi'))
    with tempfile.TemporaryDirectory() as tmp:
        override = Path(tmp)/'drill.yaml'
        override.write_text(f"""services:
  silverhamu:
    ports: !reset []
    network_mode: none
    image: demiglace-silverhamu:self-01
    restart: "no"
  web:
    image: demiglace-web:{'ux-20261227' if ux else 'self-01'}
    restart: "no"
""")
        compose = ['compose','-p',project,'-f',str(backup.ROOT/'compose.yaml'),'-f',str(override)]
        docker(*compose,'config','-q')
        backup.restore(argparse.Namespace(archive=path, engine='docker', project=project), key)
        try:
            docker(*compose,'up','-d','--no-build','--pull','never','--wait','--wait-timeout','90','web')
            check(project,compose,ux)
        finally:
            docker(*compose,'down','-v')
        if docker('volume','ls','-q','--filter','label=com.docker.compose.project='+project):
            raise RuntimeError('Drill volumes remain')
        print('PASS isolated volumes removed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--ux-20261227', action='store_true')
    ux = parser.parse_args().ux_20261227
    drill(HOME/'snapshots'/('20261227T024823Z.dgb' if ux else '20261226T222410Z.dgb'), ux)

