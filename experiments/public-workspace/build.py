"""Build an offline design sample. No project connection or user-supplied documents."""
from base64 import b64encode
from html import escape
import json
from pathlib import Path

here = Path(__file__).resolve().parent
root = here.parents[1]
web = root / 'src/wwwroot'
out = root / 'artifacts/144-guest.html'


def resource(name):
    return (web / name).read_text('utf8')


def fragment(name, start, end):
    # Use the member renderer for this experiment without booting a real session.
    source = resource(name)
    return source[source.index(start):source.index(end, source.index(start) + len(start))]


def asset(name, mime):
    return 'data:' + mime + ';base64,' + b64encode((web / name).read_bytes()).decode()


def examples():
    rows = [
        (28, 'bug', 'working', '画像を貼り付けると入力位置がずれる',
         '文章の途中に画像を貼り付けたあと、次の文字が末尾に入る。画像のすぐ後ろから入力を続けられるようにする。'),
        (27, 'feature', 'review', '課題の状態をタイムラインから確認する',
         '課題の状態が変わったときに、変更前と変更後の名称を並べて表示する。'),
        (26, 'feature', 'open', 'カンバンの列をキーボードで移動する',
         '手をキーボードから離さずに、次の状態の先頭へ移動できるようにする。'),
        (25, 'improvement', 'working', '狭い画面での検索条件を整理する',
         'スマートフォンでも件名と状態を同時に指定できるようにする。'),
        (24, 'task', 'done', 'ダークモードのコントラストを確認する',
         '明るい画面と暗い画面で、状態と操作を区別できることを確認する。'),
        (23, 'bug', 'done', '英語表示で長い件名が枠からはみ出す',
         '長い単語を途中で折り返し、横スクロールせずに読めるようにした。'),
    ]
    steps = ['open','working','review','done']
    for number, kind, state, title, body in rows:
        entries = [dict(time='08:50', kind='created', audience='public', epoch=1)]
        for i in range(steps.index(state)):
            entries.append(dict(time=['09:10','12:15','15:50'][i], kind='step', audience='public', epoch=1,
                                before=steps[i], after=steps[i+1]))
        if number == 28:
            entries.extend([
                dict(time='09:25', kind='comment', audience='project', text='INTERNAL_MARKER'),
                dict(time='09:40', kind='comment', audience='group', text='LIMITED_MARKER'),
                dict(time='09:45', kind='step', audience='project', epoch=1, before='STATE_MARKER', after='review'),
                dict(time='09:50', kind='comment', audience='public', epoch=0, text='REVOKED_MARKER'),
                dict(time='09:55', kind='comment', text='LEGACY_MARKER'),
                dict(time='10:05', kind='comment', audience='public', epoch=1, text='画像を2枚貼り付けた場合もあわせて確認します。'),
                dict(time='10:06', kind='attachment', audience='public', epoch=1, text='ATTACHMENT_MARKER'),
            ])
        yield dict(project='demo', audience='public', epoch=1, number=number, type=kind, state=state,
                   title=title, body=body, events=entries, author='ACTOR_MARKER')
    yield dict(project='other', audience='public', epoch=1, number=28, title='PROJECT_MARKER')
    yield dict(project='demo', audience='project', epoch=1, number=22, title='PRIVATE_MARKER')


def project_guest(rows, active_epoch=1):
    if type(active_epoch) is not int or active_epoch < 1:
        return
    for row in rows:
        if row.get('project') != 'demo' or row.get('audience') != 'public' or row.get('epoch') != active_epoch:
            continue
        result = {k:row[k] for k in ('number','type','state','title','body')}
        events = []
        for e in row['events']:
            if e.get('audience') != 'public' or e.get('epoch') != active_epoch:
                continue
            kind = e['kind']
            if kind == 'comment':
                events.append(dict(kind=kind, time=e['time'], text=e['text']))
            elif kind == 'step':
                events.append(dict(kind=kind, time=e['time'], before=e['before'], after=e['after']))
            elif kind == 'created':
                events.append(dict(kind=kind, time=e['time']))
        yield dict(result, events=events)


def build(rows):
    css = '\n'.join(resource(name+'.css') for name in ('members','workspace','dark','preferences'))
    css = css.replace('wordmarks/parisienne.ttf', asset('wordmarks/parisienne.ttf','font/ttf'))
    shared = '\n'.join([
        fragment('workspace.js','const railItems','const actionIcons'),
        fragment('board.js','function node(','function allowed('),
        fragment('board.js','function addCards(','function assignmentLabel('),
        fragment('workspace.js','function updateStatePicks(','updateNavigation()'),
        fragment('issue-flow.js','const flowNode=', 'const flowRoute='),
        fragment('issue-flow.js','function renderFlowDiagram(', 'async function openFlow(')
    ])
    data = json.dumps(list(project_guest(rows)),ensure_ascii=True).replace('<', r'\u003c')
    template = (here/'sample.html').read_text('utf8')
    return (template.replace('/*styles*/', css)
            .replace('/*settings*/',resource('preferences.js'))
            .replace('<!--brand-->', '<img width="34" height="34" alt="" src="' +
                     escape(asset('demiglace-128.png','image/png')) + '">Demiglace')
            .replace('/*shared*/',shared).replace('/*tickets*/', data))


if __name__ == '__main__':
    html = build(examples())
    if '_MARKER' in html:
        raise RuntimeError('Unexpected data in guest sample')
    out.parent.mkdir(exist_ok=True)
    out.write_bytes(html.encode())
    print(out)
