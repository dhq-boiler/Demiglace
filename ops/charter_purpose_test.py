"""Compare the #174 amendment with the preceding charter without publishing old text."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / 'docs/review-174-receipt.json'
RULES = dict(quorum=2, requiredYes=1, separateAuthor=False, autoComplete=True, pmoAcceptance=True,
             policy=dict(revision=1, mandatory=['accessibility', 'device', 'security', 'system', 'ux']))


def digest(text):
    return hashlib.sha256(text.encode('utf8')).hexdigest()


def capture(data):
    rows = []
    for document in data['history']:
        text = document['principles']
        first, rest = text.split('### 第2条', 1)
        parts = first.rstrip('\n').split('\n\n')
        assert parts[1] == '### 第1条　目的'
        if document['revision'] >= 5:
            assert parts[5] == '### 第1条の2　貢献と継続'
            assert 'オープンソース' in parts[2] and '手戻り' in parts[3]
            assert '優先順位' in parts[6] and '任意' in parts[7] and '利用の条件にはしない' in parts[7]
        rows.append(dict(revision=document['revision'], sha256=digest(text), paragraphs=list(map(digest, parts)),
                         remainder=digest(rest), settings={k: document[k] for k in RULES}))
    public = data['published']
    assert public['kind'] == 'charter' and len(public['chapters']) == 1
    return dict(history=rows, published=dict(revision=public['revision'], sha256=digest(public['chapters'][0])))


def check(receipt):
    rows = receipt['history']
    assert [r['revision'] for r in rows] == [4, 5, 6, 7]
    old, amended, later, live = rows
    before, after = old['paragraphs'], amended['paragraphs']
    assert len(before) == 3 and len(set(after)) == len(after) == 8
    assert before == after[:2] + [after[4]] and old['remainder'] == amended['remainder']
    assert after[1] == digest('### 第1条　目的') and after[5] == digest('### 第1条の2　貢献と継続')
    assert after[1:] == later['paragraphs'][1:] == live['paragraphs'][1:]
    assert len({r['sha256'] for r in rows}) == 4
    assert receipt['published'] == dict(revision=7, sha256=live['sha256'])
    assert all(row['settings'] == RULES for row in rows)


if __name__ == '__main__':
    if sys.argv[1:] == ['--capture']:
        # Never put a raw API response, an author's identity or the amendment reason in a review bundle.
        record = capture(json.load(sys.stdin))
        check(record)
        print(json.dumps(record, indent=2))
    else:
        check(json.loads(RECEIPT.read_bytes()))
        print('PASS G1 charter 4 preserved in 5, purpose and contributions retained in 6, 7 and published 7')
        print('PASS G2 voting, PMO and five mandatory tests identical across revisions 4 to 7')
        text = (ROOT / 'README.md').read_text('utf8')
        assert text.count('## Why we build Demiglace') == 1
        purpose = text.split('## Why we build Demiglace')[1].split('[Design notes]')[0]
        assert all(s in purpose for s in ('make software for others', 'why it chose a fix', 'listen to users',
                                          'who takes on more work', 'scope or priority', 'in the way they prefer',
                                          'code, testing, documentation, and maintenance', 'always optional'))
        print('PASS G5 English purpose, user impact, maintenance costs, attribution and optional contributions')
