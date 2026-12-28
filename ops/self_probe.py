"""Synthetic certificate exchange and DG-001 recovery assertions inside the isolated network."""
import hashlib
import http.client
import json
from pathlib import Path
import socket
import ssl
import sys

HOST = 'demiglace.dhq-boiler.dev'
ROOT = '/api/projects/54b779ea-27e8-411b-bd8a-d13e743e1b62'
FILES = {
    'requirements-v0.3.txt': 'f4a33134c2251b3489b106c0086c97c8821866078686712bcc7080a7a7711e95',
    'dg001-before.txt': '2a3e87ccc0ebfc614ede2a5e2bb787092c08ece49de11dab2def8780ab812a83',
    'dg001-after.txt': 'fe9d7682a838e67c84fe09f8fd0e797f5813f3d5703b4af303dc631183e07d9f'
}


def get(path, client, statuses=(200,), login=True, *, method='GET',session=None):
    ctx = ssl.create_default_context(cadata=ca)
    if client:
        Path('/trial/client').write_text(client)
        ctx.load_cert_chain('/trial/client')
    with socket.create_connection(('127.0.0.1',443),timeout=10) as sock:
        with ctx.wrap_socket(sock,server_hostname=HOST) as tls:
            auth = 'Authorization: Bearer '+token+'\r\n' if login else ''
            if session:
                auth='Authorization: Session '+session[0]+'\r\nCookie: '+session[1]+'\r\n'
            target='/api/projects/session' if method=='POST' else ROOT+path
            tls.sendall(f'{method} {target} HTTP/1.1\r\nHost: {HOST}\r\n{auth}Content-Length: 0\r\nConnection: close\r\n\r\n'.encode())
            response = http.client.HTTPResponse(tls)
            response.begin()
            if response.status not in statuses:
                raise RuntimeError(f'Unexpected HTTP {response.status} for {path}')
            if method=='POST':
                return json.loads(response.read())['id'],response.getheader('Set-Cookie').split(';')[0]
            return response.read()


if __name__ == '__main__':
    ca, clients, index, token, ux, synthetic, devices = json.load(sys.stdin)
    if synthetic:
        ROOT, FILES = synthetic
    valid = clients[index]
    get('/issues',None,(400,403))
    get('/issues',clients[1-index],(400,403))
    get('/issues',valid,(401,403),False)
    issues = {i['number']:i for i in json.loads(get('/issues',valid))['items']}
    if devices:
        (laptop,worker),enabled=devices
        get('/issues',worker,(400,403))
        if enabled:
            get('/issues',laptop,(401,403),False)
            session=get('',laptop,method='POST')
            assert session[1].startswith('__Host-demiglace=')
            rows=json.loads(get('/issues',laptop,session=session))['items']
            assert {i['number']:i for i in rows}==issues
            get('/issues',worker,(400,403),session=session)
        else:
            get('/issues',laptop,(400,403))
        print('PASS primary retained, worker denied, laptop', 'session accepted' if enabled else 'denied')
    assert set(issues)==set(range(1,12 if ux else 5))
    if ux:
        rows = '\n'.join(' '.join(str(issues[n][k]) for k in ('id','number','revision','state','title'))
                         for n in sorted(issues))
        assert hashlib.sha256(rows.encode()).hexdigest() == '484601f60e1abe4f8fdff9caf14c9c5e54864e42768af7ed2e8bccd6dac539fd'
    files = {}
    count = 0
    for n,item in issues.items():
        detail = json.loads(get('/issues/'+item['id'],valid))
        fields = detail['item']['fields']
        if n in (2,3):
            assert fields['parent']==issues[1]['id']
        if n==3:
            assert issues[2]['id'] in fields['dependencies']
        for entry in detail['entries']:
            if entry.get('kind'):
                content = get('/attachments/'+entry['id'],valid)
                count += 1
                files[entry['text']] = hashlib.sha256(content).hexdigest()
    assert count == (21 if ux else 3)
    assert FILES.items() <= files.items()
    print('PASS generation',index+1,'missing/untrusted certificate and missing key rejected,',
          len(issues),'issues, parent/dependency,',count,'attachments, 3 known hashes')

