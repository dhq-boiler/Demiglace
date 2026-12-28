"""Run only bundled checks. Never pass issue input or arbitrary child output to the model."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


def run(script, *args, require=()):
    cmd = [sys.executable, '-B', '-u', '-X', 'utf8', 'ops/'+script, *args]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, encoding='utf8', errors='replace')
    lines = result.stdout.splitlines()
    for line in lines:
        print('|', line)
    result.check_returncode()
    for prefix in require:
        assert sum(line.startswith('PASS '+prefix) for line in lines) == 1, prefix


def observe(n, text):
    print(f'PASS #{number} check{n}: {text}', flush=True)


def read_fixed(name, digest):
    data = (Path('docs')/name).read_bytes()
    assert hashlib.sha256(data).hexdigest() == digest
    return data.decode('utf8')


def projects():
    run('project_justice_test.py', '-v')
    run('justice_test.py', '--scope', '--projects', '--queue-only', '--acceptance',
        require=['G2 duplicate project', 'G1/G2 two projects', 'G3 persisted product',
                 'scoped authentication', 'failure, inconclusive', 'PMO dependency chain',
                 'comments, charter amendment', 'PMO stale waits'])
    observe(1, '単一・2案件の合成受付で鍵の混用401、重複設定拒否、同番号の別案件に依頼なし。異なる版・検証一式・証拠を拒否。')
    observe(2, '再起動後も同じ依頼を保持。期限境界・取消・中断時の再実行なし。証拠不足・改版・停止・依存待ちで完了を抑止。')
    rec = json.loads(read_fixed('postwp-first-receipt.json',
                                 '6525962587f94a37d9968aea0e7f0aee9391b7caecc59c7ee6b7b04d18ed3a59'))
    assert (rec['number'],rec['revision'],rec['sequence'],rec['result']) == (1,3,1,'accepted')
    assert rec['commit'].startswith('62e9e4c') and rec['proof'] != rec['digest']
    assert rec['findings'] == [dict(key=key,status='pass') for key in
                               [*(f'item-{n}' for n in range(1,8)), 'assessment']]
    observe(3, '引継ぎ用の固定受入れ記録でPostWP #1 v3、62e9e4cの合成画像7件と評価1件が初回で全件合格・accepted。原本ログ2634092bと回答49c6f267は別。')


def research():
    report = read_fixed('ai-development-research.md',
                        '2230dfdc37f6661991b212c21b45b93aaff6ec78914bd9184861dd2a47c80561')
    sources = {'Google':'blog.google','Apple':'www.apple.com','Meta':'www.dwarkesh.com',
               'Amazon':'www.aboutamazon.com','Microsoft':'www.microsoft.com',
               'OpenAI':'blog.samaltman.com','Anthropic':'www.dwarkesh.com','Elon Musk':'ceointerviews.ai'}
    first, *sections = report.split('\n### ')
    assert 'https://fullswing.dena.com/' in first and 'https://engineering.dena.com/' in first
    assert len(sections) == len(sources)
    for (subject, domain), section in zip(sources.items(),sections):
        assert section.startswith(subject) and 'https://'+domain+'/' in section
        assert section.count('**応用案**') == 1
    assert all(text in report for text in ('目標','将来予測と導入実績','CEO個人の発言とは区別','テスト設計工数'))
    observe(1, '課題掲載の固定報告で海外8対象とDeNAの出典を照合。Appleの発言とXcode施策、Metaの予測と実績、DeNAの目標とテスト設計工数を区別。')
    plan = report.split('## PostWPで小さく試す順序')[1]
    assert len(re.findall(r'^\d\. ',plan,re.M)) == 4
    assert all(text in plan for text in ('検証手順','準備・確認時間','再発と誤合格','比較基準','単独の成功例'))
    observe(2, '海外8節の応用案とPostWPの4施策を確認。人の準備・確認時間、差し戻し理由、再発、誤合格を比較基準から追い、単独事例で削減を推計しない。')


if __name__ == '__main__':
    number = int(sys.argv[1])
    {117:projects,118:research}[number]()
    print('PASS review scope',number)
