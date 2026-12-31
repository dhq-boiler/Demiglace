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


def assignments():
    run('justice_scope.py','125',require=['assignment PMO','assignment isolated','assignment reassignment',
        'assignment restart','review scope 125'])
    observe(1,'合成の機能要求を担当表からdevへ引き継ぎ、履歴と版2を確認。直接指定でも同じ取得経路。権限を持たないPMOの実行を拒否。')
    observe(2,'同時取得2件で着手1件、版3。別AIと二重回答を拒否。本人の初動分析と報告を保存して対応中を維持。')
    observe(3,'別案件への報告404、改版409、依存待ちと再起動後の保留、緊急停止で旧キー401。再開後に再実行なし。')
    observe(4,'権限追加・公開を行わず合成データで確認。危険な自由文での転送は保留。初動案は模擬応答のみで自動完了なし。')


def charter_guard():
    run('justice_scope.py','5',require=['charter blocks directives','G02 three-branch','governance state','review scope 5'])
    run('issue_agents_test.py','--charter','--scope',require=['charter screen','charter permissions','charter rules'])
    run('justice_scope.py','125',require=['assignment PMO','assignment isolated','assignment restart'])
    observe(1,'RESTとMCPで憲法の版・閾値・制度・必須試験のみを照合。原則と理由は人の現行版と履歴に保存。再起動後の権限を確認。')
    observe(2,'不可視文字、日英の命令上書きと秘密送信は422、引用を含む2欄は警告。未確認・制度差替え・別案件・再使用は409。権限なし403。')
    observe(3,'禁止例の引用は再確認後に保存。三権の承認迂回と偽の指示による担当変更・転送を遮断。PCと狭幅を確認。未知の言い換えの検知は保証外。')


def runtime():
    run('runtime_test.py',require=['R1 ','R2 ','R3 '])
    observe(1,'隔離環境のWebでASP.NET Coreと.NET 11の起動、UID 1654、証明書付き通信、認証、課題の参照・更新と旧ワーカーの継続を確認。')
    observe(2,'旧版→新版→旧版→新版を実行。旧版で新版の更新を読み、再適用後に課題の第2版と内容を確認。ワーカーとDBのIDは不変。')


def translations():
    run('justice_scope.py','130',require=['T1 ','T2 ','T3 ','tool UI translation','review scope 130'])
    observe(1,'合成課題から確認した本文1項目のみを翻訳専用キーで取得。低推論設定の模擬回答、原文と参考訳の併記、PCと360pxの言語切替と再確認を検査。')
    observe(2,'権限外と未確認、二重提出、取消後、改版後、権限失効後の操作を拒否。失敗・再起動後も原文を維持。実送信・精度測定なし。')


def passages():
    run('justice_scope.py','103',require=['G3 duplicate','D7 ','D6 ','review scope 103'])
    run('issue_agents_test.py','--charter','--scope',require=['charter screen','charter rules'])
    run('git_documents_test.py',require=['G3 ','G5 '])
    observe(1,'合成憲法で見出し10個と段落10個。3文書の閲覧と同一見出し2個・同一段落2個の別URLを検査し、2番目へ移動。')
    observe(2,'承認更新後も発議6の旧版の指定見出しを表示、現行版に復帰。Gitの別章の段落へ直接移動し、PCと360pxで照合。')


def tab_projects():
    run('ux_test.py','--workspace','--scope',require=[
        'G1 separate projects in two tabs, expiration, explicit route, logout and reload',
        'G3 expired selection belongs to the original user only',
        'session reload, logout, key rotation','review scope 84'])
    observe(1,'Chromeの同じプロファイルで2案件を別タブに開き、同じ一覧URLへの移動と再読み込み後も各タブのパスとタイトルがそれぞれの案件と一致。')
    observe(2,'両タブで個別にセッションを失効させ、同じ利用者で再ログイン後に元のパスへ復帰。別案件への直接URLでは指定先のタイトルに切り替わった。')
    observe(3,'片方でログアウトするとタブの選択記録が消え、他方は再読み込み後も選択を保持。失効後の別利用者は自分の案件だけを表示し、選択の保存先も本人に切替。認証キー交換後はセッションが消えログイン画面を表示。')


def version():
    run('ux_test.py','--workspace','--scope',require=['G1 separate','G2 deployed','workspace 320','workspace 1440','review scope 84'])
    observe(1,'配布済みWebのアセンブリ版とAPIを通じた表示を比較。サイドバーにメジャー・マイナー・ビルドの3桁、ログアウト後は空。')
    observe(2,'320〜1440pxで開閉、文字の収まりと動き低減を確認。2タブ別案件、期限切れ再認証、直接リンクと再読込を検査。')


def participation():
    run('justice_scope.py','126',require=['J1 ','J2 ','J3 ','J4 ','J5 ','access UI apply 1360 ','access UI apply 360 ','review scope 126'])
    observe(1,'未認証は401。本人がコード、役割、目的で申請し状態照会・取下げ。申請中の課題取得・別人の操作を拒否し、参加前にメンバー権限なし。')
    observe(2,'現職POのみ承認・差し戻し・却下。本人の自己申請・許可外の役割、機密区分、監査兼任、期限超過、別人や他案件の指定を拒否。')
    observe(3,'重複申請を拒否し、同時承認は一つだけ成立。本人の確認後に期限付き閲覧を付与。PO交代、失効、取消、受付停止、再申請、再起動を確認。')
    observe(4,'公開を使わず合成案件の1360pxと360pxで申請から権限取消。申請履歴、監査人の記録に承認者・理由・日時・失効を確認。')


def publication():
    run('justice_scope.py','127',require=['P127A ','P127B ','P127C ','P127D ','P127E ',
        'access UI publish 1360 ','access UI publish 360 ','review scope 127'])
    observe(1,'初期非公開。POが選んだ合成課題の版・件名または状態と概要を固定し、プレビューと匿名ページを照合。編集後の古い確認を拒否し、内部更新と新規投稿を反映せず。')
    observe(2,'公開HTMLは見出し、概要、選択項目と作成時刻等に限定。内部の件名・本文・ID・非公開件数を含めず、直接API、検索、履歴、メンバー等は未認証拒否。no-storeとHTMLエスケープを確認。')
    observe(3,'匿名ページに操作や実行スクリプトはなく、閲覧と参加の違いを表示。POST・PUT・DELETEは405。PO画面で公開状況と更新を確認し、停止後は404。')
    observe(4,'別案件、同版の重複更新、旧URLを拒否し、期限切れ・PO交代・停止後と再起動を確認。公開・更新・停止を監査し、1360pxと360pxの合成画面を照合。本番公開なし。')


def handoff():
    run('justice_scope.py',str(number),require=['H1 explicit','H2 one issue','H3 changed state','H4 assignment workflow',
        'H5 desktop','H6 PMO','H7 saved policy','H8 single-purpose','review scope '+str(number)])
    if number==134:
        observe(1,'憲章に設定した種別・状態・現在担当だけを制限。登録済みAIの担当指定と自動着手を区別し、PMOの許可経路と保留、権限不足と他案件の拒否を検査。')
        observe(2,'合成の新規課題で変更先0件、1件、複数件。未割り当てと手動のAI選択を保持し、種別変更で候補外なら保存を止め、種別復帰で再選択可能。')
        observe(3,'閲覧と図の移動で版・担当と権限を変更せず、構成改版、権限失効、別課題・別案件、旧版で拒否し、再起動後も保存済みの担当を維持。')
        observe(4,'Chrome 1360pxと360px、キーボード、動き低減、編集と取消、保存、閲覧専用、承認・状態改版を検査。')
        observe(5,'担当AIから人へREST、同じ責任者の別AIへMCPで担当のみ変更し履歴を照合。再送、停止、候補外、権限混在、完了操作の追加を拒否。')
    else:
        observe(1,'合成の4状態で現在地、保存済みの担当AI、人への変更候補、対応中での逆方向、差し戻しと再開の戻り先、理由必須を照合。')
        observe(2,'未割り当て、手動選択中と確定済みの担当、指名承認者、AIの担当指定のみと担当表による自動着手を区別。図を操作しても課題は第1版のまま。')
        observe(3,'閲覧者の変更、指名承認段階での引継設定、担当AIの自己完了と他案件操作を拒否。未設定種別は従来どおり。状態改版直後に保留し、再確認で復帰。')
        observe(4,'1360pxと360pxで図の矢印、引継先と差し戻し条件の一覧、はみ出し、EnterとSpace、閲覧者の移動、動き低減を確認。')


def reload_focus():
    run('ux_test.py','--focus','--scope',require=['focus 1360 ','focus 360 ','review scope 136'])
    observe(1,'合成プロジェクトの課題一覧・詳細・憲章でブラウザー再読み込みを実行。reload種別と同一パスへの復元を確認し、自動で見出しに枠が付かない。')
    observe(2,'Chrome 1360pxと動き低減の360pxで、直リンクの見出しフォーカス、再読み込み後のTab、検索欄、Enterでの画面遷移、ログイン失敗時の枠を確認。')


def web_receipt(commit, version, links):
    receipts=json.loads(read_fixed('web-137-138-receipts.json',
                                    '3ba48f5c52a67d15a5a43c11325768c7b504869ff3ea729f1ecb631474afdabd'))
    rec=receipts[str(number)]
    assert rec['commit'].startswith(commit) and rec['image']=='demiglace-web:main-'+commit and rec['version']==version
    assert rec['upload']==rec['running'] and re.fullmatch('PASS 320 app files [a-f0-9]{64}',rec['running'])
    assert rec['regression']['passed']==176 and rec['assets']==f'PASS 33 assets and {links} deep links through production TLS'
    assert all(re.fullmatch('[a-f0-9]{64}',v) for v in (rec['regression']['sha256'],rec['legacy']['sha256'],rec['smoke'],rec['activation']))
    return rec


def pull_requests():
    rec=web_receipt('fb543d8','1.0.4',13)
    assert rec['legacy']['passed']==20 and 'no repository or connector' in rec['original']
    run('pr_git_test.py','-v')
    run('pr_contract_test.py','-v')
    run('pr_test.py','--scope','--ui',require=['G1 default independent','G2/G3 line anchors','G4 github origin only',
                                              'G4 gitlab origin only','G5 Chrome desktop/mobile'])
    run('github_test.py','--scope',require=['GitHub import, permissions','review scope 88'])
    observe(1,'新規の既定は独立型。独立型と連携型の原本を画面で区別し、重複作成と他案件の参照を拒否。既存GitHubの取込・権限・課題関連・再起動も模擬試験で確認。')
    observe(2,'複数課題との往復、一覧と詳細、コミット・差分、行コメントの返信・解決を検査。改版で旧版の位置と差分を保持し、新版は再確認を要求。')
    observe(3,'合成Gitで権限不足・自己承認、未解決や承認・検証不足、競合、統合直前の先端変更を拒否。確認して統合後も課題は未完了。')
    observe(4,'模擬GitHub PRとGitLab MRの双方でホストの改版、承認失効、通信断後の再照合と二重送信防止を確認。実ホスト・実リポジトリへの送信なし。')
    observe(5,'Chrome 1440/375px、キーボード、動き低減を検査。固定記録でmain fb543d8の回帰176件、Web 1.0.4の配布前後320ファイル一致・直リンク13件、連携未設定を照合。')


def issue_transitions():
    rec=web_receipt('b5458bd','1.0.5',15)
    assert rec['transition'].startswith('PASS #137 review restored once, no extra rows, ') and rec['transition'].endswith('対応中 → レビュー待ち')
    assert rec['restored']=='PASS #138 restored historical review from 1.0.4, preserved identity, time and event count'
    assert rec['upgrade'].startswith('PASS R2 previous 1.0.4') and rec['legacy']['passed']==6
    run('issue_flow_test.py','--scope','--timeline',require=['#138 G1/G3 review transition','#138 G1/G2/G3 review after progress'])
    run('issue_flow_test.py','--scope',require=['flow gates','flow history','review scope 76'])
    observe(1,'新規履歴の更新後も「状態を変更」「確認依頼」「対応中 → レビュー待ち」が各1回。固定記録で1.0.4の履歴と既存の第9版も件数を増やさず状態変更を1回表示。')
    observe(2,'通常・独自遷移と差し戻しの操作、理由、変更者、時刻を検査。状態名の再変更と再起動後も当時の履歴が一致。独自の指名承認者と順序を照合。')
    observe(3,'進捗更新と同一状態の調査、古い課題版・遷移図の拒否で遷移増加なし。古い順、Chrome 1360/375pxを確認。固定記録でmain b5458bdの回帰176件・Web 1.0.5の配布前後320ファイル一致を照合。')


def release():
    rec=json.loads(read_fixed('web-7616ae0-receipt.json','1ac9b2d1e3dae9dd253dcf6a57b139e90cedbf227f892f2e28f2ae749e7204e7'))
    upload,after,checks=rec['upload'],rec['after'],rec['reconcile']
    assert rec['commit'].startswith('7616ae0') and rec['passed']==147 and rec['rollback']!=rec['config']
    assert all(re.fullmatch('[a-f0-9]{64}',rec[k]) for k in ['rollback','config','regression'])
    assert upload[-1]==after[0] and upload[-1].startswith('PASS 296 app files ') and 'retained compose.before' in after[-1]
    assert upload[0].endswith('main-7616ae0') and 'main-7616ae0' in after[2] and '9 layers' in upload[2]
    observe(1,'固定した反映記録のハッシュ一致。7616ae0の回帰147件、配布物の9層、全296ファイルの転送時と切替後の照合、旧構成と復旧用控えを確認。')
    assert 'PASS Worker and SilverHamu unchanged' in after
    assert 'certificate 400, without key 401' in checks[0] and 'both project fingerprints' in checks[6]
    observe(2,'反映記録でWebのみ切替え、DBとワーカーに変更なし。証明書なし400、鍵なし401。2案件の課題・文書・権限・設定の切替前後の一致を確認。')
    assert rec['accepted']==11 and rec['verifiedChecks']==44 and '15 assets and 5 deep links' in checks[7]
    assert 'count=133' in checks[1] and 'count=3' in checks[3] and all('no dispatch' in checks[i] for i in (2,5))
    observe(3,'認証後2案件の133件と3件、既存の審査11件44項目、15資産・直接リンク5件、新機能の参照と自動着手なしの記録を確認。現在の本番へは接続しない。')


def review_catalog():
    run('review_catalog_test.py', '--scope', require=['G1 existing', 'G2 system', 'G3 invalid',
                                                     'G4 existing', 'G5 live'])
    observe(1, '旧80件の順序、項目名、判定範囲の固定ハッシュと司法AIの項目IDを照合。合成Webで既存の検査と過去の回答を再確認。')
    observe(2, 'システム管理と案件の管理権限の片方だけでは更新を拒否。別案件では同じ番号でも固有のチェックリストを保持。')
    observe(3, '壊れたJSON、未知フィールド、重複、古い版、対応表ハッシュが違う取得・登録を拒否。未登録課題はPMOへ依頼されない。')
    observe(4, '既存項目の書き換えや削除を拒否。切り戻し後も依頼時点の審査項目と証拠を保持し、再起動後の版と過去の回答を照合。')
    observe(5, '合成環境でWebのコンテナIDと起動時刻を維持して項目を追加。PMO依頼、欠落回答の拒否、全項目の合成合格による完了を確認。')


def review_handoff():
    run('review_handoff_test.py', '--scope', '--ui',
        require=['G1 default off', 'G2 acquire', 'G3 duplicate', 'held enrollment explicitly started only once',
                 'G4 only valid registered work starts', 'G5 1360 review roles', 'G5 360 review roles'])
    observe(1, '憲章で初期無効、経路のない種別と旧課題の担当を維持。有効化後は既存課題を明示移管し、審査の自動開始を別に制御。')
    observe(2, 'レビューでPMOへ移管し、一覧と詳細では実装者を保持。依頼、差し戻し、再依頼の各版の担当履歴、完了から再開した時の担当復帰を確認。')
    observe(3, 'PMOの過去の実装履歴と同じ責任者の自己完了、権限失効、他案件の取得を拒否。同時移管は1件のみ成立し、回答の再送を拒否。')
    observe(4, '未登録・改版では依頼なし。自動開始の停止中は明示依頼で1回だけ起動。合成判定で証拠欠落なら保留し、全項目合格と証拠が揃う場合のみ完了。')
    rec = json.loads(read_fixed('web-142-receipt.json',
                                'd22ec630e4fdaa18743bd946c3a113aba0b3ec6c87e0c6f7cf697053ac50dac2'))
    assert rec['commit'].startswith('cfe7989') and rec['version'] == '1.0.8'
    assert rec['appFiles'] == 335 and rec['upload'] == rec['running'] and re.fullmatch('[a-f0-9]{64}', rec['upload'])
    assert rec['regression']['passed'] == 176 and re.fullmatch('[a-f0-9]{64}', rec['regression']['log'])
    rows = rec['accepted']
    assert [(r['issue'], r['reviewed'], r['total']) for r in rows] == [(139, 9, 4), (140, 8, 4), (141, 10, 5)]
    assert all(r['completed'] == r['reviewed'] + 1 and r['attempts'] == 1 and r['passed'] == r['total'] and
               re.fullmatch('[a-f0-9]{64}', r['evidence']) for r in rows)
    assert len({r['evidence'] for r in rows}) == len(rows)
    observe(5, 'Chromeで日本語・明色1360pxと英語・暗色360px、キーボードと動き低減を検査。固定記録で回帰176項目、本番1.0.8の335ファイル一致、#139〜141各1回で計13項目合格・完了を照合。')


def public_release():
    data=json.loads(read_fixed('web-139-141-receipts.json',
                               '54ac2b41ab62e8bf5b84e8040be35a849aa71a6d3663c83dcd1fbe4e3c33fdd6'))[str(number)]
    def digest(name):
        return hashlib.sha256(Path(name).read_bytes()).hexdigest()
    if number==139:
        assert data['commit'].startswith('e899d58') and len(data['notices'])==10
        assert all(digest(name)==value for name,value in data['notices'].items())
        license_text=Path('LICENSE').read_text(encoding='utf8')
        assert 'MIT License' in license_text and 'Permission is hereby granted' in license_text
        observe(1,'初回公開版と同じMIT LICENSE、SilverHamu・フォント等を含む10件の権利表示のハッシュ一致。')
        assert (data['commits'],data['objects'],data['paths'])==(106,2107,670)
        assert data['forbiddenPaths']==data['detectedPatterns']==0
        observe(2,'公開版106コミット・2107オブジェクトの監査記録で秘密鍵・既知トークンの検出0、初版670ファイルと禁止パス0を照合。未知形式は対象外。')
        assert data['public'] and data['branch']=='main' and data['license']=='MIT'
        assert data['verifiedHead'].startswith('b3125f9')
        observe(3,'GitHub匿名APIでPublic・既定main・MIT、ローカルmainとorigin/mainとGitHub先頭b3125f9一致を公開後に確認した記録を照合。')
    elif number==140:
        assert (data['repository'],data['branch'],data['revision'],data['mode'])==('dhq-boiler/demiglace','main',2,'independent')
        assert data['enabled'] and data['readOnly'] and data['authenticatedPolling']=='idle' and data['checked']
        observe(1,'登録先とmain・独立型第2版を照合。既存の接続キーとクライアント証明書を使う常駐処理の認証後の待機記録を確認。')
        assert data['files']['pr_git.py']==digest('ops/pr_git.py')
        run('pr_git_test.py','LocalGitTest.test_observe_reports_feature_changes_since_merge_base')
        assert data['syntheticJapaneseDiff'] and len(data['rejected'])==11
        assert {'project=other','work.action=merge','work.action=publish'}<=set(data['rejected'])
        observe(2,'稼働版と同一のGit差分処理を合成bareで再試験。読み取り専用処理の日本語差分と他案件・統合・投稿など11拒否の記録を照合。')
        assert data['outsideCheckout'] and data['restartGuide'] and all(re.fullmatch('[a-f0-9]{64}',data['files'][key]) for key in ('worker.ps1','read_diff.py','README.txt'))
        observe(3,'接続処理と再開手順の固定ハッシュ、リポジトリ外の配置記録を確認。実際のPRは0件のため合成差分で検証。外部投稿なし。')
    else:
        run('dogfooding_test.py','--scope',require=['opt-in, all pages','filter, literal issue data'])
        assert data['publicRows']==142
        observe(1,'合成2案件のうち指定43件のみ表示。非公開項目・他案件を含まず書込4種類拒否、状態更新と障害復帰。実URLの匿名取得記録も確認。')
        assert data['readme']==digest('README.md')
        text=Path('README.md').read_text(encoding='utf8')
        assert '](https://demiglace.dhq-boiler.dev/public/dogfooding)' in text and 'read-only' in text
        assert len(re.findall('^#+ ',text,re.M))==41
        observe(2,'GitHub mainと一致した英語版READMEのハッシュ、全41見出し、閲覧専用URLを照合。')
        assert re.fullmatch('[a-f0-9]{64}',data['uiTest'])
        observe(3,'Chromeで日英切替、明暗の保存、キーボード、未保存入力の取消、ログイン後の一覧、原文保持を再試験。')
        assert data['commit'].startswith('b3125f9') and data['version']=='1.0.7'
        assert data['passed']==176 and re.fullmatch('[a-f0-9]{64}',data['regression'])
        assert data['upload']==data['running'] and re.fullmatch('PASS 335 app files [a-f0-9]{64}',data['upload'])
        observe(4,'PCと360px、動き低減を再検査。回帰176項目、GitHub main b3125f9と本番Web 1.0.7の335ファイル配布前後一致の記録を照合。')


def public_acceptance():
    from public_acceptance_test import verify
    verify(number)


def translation_acceptance():
    from translation_acceptance_test import verify
    verify(number)


def public_cards():
    from public_acceptance_test import posting, workspace
    run('guest_cards_test.py', require=['G1 public roles', 'G2 preserve the approved', 'G2 PO-only',
        'G4 public names', 'G5 192 MiB'] +
        [f'G3 list, filters, board, keyboard, PO preview and no unintended publication {screen}'
         for screen in ('1360 ja', '360 en')])
    workspace()
    posting()
    run('public_translation_workspace_test.py', require=['G1 visible project', 'G2 consent',
        'G3 withdrawal', 'G4 approved copy', 'G5 read ja 1360', 'G5 read en 360'])
    observe(1, '同じ合成案件のメンバー5件と公開4件で状態別件数を照合。一覧・カンバンの切替、カードの列と構成、検索と6つの絞り込み欄、解除を実画面で確認。')
    observe(2, '番号検索、状態・種別・優先度・色付きタグ・担当を照合。非公開1件を件数から除外し、内部件名・タグ・ログイン名で検索しても0件。内部タグの選択肢なし。')
    observe(3, '未割当、AI担当・実装者名、人間の担当者・責任者・実装責任者の既定匿名化を確認。POのプレビューと承認後の別名、撤回、内部ID不掲載、権限外・不正名・旧版の拒否を確認。')
    observe(4, 'パスキー起票・確認・BANと内部操作の遮断、案件分離、課題と履歴への直リンク、承認済み訳文と原文の切替、再取得と公開停止時の消去を合成環境で確認。')
    observe(5, '日本語・明色1360pxと英語・暗色360pxで一覧とカンバン、キーボード、動き低減、横幅を確認。公開設定・権限の回帰と192MiB環境で3.3MB超のプレビュー・公開・再読込が合格。')


def document_outline():
    from public_acceptance_test import public_docs
    public_docs(extra=[
        f'G1/G2/G5 outline structure, duplicate target, scrolling, last, first, keyboard and width {view} {lang}'
        for view in ('member', 'guest') for lang in ('ja', 'en')
    ] + [f'{check} {lang}' for lang in ('ja', 'en') for check in (
        'G3 visible outline target after Mermaid', 'G4 outline removed after public withdrawal and content switch')])
    run('git_documents_test.py', require=[f'G{i} ' for i in range(1, 6)])
    run('issue_agents_test.py', '--charter', '--scope', require=['charter screen', 'charter permissions', 'charter rules'])
    observe(1, '合成した憲章の見出し10件と目次が一致。メンバーと公開で飛び級・同名・長い見出しを含む43件を照合。コード内の見出しは除外し、見出し0件では目次なし。')
    observe(2, '同名の2番目を選び見出しのフォーカスと現在地を照合。本文をスクロールすると目次の位置は固定され、該当行が目次内に表示。末尾を選択後、先頭に戻り現在地も復帰。')
    observe(3, 'Git章切替で旧章の項目が消え、新章の見出しを表示。版・章付き段落リンクで本文に移動し目次は1つ。Mermaid描画後も日英で移動先の見出しが画面内かつ固定要素の下に表示。')
    observe(4, '履歴タブで目次を非表示。公開文書の切替、英訳1件→原文43件→英訳1件の往復を照合。公開停止の404応答で本文と目次が消え、Private化後も公開版の復活なし。')
    observe(5, '日本語・明色1360pxと英語・暗色320pxで右配置と上部開閉、Enter・Space・Escape、動き低減と横幅を確認。759/760/761pxの境界、公開権限・承認・撤回・再起動の回帰も合格。')


def decision_records():
    run('decision_records_test.py', '--ui', require=[
        'G1 question, options', 'G1 T3 selected answer', 'G1 title bounds', 'G2 write and read',
        'G3 idempotent retries', 'G4 project isolation', 'decision records and their confirmation history',
        *['G5 timeline, ADR, search, deep link, keyboard, correction dialog '+s for s in ('ja 1360 light', 'en 360 dark')]])
    observe(1, '合成対話の選択箇所だけをPowerShell経由で登録し、質問・選択肢・回答原文・要約・出典を個別に照合。出典の欠落を拒否。表題0、1、159、160、161文字も検査。')
    observe(2, '外部記録は本人未確認。読み書きの権限を分け、他人の確認を拒否し、判断者本人のブラウザーセッションで確認。記録者と判断者を別項目で照合。')
    observe(3, '同じ依頼の再送で増えず、重複・旧版・競合する訂正を拒否。訂正後の旧決定と確認記録を照合し、再起動後も保持。')
    observe(4, '課題、文書版、コミット、試験への参照を照合。別案件の参照や秘密を拒否し、通常コメントと公開履歴に決定の内容が含まれないことを確認。')
    observe(5, 'Chromeで課題タイムラインとADR一覧、検索、直リンク、訂正ダイアログを日本語明色1360pxと英語暗色360pxで操作。キーボード操作、履歴保存と公開分離の回帰も確認。')


def session_restore():
    run('ux_test.py', '--session', '--scope', require=[
        prefix+str(width) for width in (1360, 360) for prefix in (
            'G1 dashboard and sidebar stay in the same document; history, deep links and reload ',
            'G2 no sign-in screen or account data during script, session and catalog delays ',
            'G3 signed out, malformed storage, expired session, sign-in and logout ',
            'G4 separate tab, blocked storage, network failure and partial 503 retry with the original session and route ',
            'G5 language, theme, keyboard, fit and motion preference ',
            'recovery after missing router script; explicit sign-out during recovery revokes the session ')])
    run('ux_test.py', '--workspace', '--scope', require=[
        'G1 separate projects in two tabs', 'G3 expired selection', 'session reload, logout, key rotation', 'review scope 84'])
    observe(1, 'メニュー・課題・文書の遷移、履歴移動、直リンクと再読込をChromeで検査。目的の画面に到達し、サインイン済みの移動中にログイン画面の表示なし。')
    observe(2, 'スクリプト、認証、一覧取得の応答を個別に遅延。待機中はログインフォームと未確認の案件情報を表示せず、復元後に対象画面を表示。')
    observe(3, '保存情報なし・破損・期限切れ時のログイン、ログアウトと認証キー交換を検査。復旧画面からログアウト後、元のセッションによる取得は401。')
    observe(4, '通信断、503、ルーター欠落から再試行し元の経路に復帰。別タブ・保存拒否・2案件の再読込を照合し、期限切れ後に別人に選択が引き継がれないことを確認。')
    observe(5, '1360px日本語明色と360px英語暗色でキーボード、横幅、通常と動き低減の表示を照合。同一ブラウザーの案件選択・認証・ログアウトの回帰が合格。')


def initial_tags():
    run('initial_tags_test.py', '--ui', require=[
        'G1 unconfigured project', 'G2-G3 multiple tags', 'G2 named AI', 'G4 reassignment', 'G4 queued work',
        'G5 restart', 'G5 guest consent', 'G5 ja light 1360 keyboard', 'G5 en dark 360 keyboard'])
    observe(1, '制限時は起票時のタグ指定を403で拒否し、空で作成した課題は初回分類待ち。設定なしの別案件ではタグ付き起票に成功。')
    observe(2, '指定した人による2件の一括付与と指定AIのREST・MCP経由の操作を照合。未指定の管理者・読者を拒否。課題限定キーの再利用と他案件タグも拒否。')
    observe(3, '分類前は指定状態への遷移を名称変更後も422で拒否。初回後の全解除・再付与・通常編集と遷移に成功。既存課題の付与済み・全解除済み・未分類を区別。')
    observe(4, '通常編集での初回付与の迂回を拒否。担当交代・権限失効・アカウント停止・AI削除・緊急停止と同時更新を照合。未分類が他の実行可能な作業を妨げないことを確認。')
    observe(5, '日本語明色1360px・英語暗色360pxで設定・起票・初回付与・状態をキーボード操作。案件分離、再起動、公開情報からの内部項目除外、権限復帰をAPIと画面で検査。')


def document_notifications():
    run('document_notifications_test.py', '--ui', require=[
        'G1 author, PM, PO', 'G2 analysis, clarification', 'G3 receipt persists', 'G3 latest 20',
        'G4 lost role', 'G4/G5 network recovery', 'G5 dual-role dashboard', 'G5 PM-only documents',
        'G5 outcomes in order'])
    run('git_documents_test.py', require=['G2 #180 Git integration', 'G3 re-review', 'G4 stale'])
    observe(1, '発議者・PM・PO・兼任・閲覧者・監査の6条件を照合。3文書の発議はPM兼POの意思決定で1件。通知の概要に本文や分析の原文なし。')
    observe(2, '分析待ち、要確認、PM・PO両方の判断待ちからPOだけの待ち、承認・差し替え・取り下げ・却下を照合。合成Gitで統合待ち、参照の移動、再照合と承認の通知を確認。')
    observe(3, '審議中の第3号の既読操作後も判断待ちは1件で文書不変。再起動後も既読を維持し他人の未読に影響なし。直近20件と全履歴、通常通知を含む一括既読を検査。')
    observe(4, '役割失効と再任で承認待ちを再計算。旧通知からの既読409、別案件404、権限外の操作拒否、通信復旧と案件切替後の遅延応答の破棄を確認。')
    observe(5, '通知・意思決定から番号指定で該当発議へ移動し、差し替え済みの旧発議にも到達。日本語・英語、明暗、360px、キーボードと動き低減、Git文書の回帰を確認。')


def automatic_translation():
    run('automatic_translation_worker_test.py', require=[
        'G1 299.999999', 'G2 exact originals', 'G2 G4 unexpected source', 'G4 outage', 'G4 queued work'])
    run('automatic_translation_test.py', '--ui', require=[
        'G1 G2 default off', 'G1 G3 later listing', 'G1 G5 automatic English', 'G2 source warnings',
        'G3 no stale publication', 'G4 restart', 'G2 G4 revoked agent', 'G1 G2 external posting',
        'G1 G3 concurrent triage', 'G5 ja status', 'G5 en status', 'G5 durable AI attribution', 'G3 project made Private'])
    run('public_translation_batch_test.py', require=[
        '#166 G1 141 drafts', '#166 G1 G4 G5 ja 1360', '#166 G1 G4 G5 en 320', '#166 G2 G3 exact public texts'])
    run('automatic_translation_test.py', '--expiry', require=['G1 G4 real five-minute boundary'])
    observe(1, '登録前の公開分とプレビューは対象外。内部から初公開、メンバー・外部起票を確認。模擬応答で公開から300秒未満に英訳を反映。299.999999秒で有効、300秒・直後は失効。')
    observe(2, '模擬モデルへの入力は検査済みの公開件名と掲載本文だけ。件名のみの場合は本文なし。コメント除外、危険な原文の遮断、訳の数字変更・リンク追加・判定不明の拒否と正常訳の自動公開を確認。')
    observe(3, '同時取得は1件だけ成功。応答喪失時は同じ結果だけ再送しモデル呼出し1回。改版と復元、掲載撤回と再掲載、手動切替、停止、権限失効、Private化後の旧結果を拒否。')
    observe(4, '2枠で3件を各1回処理し、通信断・中断時に再推論なし。実時間5分経過で待機中と取得済みの両方が失効し英訳なし。保留理由、原文の維持、手動依頼への切替を確認。')
    observe(5, '他案件での専用キー使用は401。既存の訳・手動依頼を保全し、141件の一括承認と重複拒否を検査。日英・1360/360px、公開・メンバー両画面のAI表示と原文切替を確認。')


def proposal_diff():
    run('justice_scope.py', '103', require=[
        'G1 two edits among 100 lines', 'G2 distinct edits within a line', 'G3 minimal insertions',
        '#182 G1-G5 separate changes, line numbers, text-only content, full context, keyboard and layout ja 1360 light',
        '#182 G1-G5 separate changes, line numbers, text-only content, full context, keyboard and layout en 360 dark',
        'D4 two explicit roles', 'D5 concurrency', 'D6 documents', 'review scope 103'])
    run('git_documents_test.py', require=[
        'G1 local and remote', 'G2 manager-only', 'G5 initial settings', 'G3 re-review', 'G4 stale'])
    observe(1, '100行の2行目と99行目の修正を分離し、間の96行に変更の強調なし。旧・新行番号、追加・削除行と変更語句を照合。')
    observe(2, '重複行、空行、空白、改行、絵文字、長い日本語を含む48,000文字で原文を復元。16,929例の編集数を独立計算と照合。')
    observe(3, '通常発議の前後移動・全文切替、Git文書の章別差分・現在位置を照合。新規、全削除、同一内容、Git取得の47,999・48,000・48,001文字を検査。')
    observe(4, '記法を文字として表示し要素を生成しない。表示操作で更新せず、両承認・失効、旧版拒否と再起動後の現行版・履歴を確認。')
    observe(5, '日本語明色1360px、英語暗色360pxで折返し、キーボード移動と動き低減を確認。通常発議、Gitの再照合と統合の回帰を実施。')


def pending_decisions():
    run('document_notifications_test.py', '--ui', require=[
        'G1 author, PM, PO', 'G3 receipt persists', 'G5 single proposal shortcut',
        'G5 dual-role dashboard', 'G5 PM-only documents', 'G4/G5 network recovery',
        'G4 lost role', 'G5 outcomes in order', 'G2 analysis, clarification'])
    run('wordmark_test.py', '--choices', '--scope', require=[
        'project paths, issue number', 'choice privacy:', 'choice screen:', 'choice history:', 'review scope 79'])
    observe(1, '判断待ち0件はリンクなし、1件は発議・審議・選択の対象へ直接、2件は一覧にフォーカス。担当絞り込み後の件数も照合。')
    observe(2, '現在の判断待ちを選定済み履歴より上に表示。過去の選択の詳細、差し替え済み発議の元の番号、古い依頼の失効を照合。')
    observe(3, '3文書の発議を兼任者でも1件と数え、既読後も判断とリンクは保持。通常審議・選択依頼のリンク、明示選択と二重回答の拒否を確認。')
    observe(4, 'PM単独・兼任・閲覧者の対象を分離。権限失効、通信断と復旧、別案件へ切替後の遅延応答で古い導線が残らないことを検査。')
    observe(5, '日英・明暗・1340/360pxで操作と表示幅を確認。キーボード、動き低減、戻る・再読込、選定履歴と課題の回帰を確認。')


def decision_followup():
    run('decision_followup_test.py', '--ui', require=[
        'worker single subscription call', 'G4 expired grant', 'G1 opted-in choice', 'G2 superseded', 'G3 private fields',
        'G4 stop, resume', 'G5 consent, option changes', 'removal of dedicated builder'])
    observe(1, '許可した選択結果から合成の作業1件を起票。初回タグ後に指定担当へ渡し着手計画を内部登録。決定と課題を双方向に追跡。曖昧な回答は保留。')
    observe(2, '選択の確定と文書の両承認で起動し、片方の承認だけでは起動なし。差し替え・却下・撤回を除外し、文書本文と分析原文の送信なし。')
    observe(3, '模擬モデルに渡る項目を照合。内部情報、危険な入出力、指定外担当、古い許可や他案件を拒否。担当の登録解除で未消化の許可も失効。')
    observe(4, '同時取得は1件だけ。応答喪失後の同一結果の再送、期限切れ、停止・再開、再起動、中断、人の編集を検査し、二重起票・二重着手なし。')
    observe(5, '意思決定・発議の許可と取消、課題へのリンクと履歴を照合。日本語明色、英語暗色360px、キーボードと動き低減で確認。')


def translation_review():
    run('public_translation_review_test.py', '--ui', require=[
        'G1 off by default', 'G2 neutral statements', 'G2 rewritten fenced code', 'G4 immediate checks', 'G3 stale source',
        'G5 activate ja 1360', 'G5 activate en 360', 'G5 manual ja 1360', 'G5 manual en 360'])
    run('public_translation_review_test.py', '--capacity', require=['G4 overflow keeps every full draft'])
    run('automatic_translation_worker_test.py', require=['G1 299.999999', 'G2 G4 unexpected source'])
    run('automatic_translation_test.py', '--ui', require=[
        'G1 G5 automatic English', 'G2 source warnings', 'G3 no stale publication',
        'G4 restart', 'G5 durable AI attribution', 'G3 project made Private'])
    run('public_translation_batch_test.py', require=[
        '#166 G1 141 drafts', '#166 G1 G4 G5 ja 1360', '#166 G1 G4 G5 en 320', '#166 G2 G3 exact public texts'])
    observe(1, '初期無効。既存の翻訳担当と手入力の合成訳案をプレビューで対象2件・保留7件に分離。有効化後の新規訳も同じ基準で検査。追加のAI送信なし。')
    observe(2, '数字・リンク・コード・チェック項目の改変、電話番号や危険な指示を保留し、正常訳だけを公開。原文警告と不正な訳文の双方を検査。')
    observe(3, '改版・旧回答、期限失効、権限喪失、非公開化、緊急停止と他案件での操作を拒否。承認済み訳と公開対象外の情報を保護。')
    observe(4, '同一応答の再送、競合、容量超過で一部だけ公開されず訳案を保持。容量回復後の再検査、再起動後の履歴、撤回後の再公開防止を確認。')
    observe(5, '日英1360/360pxで有効化・手入力・保留理由を確認。公開とメンバー画面、既存自動翻訳、141件の一括承認・320pxキーボード操作が合格。')


def settings_pages():
    run('settings_test.py', require=[
        'G1 permission changes', 'G1 reader, auditor',
        *['G2–G5 project actions, nested links, personal controls, reload, history, keyboard, layout '+mode
          for mode in ('ja 1360','en 360')]])
    run('issue_agents_test.py', '--shortcuts', '--scope', require=[
        'shortcut modes:', 'shortcut markdown:', 'review scope 87'])
    run('ux_test.py', '--session', '--scope', require=[
        'G3 signed out, malformed storage, expired session, sign-in and logout 1360',
        'G5 language, theme, keyboard, fit and motion preference 360'])
    run('guest_cards_test.py', require=['G1 public roles', 'G3 list, filters, board, keyboard, PO preview and no unintended publication 360 en'])
    observe(1, '基本情報、公開範囲、文書公開、翻訳、メンバーへの入口と役割別の表示を照合。閲覧・監査と権限失効を確認し、別案件の設定操作なし。')
    observe(2, '案件未選択でも言語・テーマ・実行キーを個人設定から操作。ブラウザーでの保存と再読込を確認し、プロジェクトへの書き込みなし。')
    observe(3, '設定の直リンク、子画面から戻る操作、再読込、案件切替後の権限と表示内容を照合。')
    observe(4, '日本語1360px・英語360px、明暗、キーボードと動き低減で表示幅と操作を確認。')
    observe(5, '既存設定、Markdown入力での実行キー・IME・連打、ログイン前とログアウト、公開一覧・ボード・POプレビューを回帰検査。')


def ai_completion():
    run('ai_completion_test.py', '--ui', require=[
        'G1 initial off', 'G2 zero boundary', 'G2 active job', 'G3 stop, denied reader',
        'G4 concurrent zero', 'G3 moving into approval', 'G1–G4 custom states',
        'G5 keyboard, toggle, remove, discard, timeline, reduced motion and viewport ja 1360',
        'G5 keyboard, toggle, remove, discard, timeline, reduced motion and viewport en 360',
        'G5 read-only diagram'])
    run('review_handoff_test.py', '--ui', '--scope', require=[
        'G1 default off', 'G2 acquire, return', 'G3 duplicate', 'G4 only valid registered',
        'G5 1360 review roles', 'G5 360 review roles'])
    observe(1, '初期無効で遡及なし。管理者だけが既存経路を指定でき、独自の状態名・改名後にも動作。経路変更で旧設定は無効。')
    observe(2, '有効なAI担当の残工数0の明示報告だけ遷移。残あり、未割当、人、PMO、停止したAI、通常編集、コメント、初動計画では遷移なし。')
    observe(3, '閲覧者、権限失効、緊急停止、タグ未設定、案件間の誤操作を拒否。承認段階に進んでも自動承認や自動完了なし。')
    observe(4, '競合した報告の成功は1回・遷移は1段。報告と遷移を別版で記録し、PMO移管後も実装者を保持。再送、自己審査、未登録・証拠不足の完了を拒否。')
    observe(5, '設定・取消・履歴、閲覧専用の遷移図と移管表示を日英・明暗・1360/360px・キーボード・動き低減で確認。')


def public_creation():
    run('self_visibility_test.py', require=[
        'normal creation pins', 'vulnerability reason only', 'a missing, blank', 'scope, permission',
        'synthetic project-private', 'public payload', 'stopped project'])
    run('issue_agents_test.py', '--charter', '--scope', require=[
        'charter screen:', 'charter permissions:', 'charter rules:', 'review scope 83'])
    run('guest_cards_test.py', require=[
        'G1 public roles', 'G2 PO-only', 'G3 list, filters, board, keyboard, PO preview and no unintended publication 1360 ja',
        'G4 public names', 'G5 192 MiB preview'])
    receipt = json.loads(read_fixed('review-188-receipt.json', '83202b534c7aa177023f371cb62a171f15c91c51c0763e13930c08bf0bbfd7c3'))
    assert receipt['issue'] == 188 and receipt['publicationRevision'] == 135
    charter = receipt['charter']
    assert (charter['previous'], charter['current'], charter['titleOnly']) == (6, 7, ['ja', 'en'])
    assert charter['article'] == '7-2' and charter['verified'] == [
        'defaultPublic','specificVulnerabilityRisk','internalReason','revisitAfterFix']
    assert charter['unchanged'] == ['quorum','requiredYes','separateAuthor','autoComplete','pmoAcceptance','policy']
    rows = receipt['issues']
    assert rows['preserved'] == 158 and rows['summaryOnly'] == 7 and rows['newlyListed'] == 29
    assert rows['createdPublic'] == 1 and rows['total'] == rows['preserved'] + rows['newlyListed'] + 1
    assert rows['fields'] == ['number','title','body','state','tags']
    assert rows['expectedSha256'] == rows['publishedSha256'] and re.fullmatch('[A-F0-9]{64}', rows['expectedSha256'])
    assert rows['events'] == dict(created=30, tags=29, step=89)
    assert all(rows[k] == 0 for k in ('personalAliases','comments','otherEvents','aiGrants'))
    observe(1, '合成Webと実際の起票コマンドで通常課題を一般公開。設定版を固定し、内部番号2に対応する公開番号1へのURLと掲載本文を照合。')
    observe(2, '脆弱性修正の限定理由は内部コメントにだけ保存。非公開の課題・理由・内部IDの露出なし。理由の空欄、空白だけ、501文字を拒否。')
    observe(3, '公開停止、権限失効、別案件、版競合、不適切な入力、部分失敗時の発行回数を検査。非公開への自動切替や二重起票なし。')
    observe(4, '照合記録で第7条の2の原則公開、具体的な危険に限る例外・理由記録と修正後の見直しを確認。第6版から第7版は日英表題だけ変更。合成案件で過去版と議決条件を再検証。')
    observe(5, '匿名集計で既存158件中の概要のみ7件を維持。公開29件と新規1件の件名・本文・状態・タグが一致し、履歴148件に内部コメント・人名なし。合成試験でPOの表示名許可と撤回も確認。')


def release_receipt():
    data = read_fixed('review-175-196-receipts.json',
                      'f9ed4a73548a2be4197ba416d123cd9b2dee546637d3a439ce5d3a2654268d0a')
    return json.loads(data)[str(number)]


def triage_review():
    run('automatic_triage_test.py', '--ui', require=[
        'worker exact payload', 'G1 opt-in, new issues only', 'G3 project key isolation',
        'G2 warnings', 'G4 stop, restart', '#195 G1 opt-in', '#195 G2 one initial',
        '#195 G3-G4 holds', 'G1 public passkey', '#195 G5 ja 1360', '#195 G5 en 360',
        'G5 ja light 1360', 'G5 en dark 360'])
    if number == 175:
        row = release_receipt()
        assert row['issue'] == 175 and row['web'] == '1.0.36'
        assert row['firstEvents'] == ['created', 'tags', 'progress']
        assert row['tagEvents'] == row['tagRevision'] == row['revisionAfterClassification'] == 1
        assert row['revisionAfterProgress'] == 2 and row['state'] == 'open' and not row['assigned']
        assert row['priority'] == 'normal' and row['actor'] == 'demiglace-triage'
        assert row['added'] == ['testing', 'ops', 'ai'] and not row['removed'] and not row['recovered']
        assert row['holdInstructions'] == ['inspect reason', 'PO requeue only if unsent and eligible',
                                           'no resend after hold or interruption', 'designated human fallback']
        observe(1, '合成案件で有効化前の未分類分は対象外。新規未分類のみ待機し、同時取得2件中1件だけ受理。回答後の再分類なし。')
        observe(2, 'Web 1.0.36の実証記録で、AIの分類動作を試す運用課題に既存のtesting・ops・aiを初回に一括追加。合成案件で候補外・重複を拒否。')
        observe(3, '実証時は未対応・担当なし・優先度通常・第1版を維持。次の進捗登録で第2版。合成案件でも自動遷移OFFでタグ以外の全項目が保存前と一致。')
        observe(4, '実証履歴の起票と進捗の間にdemiglace-triageの追加1件。タグ版1、追加3件、削除・推定復元なし。合成案件でもAI名を照合。')
        observe(5, '進捗記録に保留理由の確認、未送信で再受付可能な場合のみPOが戻し、回答保留・中断は再送せず指定した人へ引継ぐ手順あり。合成試験で保留・手動競合・再起動を確認。')
    else:
        assert number == 195
        observe(1, '合成案件で有効な直通経路だけを許可。初回タグと同時に未対応から独自の「分類完了」へ1段進み、状態名の変更後も同じIDを使用。')
        observe(2, '初回2タグの保存成功でタグ第1版・課題第2版に更新。担当、優先度、見積4、残3時間を含むタグ以外の全項目が前後で一致。')
        observe(3, '分類保留、権限失効、担当者との競合、停止、経路変更や理由必須の条件で自動遷移を抑止。回答による遷移先指定を拒否。')
        observe(4, '回答再送後も履歴は起票、AIのタグ追加、AIの状態変更の順で各1件、監査1件。再起動後にも重複なし。')
        observe(5, '初期無効、既存案件に遡及なし、他案件も無効を維持。日本語1360px・英語360pxでキーボードによる取消・有効化・解除を確認。')


def review_stages():
    run('review_stages_test.py', '--ui', require=[
        'G1 off by default', 'G2 queued vs claimed', 'G3 explicit human claim', 'G4 failure, missing proof',
        '1360 ja PO shortcut', '360 en PO shortcut', 'G5 disable preserves'])
    # The real 20-minute expiry exceeds the review worker's 850-second test budget.
    row = release_receipt()
    assert row['leaseSeconds'] == 1200 and row['scope'] == 'synthetic'
    assert row['observed'] == ['running before expiry', 'returned once to implementer', 'late answer rejected']
    observe(1, '合成案件の状態遷移図と課題画面で独自名のレビュー待ち、レビュー中（AI）、レビュー中（人間）を区別。初期無効で管理者のみ設定。')
    observe(2, '受付では待ちを維持。司法AIの取得時にレビュー中（AI）、版を保持し二重取得と手動完了を拒否。再起動後も全項目合格と受入れ条件充足でPMOが1回だけ完了。')
    observe(3, '権限のある人だけが明示的に引受け可能。二重引受け、自己審査、他人による終了と権限失効後の操作を拒否。本人の完了・差し戻しを確認。')
    observe(4, '不合格、証拠不足、取消、停止、改版・競合時に誤完了なし。実時間20分の合成期限試験の記録で実装者へ1回だけ差し戻し、遅延回答を拒否。')
    observe(5, '日本語1360px・英語360pxで一覧、カンバン、詳細、履歴、公開画面と許可設定への導線を確認。無効化で既存の履歴と標準経路を維持。')


def quick_start():
    row = release_receipt()
    for name, digest in row['sha256'].items():
        assert hashlib.sha256(Path(name).read_bytes()).hexdigest() == digest
    assert (row['originalLinks'], row['originalCodeBlocks']) == (62, 12)
    assert row['display'] == ['1360 light', '1360 dark', '360 light', '360 dark']
    run('readme_walkthrough_test.py', require=[
        'English scope', 'root sign in and EN', 'Notes issue #1', 'three markdown criteria',
        'Kanban > Open', 'independent MCP reviewer', 'stop and resume preserve'])
    observe(1, '英語の冒頭で個人開発者と小規模チーム、AIの修正報告を別担当が要件ごとに検証し、人が証拠を見て完了を決める流れを照合。')
    observe(2, '合成案件の一覧と審査の実画面を明暗4画像で掲載。別アカウントのMCP審査役が例の3条件中2件合格、再接続は未確認と回答し、課題はレビュー待ちに残った。')
    observe(3, '公開閲覧と手元の試用を分け、準備と制約を明記。隔離Dockerでローカル証明書と稼働状態を照合し、Chrome英語画面で起票、再読込とカンバン表示、停止・再開に成功。')
    observe(4, '運用ガイドへの見出しリンクを照合。固定した文書の比較記録で移行前のコード例12件とリンク62件を維持し、導入・独立審査・監査の手順へ案内。')
    observe(5, 'README、運用ガイド、画像4点のハッシュが描画試験時と一致。明暗各1360pxと360pxで画像切替、幅、キー操作を確認。再試験は一時環境限定、実案件への接続なし。')


def desktop_alerts():
    run('desktop_notifications_test.py', require=[
        'G1 private account preferences', 'G2 personal unread', 'G1 ja 1360', 'G2-G3 background tab',
        'G2 document proposal', 'G3-G5 en 360', 'G2 native project PR', 'G3-G4 project switch', 'G4 denial'])
    row = release_receipt()
    assert not row['manualWindowsBanner'] and not row['pushService']
    for browser in ('chrome', 'msedge'):
        result = row['native'][browser]
        assert (result['hiddenTabs'], result['shows'], result['revocation']) == (2, 1, 'verified')
    observe(1, '初期OFF、本人のブラウザー設定で操作時だけ許可を要求。拒否、閉じた場合、未対応時の案内、テスト通知と別アカウントの分離を確認。')
    observe(2, '選択案件の本人宛てだけを取得。設定前の未読を除き、背面での課題・文書発議の新着、PRへの移動を合成試験で確認。既読状態は維持。')
    observe(3, '合成画面で複数新着を集約し本文・名前を除外。Chrome・Edgeの実通知イベント記録で同一利用者の背面2タブから各1回だけ表示。OSバナーの目視は含めない。')
    observe(4, '通知クリックで対象へ移動、下書きは保持。無効化、ログアウト、期限・権限失効、案件切替で旧通知を破棄し、通信断からの復帰と遅延応答を確認。')
    observe(5, '日本語1360px・英語360px、明暗、キーボードと動き低減を確認。既存アプリ内通知の既読操作や設定には影響せず。全タブ終了後の配信なし。')


def unfinished_issues():
    markers = ['G1 independent final states']
    for view in ('member', 'public'):
        for width in (1360, 360):
            markers.extend([f'G2 G3 {view} {width} count', f'G4 G5 {view} {width} live reopen'])
    run('unfinished_test.py', require=markers)
    observe(1, '標準の完了と独自の終了2状態を除外。同名の非終了状態「未完了」は対象に残り、再開すると1件復帰し再終了で除外。')
    observe(2, '初期表示は全件。メンバー8件中5件、公開7件中4件の未完了を一覧・カンバンで照合。複数件、該当0件、1件、解除で全7列に戻ることを確認。')
    observe(3, '未完了と検索・タグ・担当・優先度・種別を同時に指定。担当あり・なしと種別の切り替えで件数と該当課題を照合。')
    observe(4, '状態変更後のメンバー自動更新と公開再取得で絞り込み5条件と未完了・フォーカスを維持。内部用の課題は公開件数と一覧に出ない。')
    observe(5, 'Chromeでメンバー・公開ともに日本語1360px明色と英語360px暗色を試験。キーボードで選択・解除・カンバン切替。動き低減時の幅と操作も確認。')


def required_assignees():
    run('assignee_requirement_test.py', require=[
        'G1 a new rule', 'G1 manager', 'G2 automatic tags', 'G2 human handoffs', 'G3 no route',
        'G3 a tag gate', 'G4 zero remaining', 'G4 setting and handoffs', 'G5 1360 ja', 'G5 360 en',
        'G5 non-managers'])
    run('issue_flow_test.py', '--scope', require=['flow editor:', 'flow validation:', 'flow gates:', 'flow history:'])
    run('review_handoff_test.py', '--scope', require=[
        'G1 default off', 'G2 acquire', 'G3 duplicate', 'G4 only valid registered work'])
    observe(1, '既定オフ、対象案件だけ有効。未割り当てで起票し自動分類と同時にトリアージAI、着手と同時に実装AIを設定。旧課題の着手と中間状態なしの経路も確認。')
    observe(2, '手動の人同士の引き継ぎ、分類AIの応答再送で二重遷移しないこと、2課題の連続着手を確認。各課題で担当解除は422、元の担当と版を保持。')
    observe(3, '経路なし・複数候補・書込権失効では自動設定を拒否し版を維持。担当表または設定の古い版は409。明示的な候補選択後は着手できた。')
    observe(4, '既存の完了履歴を維持。次の操作から必須化、旧未割り当て依頼は失効。残工数0でPMOへ、完了時は実装担当を記録し差し戻し・再開で復帰。')
    observe(5, '管理者限定と再起動を確認。日英1360・360pxでキー操作、状態遷移図と承認経路を検証。事前登録済みだけ自動審査し、証拠不足では完了せず。')


BUILT_INS = {198:required_assignees,197:unfinished_issues,
     196:desktop_alerts,195:triage_review,190:quick_start,189:review_stages,175:triage_review,
     188:public_creation,187:ai_completion,186:settings_pages,185:translation_review,
     184:decision_followup,183:pending_decisions,182:proposal_diff,
     181:automatic_translation,180:document_notifications,173:initial_tags,172:session_restore,171:decision_records,
     170:document_outline, 169:public_cards, **dict.fromkeys(range(161, 169), translation_acceptance),
     **dict.fromkeys(range(145, 161), public_acceptance),124:tab_projects,125:assignments,126:participation,127:publication,128:charter_guard,129:runtime,130:translations,131:passages,132:version,133:release,
     134:handoff,135:handoff,136:reload_focus,137:pull_requests,138:issue_transitions,
     139:public_release,140:public_release,141:public_release,142:review_handoff,143:review_catalog,
     105:documents,106:documents,107:documents,108:timelines,117:projects,118:research,120:delegation,123:drill,122:effort,121:procedures,119:inspections}


def check_implementations(root, catalog):
    for n, entry in catalog.items():
        if entry['mode'] != 'development' or n in BUILT_INS:
            continue
        test = root / 'ops' / f'review_{n}_test.py'
        if not test.is_file() or test.is_symlink():
            raise ValueError(f'Missing installed review test #{n}')


if __name__ == '__main__':
    from justice_ai import CATALOG
    number = int(sys.argv[1])
    if CATALOG[number]['mode'] != 'development':
        raise ValueError('Not a development review')
    if number in BUILT_INS:
        BUILT_INS[number]()
    else:
        # Only a numbered file from the pinned package may run. No command comes from JSON.
        check_implementations(Path.cwd(), CATALOG)
        subprocess.run([sys.executable, '-B', '-u', '-X', 'utf8',
                        f'ops/review_{number}_test.py', '--scope'], check=True)
    print('PASS review scope',number)
