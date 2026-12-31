"""Local, scripted notes review. Uses only the regular authenticated Demiglace APIs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, ProxyHandler, HTTPSHandler, HTTPRedirectHandler
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
STAMP = 'dev.demiglace.notes-sample'
LABEL = 'com.docker.compose.project'
VOLUMES = ('credentials', 'database', 'evidence', 'attachments', 'vault', 'dispatch_log')
CHECKS = {
    'en': ['Save one copy when the client retries a request.',
           'Keep both notes when their content is identical.',
           'Sync offline changes when the phone reconnects.'],
    'ja': ['保存を再試行してもメモは1件だけ。', '内容が同じ別のメモは2件とも残る。',
           'オフラインでの変更は再接続すると同期される。'],
}


class DemoError(Exception):
    pass


def require(ok, message):
    if not ok:
        raise DemoError(message)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Sandbox:
    def __init__(self, folder, name=None, *, study=False):
        prefix = 'dgstudy' if study else 'dgnotes'
        self.profile = 'first-use-v1' if study else 'notes-v1'
        stamp = hashlib.sha256(str(ROOT).encode()).hexdigest()[:20]
        self.name = name or prefix + stamp
        require(re.fullmatch(prefix + r'[a-f0-9]{20}|dgtest[a-f0-9]{32}', self.name), 'Invalid sample ID')
        self.env = {k: v for k, v in os.environ.items()
                    if not k.upper().startswith(('COMPOSE_', 'DG_', 'DEMIGLACE_'))}
        self.env.update(DEMIGLACE_PORT='0', COMPOSE_DISABLE_ENV_FILE='1', COMPOSE_PROJECT_NAME=self.name)
        self.env.pop('BUFFER_BYTES', None)
        self.env.pop('RETAINED_BYTES', None)
        host = self.env.get('DOCKER_HOST') or self.docker('context', 'inspect', '--format',
                                                         '{{.Endpoints.docker.Host}}')
        require(host.startswith(('unix:///', 'npipe:////./pipe/')) and
                not (self.env.get('DOCKER_CONTEXT') and self.env.get('DOCKER_HOST')),
                'Use a local Docker engine')
        empty = Path(folder) / 'empty.env'
        empty.touch()
        override = Path(folder) / 'sample.json'
        stamp = dict(labels={STAMP: self.name})
        services = {k: dict(**stamp, restart='no') for k in ('init', 'silverhamu', 'web', 'worker')}
        services['web']['environment'] = {'DG_LOCAL_SAMPLE': self.profile}
        # Internal networks cannot publish a port on every Docker engine. Only the TCP relay
        # joins the edge network. It has neither database volumes nor the HTTPS private key.
        relay = ('pid /tmp/nginx.pid; error_log stderr; events {} stream { server { listen 8443; '
                 'proxy_pass silverhamu:8443; proxy_timeout 10m; } }')
        services['relay'] = dict(**stamp, restart='no', user='65534', read_only=True,
            image='nginx:stable-alpine@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce',
            networks=['default', 'edge'], ports=['127.0.0.1:0:8443'], cap_drop=['ALL'], tmpfs=['/tmp'],
            depends_on={'web': {'condition': 'service_healthy'}},
            entrypoint=['sh', '-ec', f"echo '{relay}' >/tmp/local.conf; exec nginx -c /tmp/local.conf -g 'daemon off;'"])
        ports = Path(folder) / 'ports.yaml'
        ports.write_text('services:\n  silverhamu:\n    ports: !reset []\n', 'ascii')
        override.write_text(json.dumps(dict(services=services, volumes={k: stamp for k in VOLUMES},
                                            networks={'default': dict(**stamp, internal=True), 'edge': stamp})), 'utf8')
        self.args = ['compose', '--env-file', str(empty), '--project-directory', str(ROOT),
                     '-p', self.name, '-f', str(ROOT / 'compose.yaml'), '-f', str(ports), '-f', str(override)]
        self.check_config(self.compose('config', '--format', 'json'))

    def docker(self, *args, data=None, timeout=45):
        result = subprocess.run(['docker', *args], input=data, cwd=ROOT, env=self.env, capture_output=True,
                                timeout=timeout)
        # Never echo a child process or a response that may contain a personal key.
        require(result.returncode == 0, 'Docker operation failed (' + args[0] + ')')
        return result.stdout.decode('utf8').strip()

    def compose(self, *args, **kw):
        return self.docker(*self.args, *args, **kw)

    def check_config(self, raw):
        cfg = json.loads(raw)
        services = cfg['services']
        require(cfg['name'] == self.name and set(services) == {'init', 'silverhamu', 'web', 'worker', 'relay'}
                and set(cfg['volumes']) == set(VOLUMES) and set(cfg['networks']) == {'default', 'edge'}
                and cfg['networks']['default']['internal'], 'Unexpected Compose project')
        for area in ('volumes', 'networks'):
            for k, item in cfg[area].items():
                require(item['name'] == self.name + '_' + k and not item.get('external')
                        and item['labels'].get(STAMP) == self.name, 'Unexpected storage or network')
        for k, service in services.items():
            require(service['labels'].get(STAMP) == self.name and service['restart'] == 'no'
                    and not service.get('privileged') and not service.get('container_name')
                    and all(m['type'] == 'volume' and m['source'] in VOLUMES for m in service.get('volumes', [])),
                    'Unsafe sample service')
            for port in service.get('ports', []):
                require(k == 'relay' and port['host_ip'] == '127.0.0.1' and port['target'] == 8443
                        and str(port.get('published', '0')) == '0', 'Expected an ephemeral loopback port')
        require(set(services['silverhamu']['networks']) == {'default'}
                and set(services['relay']['networks']) == {'edge', 'default'}
                and not services['relay'].get('volumes') and len(services['relay']['ports']) == 1
                and services['web']['network_mode'] == 'service:silverhamu'
                and services['web']['environment'] == {'DG_LOCAL_SAMPLE': self.profile}, 'Unexpected Web settings')

    def owned(self):
        found = False
        for kind, args, key in [('container', ('ps', '-aq'), '.Config.Labels'),
                                ('network', ('network', 'ls', '-q'), '.Labels'),
                                ('volume', ('volume', 'ls', '-q'), '.Labels')]:
            ids = self.docker(*args, '--filter', 'label=' + LABEL + '=' + self.name).split()
            if kind != 'container':
                # A Compose name can collide with an unlabelled, manually created volume.
                names = self.docker(kind, 'ls', '--format', '{{.Name}}', '--filter', 'name=^' + self.name + '_').split()
                require(len(ids) == len(names), 'Unknown sample resource')
            if not ids:
                continue
            labels = self.docker(kind, 'inspect', '--format', '{{json ' + key + '}}', *ids)
            require(len(labels.splitlines()) == len(ids) and all(
                (json.loads(row) or {}).get(STAMP) == self.name for row in labels.splitlines()),
                'Refusing to touch another Compose project')
            found = True
        return found

    def up(self):
        resume = self.owned()
        self.compose('up', '--wait', *([] if resume else ['--build']), 'relay', timeout=900)
        address = self.compose('port', 'relay', '8443')
        require(re.fullmatch(r'127\.0\.0\.1:[1-9][0-9]{0,4}', address), 'Unexpected endpoint')
        self.site = 'https://' + address
        pem = self.compose('exec', '-T', 'web', 'cat', '/vault/server.pem')
        self.fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()
        tls = ssl.create_default_context(cadata=pem)
        self.http = build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=tls))
        return resume

    def stop(self, reset=False):
        if self.owned():
            if reset:
                self.compose('down', '--volumes', '--rmi', 'local', timeout=100)
            else:
                self.compose('stop', 'relay', 'web', 'silverhamu', timeout=100)

    def saved(self):
        raw = self.compose('exec', '-T', 'web', 'sh', '-ec',
                           'if test -s /vault/sample.json; then cat /vault/sample.json; fi')
        return json.loads(raw) if raw else None

    def save(self, info):
        self.compose('exec', '-T', 'web', 'sh', '-ec',
                     'umask 077; cat >/vault/sample.tmp; mv /vault/sample.tmp /vault/sample.json',
                     data=json.dumps(info).encode())

    def request(self, token, path, body=None, method=None, status=200):
        headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
        if path == '/mcp':
            headers.update({'Accept': 'application/json, text/event-stream', 'MCP-Protocol-Version': '2025-06-18'})
        data = None if body is None else json.dumps(body).encode()
        req = Request(self.site + path, data, headers, method=method)
        try:
            answer = self.http.open(req, timeout=20)
        except HTTPError as exc:
            answer = exc
        with answer:
            require(answer.status == status, 'Sample request HTTP ' + str(answer.status))
            text = answer.read().decode()
        if text:
            return json.loads(next((s[6:] for s in text.splitlines() if s.startswith('data: ')), text))


def observations(lang, reconnect):
    # Two identical texts are not duplicates if they have different client request IDs.
    notes = {}
    backlog = []

    def save(request, body):
        notes.setdefault(request, body)

    save(1, 'hello')
    save(1, 'hello')
    single = len(notes)
    save(2, 'hello')
    distinct = len(notes)
    if reconnect:
        backlog.append((3, 'offline'))
        require(3 not in notes, 'Expected an offline write')
        while backlog:
            save(*backlog.pop(0))
        save(3, 'offline')
    require(single == 1 and distinct == 2 and (not reconnect or (len(notes) == 3 and notes[3] == 'offline')),
            'Unexpected sample result')
    if lang == 'ja':
        return [f'同じ依頼 1 を2回保存 → {single}件。', f'同じ本文の別依頼 2 を保存 → {distinct}件。',
                '再接続し、保留中の依頼 3 を同期して再試行 → 全3件。' if reconnect else
                '接続したまま試験したため、再接続後の同期は未確認。']
    return [f'Sent request 1 twice. Stored {single} note.', f'Same text, new request 2. Stored {distinct} notes.',
            'Reconnected, flushed request 3 and retried it. Stored 3 notes.' if reconnect else
            'The simulated phone stayed online. No reconnect evidence.']


class ReviewSample:
    def __init__(self, box, lang, steps=False):
        require(box.profile == self.profile and lang in self.checks, 'Unexpected sample profile')
        self.box = box
        self.info = box.saved()
        if not self.info:
            self.info = {'lang': lang, 'box': box.name, 'steps': steps}
            self.setup()
        require(self.info['box'] == box.name and self.info['lang'] in self.checks, 'Unknown sample')
        self.id = str(UUID(self.info['issue']))
        self.path = '/issues/' + self.id
        self.link = box.site + '/projects/' + str(UUID(self.info['project'])) + '/issues/1'
        self.lang = self.info['lang']

    def api(self, path, body=None, *, who='alex', method=None, status=200):
        return self.box.request(self.info[who], '/api/projects/' + str(UUID(self.info['project'])) + path,
                                body, method, status)

    def setup(self):
        lang = self.info['lang']
        for who in ('alex', 'developer', 'reviewer'):
            op = 'create-admin' if who == 'alex' else 'create'
            self.info[who] = self.box.compose('exec', '-T', 'web', 'dotnet', 'Demiglace.dll', 'user', op, who)
        project = self.box.request(self.info['alex'], '/api/projects', {'name': self.project_name})
        self.info['project'] = project['id']
        for who, role in [('developer', 'write'), ('reviewer', 'approve')]:
            rev = self.box.request(self.info['alex'], '/api/projects')['projects'][0]['revision']
            self.api('/members/' + who, dict(roles=[role], revision=rev, sensitive=[]), method='PUT', status=204)
            self.api('/accept?revision=' + str(rev+1), method='POST', who=who, status=204)
        for who, name, permission in [('developer', self.builder, 'builder'), ('reviewer', self.reviewer, 'judge')]:
            directory = self.api('/issue-agents')
            actor = next(row for row in directory['owners'] if row['account'] == who)
            self.api('/issue-agents', dict(revision=directory['revision'], owner=actor['id'], name=name,
                                           permissions=[permission]), method='PUT')
            if who == 'developer':
                implementer = actor['id']
        title, body = self.content(lang)
        fields = dict(title=title, type='bug', priority='high', assignee=implementer, agentName=self.builder,
                      body=body + '\n\n' + '\n'.join('- [ ] ' + line for line in self.checks[lang]))
        created = self.api('/issues', {'fields': fields})
        require(created['number'] == 1, 'Expected an empty sample')
        self.info.update(issue=created['id'], body=fields['body'], implementer=implementer)
        self.box.save(self.info)

    def review(self, follow_up):
        agent = self.reviewer
        client = self.api('/clients', dict(name=agent, agentName=agent, minutes=15,
                                            scopes=['govern'], model='local-sample', issue=self.id), who='reviewer')

        def tool(name, **params):
            call = dict(jsonrpc='2.0', id=1, method='tools/call',
                        params=dict(name=name, arguments=dict(issue=self.id, **params)))
            result = self.box.request(client['token'], '/mcp', call).get('result')
            require(result and not result.get('isError'), 'Reviewer refused ' + name)
            return result['content'][0]['text']

        try:
            basis = json.loads(tool('get_recheck'))
            require([c['label'] for c in basis['criteria']] == self.checks[self.lang], 'Edited sample checklist')
            results, report = self.verify(follow_up)
            findings = [dict(key=c['key'], status=status, evidence=detail)
                        for c, (status, detail) in zip(basis['criteria'], results, strict=True)]
            outcome = 'pass' if all(x['status'] == 'pass' for x in findings) else 'inconclusive'
            digest = hashlib.sha256(json.dumps(findings, sort_keys=True).encode()).hexdigest()
            tool('answer_recheck', requestId=basis['id'], outcome=outcome,
                 artifact=digest, report=report, findings=findings)
        finally:
            self.api('/clients/' + str(UUID(client['client']['id'])), method='DELETE', who='reviewer', status=204)

    def advance(self, staged=False):
        for _ in range(6):
            item = self.api(self.path)['item']
            fields = item['fields']
            rev = item['revision']
            result = self.api(self.path + '/rechecks')
            expected = {1: 'open', 2: 'working', 3: 'working', 4: 'review',
                        5: 'working', 6: 'working', 7: 'review', 8: 'done'}
            require(item['state'] == expected.get(rev) and fields['body'] == self.info['body']
                    and fields['assignee'] == self.info['implementer'] and fields.get('agentName') == self.builder
                    and result['entries'] == int(rev >= 3) + int(rev >= 6) and result['revision'] == rev,
                    'Sample changed. Inspect it or reset to replay')
            if rev == 8:
                return 'done'
            if rev in (1, 3, 6):
                self.api(self.path + '/transition', dict(revision=rev, action='start' if rev == 1 else 'review'),
                         who='developer')
                if staged and rev in (3, 6):
                    return 'reported'
            elif rev in (2, 5):
                text = self.progress_text(rev == 5)
                self.api(self.path + '/progress', dict(revision=rev, text=text, remainingHours=0), who='developer')
            else:
                previous = int(rev == 7)
                if result['total'] == previous:
                    self.api(self.path + '/rechecks', dict(revision=rev, action='request',
                                                         sequence=previous, entries=result['entries']))
                elif result['total'] == previous + 1 and result['state'] == 'pending':
                    self.review(rev == 7)
                else:
                    require(result['total'] == previous + 1 and result['state'] == 'answered',
                            'Unexpected review state')
                    return 'pass' if rev == 7 else 'missing'
        raise DemoError('Unexpected sample step')


class Notes(ReviewSample):
    profile = 'notes-v1'
    project_name = 'Notes · Local sample'
    builder = 'notes-builder'
    reviewer = 'notes-check'
    checks = CHECKS

    def content(self, lang):
        title = ('【サンプル】保存を再試行するとメモが重複する' if lang == 'ja'
                 else '[Sample] Retrying Save creates a duplicate note')
        body = ('ローカル演習。端末が保存を再試行しても、同じメモを二重に記録しない。' if lang == 'ja'
                else 'Local exercise. A phone retries Save after a timeout. Keep one copy per request.')
        return title, body

    def progress_text(self, follow_up):
        if self.lang == 'ja':
            text = ('サンプル実装報告。依頼IDで二重保存を防止。オンラインの2件を確認。' if not follow_up else
                    'サンプル再提出。オフラインの保留分を再接続後に送る試験を追加。')
        else:
            text = ('Sample fix. Deduplicate by request ID. Two online cases tested.' if not follow_up else
                    'Sample update. Added a reconnect test that flushes the offline queue.')
        return text

    def verify(self, reconnect):
        facts = observations(self.lang, reconnect)
        if self.lang == 'ja':
            report = 'サンプル検証。' + ('全3件を確認。判断は利用者に委ねます。' if reconnect else '再接続時の試験が必要です。')
        else:
            report = 'Sample review. ' + ('All three cases checked. You decide.' if reconnect
                                           else 'Please send this back for a reconnect test.')
        return [('pass' if i < 2 or reconnect else 'inconclusive', fact)
                for i, fact in enumerate(facts)], report


def main(factory=Sandbox):
    parser = argparse.ArgumentParser(description='Try one local review with synthetic data · ローカルの合成データで検証を体験')
    parser.add_argument('action', choices=['start', 'next', 'stop', 'reset'])
    parser.add_argument('--lang', default='en', choices=['ja', 'en'], help='Sample language on first start')
    parser.add_argument('--steps', action='store_true', help='Start with an open issue and advance with next')
    parser.add_argument('--confirm', choices=['notes'], help='Required to erase the local sample')
    args = parser.parse_args()
    ja = args.lang == 'ja'
    if args.action == 'reset' and args.confirm != 'notes':
        parser.error('To erase the sample, add --confirm notes / デモ専用データの初期化には --confirm notes が必要です。')
    t0 = time.monotonic()
    try:
        with tempfile.TemporaryDirectory() as folder:
            box = factory(folder)
            print(('ローカル演習 · 実データを入れないでください' if ja else 'Local exercise · Use sample data only'),
                  '—', box.name, flush=True)
            if args.action in ('reset', 'stop'):
                box.stop(reset=args.action == 'reset')
                print(('初期化しました。' if ja else 'Sample removed.') if args.action == 'reset' else
                      ('停止しました。' if ja else 'Paused.'), 'python ops/demo.py start')
                return 0
            print('Docker を準備中…' if ja else 'Preparing Docker…', flush=True)
            if args.action == 'next':
                require(box.owned(), 'Start the sample first')
            resume = box.up()
            sample = Notes(box, args.lang, args.steps)
            ja = sample.lang == 'ja'
            if resume and args.action == 'start':
                phase = sample.api(sample.path + '/rechecks').get('sampleStep')
                state = {'ready': 'pass', 'finished': 'done', 'retry': 'retry',
                         'submitted': 'reported', 'opened': 'open', 'missing': 'missing'}.get(phase)
                require(state, 'Check the sample state')
            elif args.steps:
                state = 'open'
            else:
                state = sample.advance(staged=sample.info.get('steps', False))
            elapsed = f'{time.monotonic() - t0:.1f}s'
            print(('再開' if ja else 'Resume') if resume else ('初回起動' if ja else 'First start'), elapsed)
            print(sample.link)
            print('HTTPS SHA-256', box.fingerprint)
            print('証明書を照合後、個人キーでログイン。' if ja
                  else 'Verify the certificate, then sign in with the personal key.')
            if sys.stdout.isatty():
                print('alex', sample.info['alex'])
            else:
                print('キーは端末で start を実行したときだけ表示。' if ja
                      else 'Run start in a terminal to see the sample key.')
            prompts = {
                'open': ('起票済み。実装担当からの報告へ。', 'Issue filed. Continue to the developer report.'),
                'reported': ('実装報告済み。独立検証へ。', 'Fix reported. Continue to independent review.'),
                'missing': ('2/3。根拠を確認し、理由付きで差し戻してください。', '2/3. Inspect the evidence and send it back with a reason.'),
                'retry': ('差し戻し後の再検証へ。', 'Continue with the reconnect test.'),
                'pass': ('3/3。画面で根拠を読み、受け入れるか判断してください。', '3/3. Read the evidence and decide in the browser.'),
                'done': ('演習終了。履歴を確認できます。', 'Finished. Review your timeline.')}
            print(prompts[state][0 if ja else 1])
            if state in ('open', 'reported', 'missing', 'retry'):
                print('次へ · Next   python ops/demo.py next')
            print('停止 · Pause  python ops/demo.py stop')
            return 0
    except (DemoError, OSError, ValueError, URLError, subprocess.SubprocessError, KeyError, StopIteration) as exc:
        print(str(exc) if isinstance(exc, DemoError) else type(exc).__name__, file=sys.stderr)
        print('Docker と空き容量を確認して同じ操作を再試行。復旧手順は docs/local-demo.md。' if ja else
              'Check local Docker and free space, then retry. See recovery in docs/local-demo.md.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
