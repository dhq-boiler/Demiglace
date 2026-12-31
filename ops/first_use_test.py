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

CONDITIONS = {'version': 'a' * 64, 'lang': 'ja'}


def rejects(call, errors=(ValueError, demo.DemoError), *, message=None):
    try:
        call()
    except errors as error:
        assert message is None or message in str(error), error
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


def observation():
    row = dict.fromkeys(report.PROMPTS, True)
    row.update(premature=False, seconds=215, decision='hold', help='none', friction='decision', question='none')
    return row


def check_scoring(folder):
    row = observation()
    assert '3人に達していません' in report.saved_summary(folder)
    assert '未判定' in report.rehearsal() and not folder.exists()
    for field in ('purpose', 'builder', 'reviewer', 'decider', 'public', 'evidence', 'gap', 'premature'):
        bad = dict(row, **{field: not row[field]})
        assert '完遂 0' in report.summary([bad], conditions=CONDITIONS), field
    for case in ('unknown', 'accept'):
        assert '完遂 0' in report.summary([dict(row, decision=case)], conditions=CONDITIONS)
    assert '完遂 2　うち介助なし 1' in report.summary(
        [row, dict(row, help='evidence', decision='return')], conditions=CONDITIONS)
    print('PASS G1-G2 purpose, roles, independent evidence, identifying the gap and safe decision required')
    for fields in [dict(name='private'), dict(question='private'), dict(help=['login']), dict(builder=1),
                   dict(seconds=0), dict(seconds=True), dict(seconds=5.2), dict(seconds=1201)]:
        rejects(lambda: report.save(dict(row, **fields), 1, CONDITIONS, folder))
    assert not folder.exists()
    people = [
        dict(row, seconds=1), dict(row, question='evidence', help='login', friction='evidence', seconds=1200),
        dict(row, gap=False, decision='unknown', seconds=238, question='evidence', friction='evidence'),
        dict(row, friction='none', seconds=200), dict(row, seconds=215, question='decision')]
    for i, person in enumerate(people, 1):
        report.save(person, i, CONDITIONS, folder)
        result = report.saved_summary(folder)
        assert f'演習版 {CONDITIONS["version"]}　言語 ja' in result
        assert ('未判定' in result) == (i < 3)
        if i == 3:
            assert '中央値 238秒' in result and 'うち介助なし 1' in result and '時間上限 1' in result
            assert '検証の根拠に関する観察 2人' in result and result.count('次の改善候補') == 1
        if i == 4:
            assert '中央値 219秒' in result
    rejects(lambda: report.save(row, 2, CONDITIONS, folder))
    rejects(lambda: report.save(row, 6, CONDITIONS, folder))
    rejects(lambda: report.summary(people + [row], conditions=CONDITIONS))
    assert report.read_cohort(folder) == (CONDITIONS, people)
    assert '実案件の工数削減や離脱率は測定していません' in result
    tied = report.summary([dict(row, help='intro')] * 3, conditions=CONDITIONS)
    assert 'README・役割に関する観察 3人' in tied
    assert '改善候補は未選定' in report.summary([dict(row, friction='none')] * 3, conditions=CONDITIONS)
    (folder/'3.json').write_text(json.dumps(
        {'conditions': CONDITIONS, 'observation': dict(row, note='private')}), encoding='utf8')
    rejects(lambda: report.saved_summary(folder), message='3.json：匿名観察票の記録項目が一致しません。')
    print('PASS G3-G5 0..5, overflow, 1/1200 s, paired median, one improvement, duplicates and invalid forms')


def check_withdrawal(folder):
    def submit(data, slot=1, conditions=CONDITIONS, versions=None, lang=None):
        box = Mock()
        box.owned.return_value = True
        box.saved.return_value = {'box': box.name, 'slot': slot, 'conditions': conditions,
                                  'lang': lang or conditions['lang'], 'decider': 'unused-key'}
        answers = iter(data)
        try:
            with redirect_stdout(StringIO()) as out, patch.object(
                first_use, 'exercise_version', return_value=CONDITIONS['version'], side_effect=versions
            ):
                first_use.record(box, folder, lambda _: next(answers))
            return out.getvalue()
        finally:
            box.stop.assert_called_once_with(reset=True)
    submit(['0'])
    submit(['real data'])
    rejects(lambda: submit([]), (StopIteration,))
    rejects(lambda: submit(['1']), (StopIteration,))
    yes = ['1'] * 7 + ['2'] + ['1'] * 4
    reject = ['1', 'private'] + yes + ['0', '1201', '130']
    rejects(lambda: submit(['1'], versions=['b' * 64]), message='演習版が一致しません')
    rejects(lambda: submit(reject + ['1'], versions=[CONDITIONS['version'], 'b' * 64]),
            message='演習版が一致しません')
    rejects(lambda: submit(['1'], conditions={'version': CONDITIONS['version'], 'lang': 'fr'}),
            message='言語の形式')
    rejects(lambda: submit(['1'], lang='en'), message='開始時と観察対象の言語が一致しません')
    assert '模擬集計' in submit(reject, slot=0)
    submit(reject + ['0'])
    assert not folder.exists()
    submit(reject + ['1'])
    assert len(report.read_cohort(folder)[1]) == 1
    rejects(lambda: submit(['1']), message='保存済み件数が変わりました')
    rejects(lambda: submit(['1'], slot=2, conditions=dict(CONDITIONS, lang='en')), message='言語が一致しません')
    saved = (folder/'1.json').read_text('utf8')
    assert 'private' not in saved and 'unused-key' not in saved
    print('PASS G3-G5 consent withdrawal, contamination and interruption discard, no free text, single save')


def check_conditions(root):
    for name in first_use.EXERCISE_INPUTS + ('src/example.cs',):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name, encoding='utf8')
    version = first_use.exercise_version(root)
    for name in first_use.EXERCISE_INPUTS + ('src/example.cs',):
        path = root / name
        path.write_text('changed', encoding='utf8')
        assert version != first_use.exercise_version(root), name
        path.write_text(name, encoding='utf8')
    for name in ('src/obj/build.json', 'src/sub/bin/App.dll', 'runner/device.py', 'artifacts/example.json'):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'unrelated')
    assert version == first_use.exercise_version(root)
    (root / 'src/sub/page.html').write_bytes(b'new web content')
    assert version != first_use.exercise_version(root)
    (root / 'ops/usage.rs').unlink()
    rejects(lambda: first_use.exercise_version(root), message='演習版を確認できません')

    folder = root / 'cohort'
    row = observation()
    report.save(row, 1, CONDITIONS, folder)
    first = folder / '1.json'
    original = first.read_bytes()
    for changed, reason in [(dict(CONDITIONS, version='b' * 64), '演習版'), (dict(CONDITIONS, lang='en'), '言語')]:
        box = Mock()
        box.owned.return_value = False
        with patch.object(first_use, 'exercise_version', return_value=changed['version']):
            rejects(lambda: first_use.start(box, changed['lang'], True, folder), message=reason)
        box.up.assert_not_called()
        rejects(lambda: report.save(row, 2, changed, folder), message=reason)
        second = folder / '2.json'
        second.write_text(json.dumps({'conditions': changed, 'observation': row}), encoding='utf8')
        rejects(lambda: report.saved_summary(folder), message=f'2.json：{reason}が一致しません')
        second.unlink()
    assert first.read_bytes() == original
    box = Mock()
    box.owned.return_value = box.up.return_value = False
    with patch.object(first_use, 'exercise_version', side_effect=[CONDITIONS['version'], 'b' * 64]), \
            patch.object(first_use, 'Inventory'):
        rejects(lambda: first_use.start(box, 'ja', True, folder), message='演習版が一致しません')
    box.stop.assert_called_once_with(reset=True)
    assert first.read_bytes() == original
    with patch.object(first_use, 'exercise_version', return_value=CONDITIONS['version']), \
            patch.object(first_use, 'Inventory') as inventory, redirect_stdout(StringIO()):
        first_use.start(box, 'ja', True, folder)
        inventory.return_value.prepare.assert_called_once_with(2, CONDITIONS)
    first.write_text(json.dumps(row), encoding='utf8')
    legacy = first.read_bytes()
    rejects(lambda: report.saved_summary(folder), message='旧形式')
    rejects(lambda: report.save(row, 2, CONDITIONS, folder), message='旧形式')
    with patch.object(first_use, 'exercise_version', return_value=CONDITIONS['version']), \
            patch.object(first_use, 'Inventory') as inventory, redirect_stdout(StringIO()):
        rejects(lambda: first_use.start(box, 'ja', True, folder), message='旧形式')
        inventory.assert_not_called()
        first_use.start(box, 'en', False, folder)
        inventory.return_value.prepare.assert_called_once_with(0, dict(CONDITIONS, lang='en'))
    assert first.read_bytes() == legacy and list(folder.iterdir()) == [first]
    first.write_bytes(original.replace(b'"lang": "ja"', b'"lang": "en", "lang": "ja"'))
    rejects(lambda: report.saved_summary(folder), message='重複した項目')
    first.write_bytes(original)
    other = dict(row, seconds=216)
    with patch.object(report.os, 'link', side_effect=FileExistsError):
        rejects(lambda: report.save(other, 2, CONDITIONS, folder), message='保存済み件数が変わりました')
    assert report.read_cohort(folder) == (CONDITIONS, [row]) and not list(root.glob('.first-use-*'))
    print('PASS G3 same exercise and language at start, resume, save and report; legacy preserved')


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
        check_conditions(Path(tmp) / 'conditions')
        if '--offline' not in sys.argv:
            exercise(Path(tmp) / 'absent')
