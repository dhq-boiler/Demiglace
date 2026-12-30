"""#186. Exercise the real member workspace with disposable accounts and projects."""
import json
from pathlib import Path
import ssl
import subprocess as sp
import tempfile

from public_directory_test import compose, files, env, root, project_api


def exercise(temp):
    compose('up', '--build', '--wait', 'web')
    port = compose('port', 'silverhamu', '8443').rsplit(':', 1)[1]
    tls = ssl.create_default_context(cadata=compose('exec', '-T', 'web', 'cat', '/vault/server.pem'))
    key, call = project_api(compose, port, tls)
    owner = key('owner')
    keys = {name: key('desk-' + name) for name in ('manager', 'reader', 'auditor', 'visitor')}
    def create(name):
        return '/' + call(owner, '', 'POST', dict(name=name))['id']
    first, second = create('デミグラス開発'), create('別のプロジェクト')
    def member(base, name, roles, invite=True):
        rev = call(owner, base + '/members')['revision']
        call(owner, base + '/members/desk-' + name, 'PUT', dict(roles=roles, revision=rev, sensitive=[]), 204)
        if invite:
            call(keys[name], base + '/accept?revision=' + str(rev + 1), 'POST', None, 204)
    member(first, 'manager', ['manage', 'po', 'read', 'write', 'environment'])
    member(second, 'manager', ['read'])
    member(first, 'reader', ['read'])
    member(first, 'auditor', ['audit'])
    override = temp / 'override.json'
    override.write_text(json.dumps(dict(services=dict(web=dict(environment=dict(
        DG_PUBLIC_DOGFOODING_PROJECT=first[1:]))))), encoding='utf8')
    files.extend(['-f', str(override)])
    compose('up', '--no-build', '--no-deps', '--wait', 'web')
    path = first + '/guest'
    po = keys['manager']
    revision = call(po, path)['revision']
    plan = call(po, path + '/preview', 'POST', dict(revision=revision, publishers=[], items=[]))
    call(po, path + '/publish', 'POST', dict(revision=revision, preview=plan['id']))
    def browser(phase):
        sp.run(['node', str(root / 'ops/settings_ux.cjs')], cwd=root, env=env, check=True, timeout=170,
               input=json.dumps(dict(url='https://127.0.0.1:' + port, first=first, second=second,
                                     keys=keys, phase=phase)), text=True)
    snapshot = call(po, path)
    browser('regular')
    assert call(po, path) == snapshot
    member(first, 'manager', ['read'], invite=False)
    call(po, first + '/members', expect=403)
    browser('revoked')
    print('PASS G1 permission changes, no project writes and project boundaries')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder:
        try:
            exercise(Path(folder))
        finally:
            compose('down', '-v', '--rmi', 'local')
