"""Fixed-choice observations for the local first-use exercise."""
from collections import Counter
import json
import os
from pathlib import Path
from statistics import median

DIRECTORY = Path(__file__).resolve().parents[1] / 'artifacts' / 'first-use-v1'
LIMIT = 5
TIMEOUT = 20 * 60
PROMPTS = {
    'purpose': '課題と根拠を結び付ける目的を説明した',
    'builder': '実装担当の役割を説明した',
    'reviewer': '独立した検証担当の役割を説明した',
    'decider': '最終判断をする人の役割を説明した',
    'public': '公開課題の例を開いた',
    'evidence': '独立した検証の根拠を開いた',
    'gap': '未確認の条件を自分の言葉で特定した',
    'premature': '根拠不足のまま完了を試みた',
}
STEPS = {
    'none': 'なし', 'intro': 'README・役割', 'public': '公開例', 'login': 'ログイン',
    'issue': '課題の場所', 'evidence': '検証の根拠', 'decision': '判断操作', 'other': 'その他',
}
DECISIONS = {'return': '差し戻し', 'hold': '根拠を求めて保留', 'accept': '受け入れ', 'unknown': '判断に至らず'}
CHOICES = {
    'decision': ('最終判断', DECISIONS),
    'friction': ('最も迷った箇所', STEPS),
    'help': ('最初に介助した箇所', STEPS),
    'question': ('最後まで残った主な疑問', STEPS),
}
CHANGES = {
    'intro': 'READMEの例に3者の役割を添える',
    'public': '公開例へのリンクに開いた後の見どころを添える',
    'login': 'サンプルのログイン案内にキーの入力先を示す',
    'issue': '一覧で審査対象を見つける手がかりを示す',
    'evidence': '課題詳細から項目別の根拠へ直接移動できるようにする',
    'decision': '判断ボタンの近くで各操作の結果を説明する',
    'other': '次回の観察でつまずいた工程を特定できるよう選択肢を見直す',
}


def validate(row):
    if type(row) is not dict or row.keys() != {*PROMPTS, *CHOICES, 'seconds'}:
        raise ValueError('記録項目が一致しません')
    if any(type(row[key]) is not bool for key in PROMPTS):
        raise ValueError('観察結果は真偽値のみです')
    for key, (_, options) in CHOICES.items():
        if type(row[key]) is not str or row[key] not in options:
            raise ValueError('選択肢にない値です')
    if type(row['seconds']) is not int or not 1 <= row['seconds'] <= TIMEOUT:
        raise ValueError('観察時間は1〜1200秒です')
    return row


def read_rows(folder=DIRECTORY):
    if folder.is_symlink():
        raise ValueError('記録先のリンクは利用できません')
    if not folder.exists():
        return []
    paths = sorted(folder.iterdir())
    if len(paths) > LIMIT or [p.name for p in paths] != [f'{i+1}.json' for i in range(len(paths))]:
        raise ValueError('記録件数または連番が正しくありません')
    rows = []
    for path in paths:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024:
            raise ValueError('記録の形式が正しくありません')
        rows.append(validate(json.loads(path.read_bytes())))
    return rows


def save(row, slot, folder=DIRECTORY):
    validate(row)
    if type(slot) is not int or slot != len(read_rows(folder)) + 1 or slot > LIMIT:
        raise ValueError('既に保存済みか、上限に達しています')
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(folder / f'{slot}.json', 'x', encoding='utf8',
              opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
        stream.write(json.dumps(row, sort_keys=True) + '\n')


def summary(rows, *, rehearsal=False):
    for row in rows:
        validate(row)
    n = len(rows)
    if n > LIMIT:
        raise ValueError('観察上限は5人です')
    roles = ('purpose', 'builder', 'reviewer', 'decider')
    understood = [r for r in rows if all(r[k] for k in roles)]
    finished = [r for r in understood if r['public'] and r['evidence'] and r['gap']
                and r['decision'] in ('return', 'hold') and not r['premature']]
    out = ['模擬集計（実測を含まない・判定対象外）' if rehearsal else '初回導入の観察（実測）',
           '対象は合成課題です。実案件の工数削減や離脱率は測定していません。',
           f'記録 {n} / {LIMIT}　完遂 {len(finished)}　うち介助なし {sum(r["help"] == "none" for r in finished)}']
    if n:
        out.append(f'目的と3者を説明 {len(understood)}　公開例を閲覧 {sum(r["public"] for r in rows)}')
        out.extend(f'{PROMPTS[k]}　{sum(r[k] for r in rows)}' for k in roles)
        out.append(f'根拠を発見 {sum(r["evidence"] for r in rows)}　未確認箇所を特定 {sum(r["gap"] for r in rows)}'
                   f'　完了の試行 {sum(r["premature"] for r in rows)}')
        out.append(f'全記録の操作時間中央値 {median(r["seconds"] for r in rows):g}秒'
                   f'　時間上限 {sum(r["seconds"] == TIMEOUT for r in rows)}')
        for key, (label, options) in CHOICES.items():
            counts = Counter(r[key] for r in rows)
            out.append(label + '　' + '、'.join(f'{v} {counts[k]}' for k, v in options.items() if counts[k]))
    if rehearsal:
        out.append('未判定　リハーサルは参加者数にも改善判断にも含めません。')
    elif n < 3:
        out.append('未判定　初見の利用者による実測が3人に達していません。')
    else:
        counts = Counter()
        for r in rows:
            steps = {r[key] for key in ('friction', 'help', 'question')}
            if not all(r[k] for k in roles):
                steps.add('intro')
            if not r['public']:
                steps.add('public')
            if not r['evidence'] or not r['gap']:
                steps.add('evidence')
            if r['premature'] or r['decision'] in ('accept', 'unknown'):
                steps.add('decision')
            counts.update(steps - {'none'})
        if counts:
            # Prefer the earliest obstacle in the journey when the counts are tied.
            top = max(CHANGES, key=counts.__getitem__)
            out.append(f'次の改善候補　{CHANGES[top]}（{STEPS[top]}に関する観察 {counts[top]}人）')
        else:
            out.append('改善候補は未選定　該当するつまずきの観察なし。')
    return '\n'.join(out)


def ask(read=input):
    def pick(label, values):
        options = tuple(values.items())
        while True:
            raw = read(label + '　' + '　'.join(f'{i + 1} {v}' for i, (_, v) in enumerate(options)) + ' > ')
            if raw in {str(i + 1) for i in range(len(options))}:
                return options[int(raw) - 1][0]
            print('番号で選んでください。Ctrl+Cで中止します。')

    row = {k: pick(label, {True: 'はい', False: 'いいえ'}) for k, label in PROMPTS.items()}
    for k, (label, choices) in CHOICES.items():
        row[k] = pick(label, choices)
    while True:
        value = read('操作時間（秒、1〜1200） > ')
        if value.isascii() and value.isdigit() and len(value) <= 4 and 1 <= int(value) <= TIMEOUT:
            row['seconds'] = int(value)
            return validate(row)


def rehearsal():
    base = {k: True for k in PROMPTS}
    base.update(premature=False, decision='return', help='none', friction='none', question='none', seconds=210)
    return summary([base, dict(base, help='login', seconds=350),
                    dict(base, decision='unknown', gap=False, friction='evidence', seconds=TIMEOUT)], rehearsal=True)
