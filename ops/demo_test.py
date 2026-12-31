"""A throwaway project exercises the documented commands and the ordinary reviewer boundary."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch
from uuid import UUID, uuid4

import demo
from unfinished_test import browser_test


def cli(name, *args):
    out, err = io.StringIO(), io.StringIO()
    start = time.monotonic()
    with patch.object(sys, 'argv', ['demo.py', *args]), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = demo.main(lambda folder: demo.Sandbox(folder, name))
    assert code == 0, err.getvalue()
    return out.getvalue(), time.monotonic() - start


def exercise(box):
    name = box.name
    guide = Path('docs/local-demo.md').read_text('utf8')
    assert '](docs/local-demo.md)' in Path('README.md').read_text('utf8')
    assert 'Recovery' in guide and '復旧' in guide
    for part in ('python ops/demo.py start', 'python ops/demo.py next', '--lang ja', '--steps',
                 'stop', 'reset --confirm notes', 'SHA-256', '2.24.4', '3.10'):
        assert guide.count(part) >= 2, part
    assert not box.owned()
    with patch.object(box, 'docker', side_effect=['container1', '{}']), patch.object(box, 'compose') as commands:
        try:
            box.stop(reset=True)
            assert False, 'owner missing'
        except demo.DemoError:
            assert not commands.called
    bad = json.loads(box.compose('config', '--format', 'json'))
    bad['services']['relay']['ports'][0]['host_ip'] = '0.0.0.0'
    try:
        box.check_config(json.dumps(bad))
        assert False, 'unsafe endpoint'
    except demo.DemoError:
        pass
    output, first = cli(name, 'start', '--lang', 'ja')
    assert '初回起動' in output and '2/3' in output
    assert box.owned() and box.up()
    lesson = demo.Notes(box, 'ja')
    assert lesson.link in output and lesson.lang == 'ja'
    assert all(lesson.info[u] not in output for u in ('alex', 'developer', 'reviewer'))
    assert len(set(lesson.info[u] for u in ('alex', 'developer', 'reviewer'))) == 3
    assert box.docker('network', 'inspect', name + '_default', '--format', '{{.Internal}}') == 'true'
    assert set(box.compose('ps', '--services', '--status', 'running').split()) == {'web', 'silverhamu', 'relay'}
    print('PASS G1 isolated one-command first launch %.1fs, private sample volumes and loopback TLS' % first, flush=True)
    first_report = lesson.api(lesson.path + '/rechecks')
    assert first_report['sampleStep'] == 'missing' and first_report['total'] == 1
    answer = first_report['request']['response']
    assert answer['account'] == 'reviewer' and answer['model'] == 'local-sample'
    assert [x['status'] for x in answer['findings']] == ['pass', 'pass', 'inconclusive']
    item = lesson.api(lesson.path)['item']
    assert item['revision'] == 4 and item['fields']['agentName'] == 'notes-builder'
    for action in ('complete', 'unneeded'):
        lesson.api(lesson.path + '/transition', dict(action=action, revision=4, reason='Missing test'), status=409)
    assert lesson.api(lesson.path)['item']['state'] == 'review'
    print('PASS G2 one synthetic issue, two checks met and reconnect missing, premature closure refused')
    box.request('invalid', '/api/projects', status=401)
    lesson.api(lesson.path + '/transition', dict(action='return', revision=4, reason='Missing test'),
               who='developer', status=403)
    lesson.api(lesson.path + '/progress', dict(text='Not the builder', revision=4, remainingHours=1),
               who='reviewer', status=403)
    members = lesson.api('/issue-agents')
    rules = {a['name']: a for a in members['items']}
    assert rules['notes-builder']['owner'] != rules['notes-check']['owner']
    assert rules['notes-check']['permissions'] == ['judge']
    assert rules['notes-builder']['permissions'] == ['builder']
    assert not (set(box.env) & {'DG_JUDGE_PROJECT', 'DG_PUBLIC_DOGFOODING_PROJECT', 'DG_PROJECT_REVIEW'})
    print('PASS G3 separate developer and judge, normal authentication, permission refusals and no live runner')
    again, _ = cli(name, 'next')
    assert '2/3' in again and lesson.api(lesson.path + '/rechecks')['total'] == 1
    browser_test('demo_ux.cjs', link=lesson.link, key=lesson.info['alex'], step='missing')
    assert lesson.api(lesson.path)['item']['state'] == 'working'
    cli(name, 'stop')
    assert not box.compose('ps', '-q', '--status', 'running')
    text, resumed = cli(name, 'start')
    assert '再開' in text and '差し戻し' in text
    assert box.up()
    after = demo.Notes(box, 'en')
    assert after.id == lesson.id and after.api(after.path)['item']['revision'] == 5
    assert after.api(after.path + '/rechecks')['total'] == 1
    print('PASS G4 pause and resume %.1fs, same sample and report, no repeated request' % resumed, flush=True)
    text, _ = cli(name, 'next')
    assert '3/3' in text
    result = after.api(after.path + '/rechecks')
    assert result['total'] == 2 and result['sampleStep'] == 'ready' and result['state'] == 'answered'
    assert all(f['status'] == 'pass' and f['evidence'] for f in result['request']['response']['findings'])
    assert after.api(after.path + '/rechecks?sequence=1')['request']['response'] == answer
    assert after.api(after.path)['item']['state'] == 'review'
    browser_test('demo_ux.cjs', link=after.link, key=after.info['alex'], step='ready')
    assert after.api(after.path)['item']['state'] == 'done'
    print('PASS G2 prior evidence intact, three checks met, explicit human acceptance')
    cli(name, 'reset', '--confirm', 'notes')
    assert not box.owned()
    print('PASS G4 reset removed only labelled demo resources and retained the checkout')
    staged, _ = cli(name, 'start', '--steps')
    assert 'Issue filed' in staged and box.up()
    english = demo.Notes(box, 'en')
    assert english.id != lesson.id
    assert english.api(english.path)['item']['state'] == 'open'
    assert 'Fix reported' in cli(name, 'next')[0]
    assert english.api(english.path + '/rechecks')['total'] == 0
    assert '2/3' in cli(name, 'next')[0]
    assert english.api(english.path + '/rechecks')['sampleStep'] == 'missing'
    print('PASS G1 step-by-step English walkthrough separates filing, fix and first review')


if __name__ == '__main__':
    uid = UUID(os.environ['DG_TEST_UUID']) if 'DG_TEST_UUID' in os.environ else uuid4()
    with tempfile.TemporaryDirectory() as tmp:
        sandbox = demo.Sandbox(tmp, 'dgtest' + uid.hex)
        try:
            exercise(sandbox)
        finally:
            sandbox.stop(reset=True)
