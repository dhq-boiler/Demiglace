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


def documents():
    if number==107:
        run('git_documents_test.py',require=[f'G{i} ' for i in range(1,6)])
        observe(1,'ローカルと合成リモートのMarkdownを47999・48000・48001字で検査。管理者による版・章固定、内部からの二重編集拒否。')
        observe(2,'3画面で分析待ち・両承認・統合全章を照合。別章改変・古い版は拒否、取得失敗と再起動から保存版を復旧。')
        return
    run('justice_scope.py','103',require=[*(f'D{i} ' for i in range(1,10)),*(f'E{i} ' for i in range(1,8))])
    if number==105:
        observe(1,'要求IDの3文書検索・出所と期待結果、変更前後の不足・重複・削除と自由記述をD1〜D9で検査。')
        observe(2,'権限外の更新を拒否し、発議と審議で差分を確認。PC・狭幅と再起動後に版、承認経路、履歴を照合。')
    else:
        observe(1,'E1〜E7で説明専用資格と入力確認、限定した原文・コード・試験、REST/MCPの権限境界、他案件の拒否を検査。')
        observe(2,'PC・狭幅で根拠行、処理と反例・設問・未確認点を確認。改版・二重回答・取消・緊急停止の拒否と再起動後の履歴を照合。')


def timelines():
    run('issue_agents_test.py','--scope','--member-history',
        require=['member timeline audit','audit operations','member timeline UI','member timeline restart'])
    run('issue_agents_test.py','--scope','--project-name',require=['project name UI','project name persistence'])
    run('issue_agents_test.py','--scope','--charter',require=['charter screen','charter permissions','charter rules'])
    observe(1,'メンバー・監査・同時刻の通知・プロジェクト名・憲法の合成履歴で古い順、追加取得、再読込、再起動を検査。')
    observe(2,'PCと狭幅で管理者・監査人・閲覧者の権限に応じた履歴の表示、移動とAPIの取得順維持を確認。')


def delegation():
    run('justice_scope.py','7',require=['G03 sandbox isolation','G1 delegation','G03 peer revocation',
        'G03 cancellation','G03 work orders','A22 expired order','A22 expired deadline',
        'emergency stop removes','emergency stop interrupts','review scope 7'])
    observe(1, 'PCと狭幅で操作・環境ごとの委任条件を表示。責任者、隔離実装の自律許可、承認待ち、公開・追加課金の禁止を照合。')
    observe(2, '実装者の設定変更と課題による制限解除は403。三権の役割・議決・予約上限を照合。')
    observe(3, '範囲外のパス・証拠なし・期限切れ・予算超過・再試行上限、担当失効と緊急停止を確認。隔離コンテナを回収。')
    observe(4, '旧版・設定変更後・二重の承認と取得を拒否し、保留・拒否・承認・再開の履歴と1回だけの着手を確認。')


def inspections():
    run('justice_scope.py','103',require=['I1 ','I2 ','I3 ','I4 ','tool UI inspection ','tool UI inspectionFailed ','review scope 103'])
    observe(1,'合成の画像破棄課題の期待結果と要件定義・基本・詳細設計の3文書を指定。章、原文、版を照合し、別案件と閲覧専用の依頼を拒否。')
    observe(2,'矛盾、曖昧、記載漏れの3件。画面の非表示と登録前送信を分けたテスト例、決定事項を保持。原文外の引用を拒否。')
    observe(3,'既存規定の出典と誤検出の見送り、保留、採用理由を照合。PC・狭幅で発議の下書きに引継ぎ、課題と文書を維持。')
    observe(4,'文書未取得・専用AI未設定時の状態値「未確認」を照合。権限不足は403で依頼数不変。分析失敗時に画面が「未確認・分析失敗」を表示し「指摘なし」を出さないことを確認。改版後の回答は409、旧版の採否・引用を再起動後も保持。')


def procedures():
    run('justice_scope.py','121',require=['P1 ','P2 ','P3 ','P4 ','tool UI procedure','review scope 121'])
    observe(1,'合成Gitの手順コミットで製品ID・PythonイメージID・入力・項目・期待値・出力・廃棄を固定。作業ツリー変更後も承認した版から実行。')
    observe(2,'権限外の承認、別製品同番号、版や条件の不一致、重複実行を拒否。課題本文の任意指示は渡さず、手順側と対象側を分離。')
    observe(3,'ネットワークなしの新規コンテナを正常・中断時とも回収。固定イメージの不一致は判定保留、再承認の案内と失効を照合。')
    observe(4,'2件で同じ手順を別承認。期待2に対し実測2と0の合否と項目別証跡をPC・狭幅・再起動後に照合。AI許可や完了は継承しない。')


def effort():
    run('justice_scope.py','122',require=['H1 ','H2 ','H3 ','H4 ','tool UI effort','review scope 122'])
    observe(1,'合成課題で調査・準備・レビュー・差し戻し・交代時再調査の理由を記録。本人訂正、他人・他課題の訂正拒否と競合、見積版の維持を照合。')
    observe(2,'重なった人45分・AI50分・待ち45分の経過70分、2人分の工数55分を確認。0分と未記録を区別。')
    observe(3,'PC・狭幅で案件・期間・種別を確認。バグ3件で調査中央値20分、母数2、未記録1。差し戻し・再発・誤合格各1件と比較制限を表示。')
    observe(4,'改善案と余力の用途を再起動後に照合。個人ランキングなし。管理外の集計403、別プロジェクトの課題404。')


def drill():
    run('justice_scope.py','123',require=['S1 ','S2 ','S3 ','S4 ','tool UI drill','review scope 123'])
    observe(1,'公開2件と下書き1件で検知から影響確認、暫定復旧、原因調査、修正、独立検証、模擬リリース、利用者確認まで8工程を実行。')
    observe(2,'引き継ぎ不足を明示し、担当役・判断者・待ち時間・引継ぎ・証拠を古い順に照合。PC・狭幅で中断と再開を実行。')
    observe(3,'不合格は修正へ戻り、承認保留後に模擬承認、再発時に安定版へ切り戻し。利用者確認前の復旧を拒否。')
    observe(4,'実課題・通知・本番用審査件数に変化なし。演習用データを個別に破棄し、再起動を挟んだ再開・終了後も改善案と記録を保持。')


if __name__ == '__main__':
    number = int(sys.argv[1])
    {105:documents,106:documents,107:documents,108:timelines,117:projects,118:research,120:delegation,123:drill,122:effort,121:procedures,119:inspections}[number]()
    print('PASS review scope',number)
