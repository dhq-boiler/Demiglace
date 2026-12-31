"""Check the English quick start and independent review on a disposable local stack."""
import hashlib
import json
import re
import ssl
import subprocess
from urllib.request import Request, urlopen

from public_directory_test import compose, env, project_api, root


def guide():
    readme = (root / 'README.md').read_text('utf8')
    operations = (root / 'docs/operations.md').read_text('utf8')
    opening, demo = readme.split('## Would you ship this fix?')
    assert all(word in opening for word in ('solo developers', 'small teams', 'coding agents',
                                            'separate reviewer', 'evidence before you close'))
    sample, browse = demo.split('## Explore without installing')
    browse, trial = browse.split('## Try it locally')
    assert all(word in sample for word in ('agent says', 'separate reviewer checks three cases',
                                           'Offline sync is unchecked', 'leaves issue #8 in review',
                                           'sample issues and a scripted MCP reviewer'))
    assert 'needs no account' in browse and 'Use a local project for experiments' in browse
    assert 'https://demiglace.dhq-boiler.dev/public/dogfooding#/issues/187/timeline' in browse
    assert 'Git, Docker with Linux containers, Docker Compose and PowerShell' in trial
    assert 'without an AI account' in trial and 'Keep this setup private' in trial
    assert all(word in operations for word in ('two different accounts', 'get_recheck',
                                               'answer_recheck', 'inconclusive', 'revoke the temporary'))
    headings = {re.sub(r'[^\w -]', '', title.lower()).replace(' ', '-')
                for title in re.findall(r'^#+ (.*)$', operations, re.M)}
    anchors = re.findall(r'\]\(docs/operations.md#([^)]+)\)', readme)
    assert len(anchors) >= 10 and set(anchors) <= headings
    for name in ('LICENSE', 'docs/design/README.md', 'docs/release-decision.md'):
        assert f']({name})' in readme and (root / name).is_file()
    assert sample.count('<picture>') == sample.count('alt="') == 2
    for pair in ('issue-board', 'requirements-check'):
        for theme in ('light', 'dark'):
            src = f'docs/images/{pair}-{theme}.png'
            assert sample.count(src) == 1
            data = (root / src).read_bytes()
            assert data.startswith(b'\x89PNG\r\n\x1a\n') and b'eXIf' not in data and b'tEXt' not in data
    fence = '```'
    assert trial.split(fence)[1].splitlines() == [
        'powershell', 'git clone https://github.com/dhq-boiler/Demiglace.git', 'cd Demiglace',
        'docker compose up -d --build --wait',
        'docker compose exec -T web cat /vault/server.pem | Set-Content -Encoding ascii demiglace-local.pem',
        'curl.exe --cacert demiglace-local.pem https://127.0.0.1:5188/api/status',
        'docker compose exec -T web dotnet Demiglace.dll user create-admin alex']
    assert all(cmd in trial for cmd in ('docker compose stop', 'docker compose up -d --wait'))
    language, *criteria = trial.split(fence)[3].splitlines()
    assert language == 'markdown' and len(criteria) == 3 and all(line.startswith('- [ ] ') for line in criteria)
    print('PASS English scope, adoption paths, screenshots, command sequence and operations anchors')
    return [line[6:] for line in criteria]


def review(site, tls, key, call, owner, checks):
    reviewer = key('reviewer')
    project = '/' + call(owner, '', 'POST', dict(name='Sample review'))['id']

    def api(path, body=None, user=owner, method=None, expect=200):
        return call(user, project + path, method or ('POST' if body else 'GET'), body, expect)

    api('/members/reviewer', dict(roles=['approve'], revision=1, sensitive=[]), method='PUT', expect=204)
    api('/accept?revision=2', user=reviewer, method='POST', expect=204)
    author = api('/issue-agents', dict(name='notes-builder'))['owner']
    fields = dict(title='Retrying Save creates a duplicate note', type='bug', priority='high',
                  assignee=author, agentName='notes-builder', body='\n'.join('- [ ] ' + line for line in checks))
    issue = api('/issues', dict(fields=fields))
    path = '/issues/' + issue['id']
    for action in ('start', 'review'):
        issue = api(path + '/transition', dict(action=action, revision=issue['revision']))
    api(path + '/rechecks', dict(action='request', revision=issue['revision'], sequence=0, entries=0))
    agents = api('/issue-agents')
    judge = next(item for item in agents['owners'] if item['account'] == 'reviewer')
    assert judge['id'] != author and 'judge' in judge['permissions']
    api('/issue-agents', dict(revision=agents['revision'], owner=judge['id'],
                              name='independent-check', permissions=['judge']), method='PUT')
    client = api('/clients', dict(name='independent-check', agentName='independent-check', minutes=15,
                                  scopes=['govern'], model='demo-verifier', issue=issue['id']), user=reviewer)

    def tool(name, arguments):
        payload = dict(jsonrpc='2.0', id=1, method='tools/call', params=dict(name=name, arguments=arguments))
        request = Request(site + '/mcp', json.dumps(payload).encode(), headers={
            'Content-Type': 'application/json', 'Authorization': 'Bearer ' + client['token'],
            'Accept': 'application/json, text/event-stream', 'MCP-Protocol-Version': '2025-06-18'})
        with urlopen(request, context=tls, timeout=10) as response:
            data = response.read().decode()
        reply = json.loads(next((s[6:] for s in data.splitlines() if s.startswith('data: ')), data))['result']
        assert not reply.get('isError')
        return reply['content'][0]['text']

    basis = json.loads(tool('get_recheck', dict(issue=issue['id'])))
    assert [row['label'] for row in basis['criteria']] == checks
    evidence = ['The retry kept one note.', 'Two distinct notes survived.', 'The phone stayed online.']
    facts = [dict(key=row['key'], status='pass' if i < 2 else 'inconclusive', evidence=evidence[i])
             for i, row in enumerate(basis['criteria'])]
    tool('answer_recheck', dict(issue=issue['id'], requestId=basis['id'], outcome='inconclusive',
                                artifact=hashlib.sha256(b'Synthetic sample').hexdigest(),
                                report='Repeat the missing reconnect case.', findings=facts))
    result = api(path + '/rechecks')
    assert api(path)['item']['state'] == 'review' and result['state'] == 'answered'
    assert [x['status'] for x in result['request']['response']['findings']] == ['pass', 'pass', 'inconclusive']
    print('PASS independent MCP reviewer, two passes, reconnect unverified, issue remains in review')


def exercise(checks):
    compose('up', '-d', '--build', '--wait')
    certificate = compose('exec', '-T', 'web', 'cat', '/vault/server.pem')
    tls = ssl.create_default_context(cadata=certificate)

    def local():
        port = compose('port', 'silverhamu', '8443').rsplit(':', 1)[1]
        url = 'https://127.0.0.1:' + str(int(port))
        with urlopen(url + '/api/status', timeout=10, context=tls) as result:
            status = json.load(result)
        assert status['worker'] and not status['warning']
        return url, project_api(compose, port, tls)

    site, (key, call) = local()
    owner = key('alex', 'create-admin')
    body = '\n'.join('- [ ] ' + item for item in checks)
    subprocess.run(['node', 'ops/readme_walkthrough_ux.cjs'], env=env, cwd=root, check=True, timeout=110,
                   input=json.dumps(dict(site=site, key=owner, text=body)).encode())
    review(site, tls, key, call, owner, checks)
    compose('stop')
    compose('up', '-d', '--wait')
    assert compose('exec', '-T', 'web', 'cat', '/vault/server.pem') == certificate
    _, (_, resumed) = local()
    assert len(resumed(owner)['projects']) == 2
    print('PASS stop and resume preserve local TLS, worker and both projects')


if __name__ == '__main__':
    criteria = guide()
    try:
        exercise(criteria)
    finally:
        compose('down', '-v', '--rmi', 'local')
