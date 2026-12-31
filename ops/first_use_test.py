"""First-use observation: separate decisions from author claims, rehearsals from people."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
import re
from pathlib import Path
import sys
import tempfile
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

import demo
import first_use
import first_use_report as report
from unfinished_test import browser_test


def rejects(call, errors=(ValueError, demo.DemoError)):
    try:
        call()
    except errors:
        return
    raise AssertionError('Unexpectedly accepted')


def check_instructions():
    card = Path('docs/first-use-task.md').read_text('utf8')
    facilitator = Path('docs/first-use.md').read_text('utf8')
    assert card.count('](../README.md)') == 2 and 'first-use.md' not in card
    assert 'can stop' in card and '中止' in card
    assert not re.search(r'\bcomma\b', card, re.I)
    assert all(x not in card for x in ('カンマ', '差し戻し', 'inconclusive', '商品名', '2/3'))
    assert all(x in facilitator for x in ('start --observe', 'record --confirm study', 'discard --confirm study',
                                          '1200秒', '3〜5人', '同意', '未判定', '実案件', '進行役'))
    assert 'first-use.md' in Path('docs/local-demo.md').read_text('utf8')
    assert set(first_use.Inventory.checks) == set(demo.CHECKS)
    for lang, checklist in first_use.Inventory.checks.items():
        assert not set(checklist).intersection(demo.CHECKS[lang])
        assert len(checklist) == 3
    out = StringIO()
    with patch.object(sys, 'argv', ['first_use.py', '--help']), redirect_stdout(out):
        rejects(first_use.main, (SystemExit,))
    assert '観察票を開く' in out.getvalue() and '記録せずに' in out.getvalue()
    with patch.object(sys, 'argv', ['first_use.py', 'start', '--observe']), redirect_stdout(out), \
            patch.object(first_use, 'Sandbox') as sandbox:
        rejects(first_use.main)
        sandbox.assert_not_called()
    print('PASS G1 separate operator guide, participant task and guided example')


def check_scoring(folder):
    row = dict.fromkeys(report.PROMPTS, True)
    row.update(premature=False, seconds=215, decision='hold', help='none', friction='decision', question='none')
    assert '3人に達していません' in report.summary(report.read_rows(folder))
    assert '未判定' in report.rehearsal() and not folder.exists()
    for field in ('purpose', 'builder', 'reviewer', 'decider', 'public', 'evidence', 'gap', 'premature'):
        bad = dict(row, **{field: not row[field]})
        assert '完遂 0' in report.summary([bad]), field
    for case in ('unknown', 'accept'):
        assert '完遂 0' in report.summary([dict(row, decision=case)])
    assert '完遂 2　うち介助なし 1' in report.summary([row, dict(row, help='evidence', decision='return')])
    print('PASS G1-G2 purpose, roles, independent evidence, identifying the gap and safe decision required')
    for fields in [dict(name='private'), dict(question='private'), dict(help=['login']), dict(builder=1),
                   dict(seconds=0), dict(seconds=True), dict(seconds=5.2), dict(seconds=1201)]:
        rejects(lambda: report.save(dict(row, **fields), 1, folder))
    assert not folder.exists()
    people = [
        dict(row, seconds=1), dict(row, question='evidence', help='login', friction='evidence', seconds=1200),
        dict(row, gap=False, decision='unknown', seconds=238, question='evidence', friction='evidence'),
        dict(row, friction='none', seconds=200), dict(row, seconds=215, question='decision')]
    for i, person in enumerate(people, 1):
        report.save(person, i, folder)
        result = report.summary(report.read_rows(folder))
        assert ('未判定' in result) == (i < 3)
        if i == 3:
            assert '中央値 238秒' in result and 'うち介助なし 1' in result and '時間上限 1' in result
            assert '検証の根拠に関する観察 2人' in result and result.count('次の改善候補') == 1
        if i == 4:
            assert '中央値 219秒' in result
    rejects(lambda: report.save(row, 2, folder))
    rejects(lambda: report.save(row, 6, folder))
    rejects(lambda: report.summary(people + [row]))
    assert report.read_rows(folder) == people
    assert '実案件の工数削減や離脱率は測定していません' in result
    tied = report.summary([dict(row, help='intro')] * 3)
    assert 'README・役割に関する観察 3人' in tied
    assert '改善候補は未選定' in report.summary([dict(row, friction='none')] * 3)
    (folder/'3.json').write_text(json.dumps(dict(row, note='private')), encoding='utf8')
    rejects(lambda: report.read_rows(folder))
    print('PASS G3-G5 0..5, overflow, 1/1200 s, paired median, one improvement, duplicates and invalid forms')


def check_withdrawal(folder):
    def submit(data, slot=1):
        box = Mock()
        box.owned.return_value = True
        box.saved.return_value = {'box': box.name, 'slot': slot}
        answers = iter(data)
        try:
            with redirect_stdout(StringIO()):
                first_use.record(box, folder, lambda _: next(answers))
        finally:
            box.stop.assert_called_once_with(reset=True)
    submit(['0'])
    submit(['real data'])
    rejects(lambda: submit([]), (StopIteration,))
    rejects(lambda: submit(['1']), (StopIteration,))
    yes = ['1'] * 7 + ['2'] + ['1'] * 4
    reject = ['1', 'private'] + yes + ['0', '1201', '130']
    submit(reject + ['0'])
    assert not folder.exists()
    submit(reject + ['1'])
    assert len(report.read_rows(folder)) == 1
    rejects(lambda: submit(reject + ['1']))
    assert 'private' not in (folder/'1.json').read_text('utf8')
    print('PASS G3-G5 consent withdrawal, contamination and interruption discard, no free text, single save')


def exercise(folder):
    uid = UUID(os.environ['DG_TEST_UUID']) if 'DG_TEST_UUID' in os.environ else uuid4()
    with tempfile.TemporaryDirectory() as tmp:
        guided = demo.Sandbox(tmp)
        assert guided.name.startswith('dgnotes')
        rejects(lambda: demo.Sandbox(tmp, guided.name, study=True))
    with tempfile.TemporaryDirectory() as tmp:
        probe = demo.Sandbox(tmp, study=True)
        assert probe.name.startswith('dgstudy') and probe.name != guided.name
        rejects(lambda: demo.Sandbox(tmp, probe.name))
        cfg = json.loads(probe.compose('config', '--format', 'json'))
        cfg['services']['web']['environment']['DG_LOCAL_SAMPLE'] = 'notes-v1'
        rejects(lambda: probe.check_config(json.dumps(cfg)))
    for lang in ('ja', 'en'):
        with tempfile.TemporaryDirectory() as tmp:
            box = demo.Sandbox(tmp, 'dgtest' + uid.hex, study=True)
            assert not box.owned()
            try:
                out = StringIO()
                with redirect_stdout(out):
                    first_use.start(box, lang, False, folder)
                sample = first_use.Inventory(box, lang)
                assert sample.info['slot'] == 0 and sample.link in out.getvalue()
                actors = ['alex', 'developer', 'reviewer', 'decider']
                assert len({sample.info[x] for x in actors}) == len(actors)
                assert not any(sample.info[x] in out.getvalue() for x in actors)
                rejects(lambda: first_use.start(box, lang, True, folder))
                rejects(lambda: demo.Notes(box, lang))
                history = sample.api(sample.path + '/rechecks', who='decider')
                assert history['state'] == 'answered' and not history.get('sampleStep')
                assert history['total'] == 1 and len(history['request']['criteria']) == 3
                evidence = history['request']['response']
                assert evidence['account'] == 'reviewer' and evidence['outcome'] == 'inconclusive'
                assert [row['status'] for row in evidence['findings']] == ['pass', 'inconclusive', 'pass']
                assert 'Pen' in evidence['findings'][1]['evidence']
                assert 'B2' in evidence['findings'][2]['evidence']
                sample.api(sample.path + '/progress', dict(text='Not the builder', revision=4, remainingHours=1),
                           who='decider', status=403)
                assert sample.api('/clients', who='reviewer') == []
                for action in ('complete', 'unneeded', 'duplicate', 'unreproducible'):
                    sample.api(sample.path + '/transition', dict(action=action, revision=4, reason='Check export'),
                               who='decider', status=409)
                assert sample.api(sample.path)['item']['state'] == 'review'
                print('PASS G1-G2', lang, 'distinct roles and names, withheld second case, all closure paths blocked')
                browser_test('first_use_ux.cjs', link=sample.link, key=sample.info['decider'], lang=lang)
                assert sample.api(sample.path)['item']['state'] == 'working'
                answers = iter(['1'] + ['1'] * 7 + ['2', '1', '1', '1', '1', '290'])
                with redirect_stdout(out):
                    first_use.record(box, folder, lambda _: next(answers))
                assert not box.owned() and not folder.exists()
                assert '模擬集計' in out.getvalue()
            finally:
                if box.owned():
                    box.stop(reset=True)
    print('PASS G5 two clean sandboxes, no surviving records from rehearsals')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        check_instructions()
        check_scoring(Path(tmp) / 'synthetic')
        check_withdrawal(Path(tmp) / 'consent')
        if '--offline' not in sys.argv:
            exercise(Path(tmp) / 'absent')
