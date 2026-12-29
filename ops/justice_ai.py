"""Run only the installed, fixed acceptance suites. Never interpret ticket text."""
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess as sp
import sys
import tempfile
import time
import uuid
from justice_env import child_env

MODEL = 'gpt-6.2-sol'
PROJECT_REVIEWS = (100,101,102,103,104,117,118,120,105,106,107,108,119,121,122,123,124,125,126,127,128,129,130,131,132,133,134,135,136,137,138,139,140,141,142)
SUITES = {
    142: ("レビュー時の担当者移管・独立審査。合成2案件の試験と配布・受入れの固定記録を照合。", ["#142 check1", "#142 check2", "#142 check3", "#142 check4", "#142 check5"]),
    139: ("MITと公開履歴、GitHub main の照合。固定した監査記録と配布ファイルを検査。", ["#139 check1", "#139 check2", "#139 check3"]),
    140: ("既存の読み取り専用コネクタ。稼働観測と合成試験を検査。実PR作成・外部更新は対象外。", ["#140 check1", "#140 check2", "#140 check3"]),
    141: ("英語README、公開一覧、日英・明暗。合成案件と固定した配布記録を検査。", ["#141 check1", "#141 check2", "#141 check3", "#141 check4"]),
    137: ("独立型PRとGitHub・GitLab連携型の課題管理。合成Git・模擬ホストの動作と固定した回帰・配布記録を検査。実リポジトリ接続・実マージは対象外。", ["#137 check1","#137 check2","#137 check3","#137 check4","#137 check5"]),
    138: ("チケットの状態変更を過去・新規とも元のイベントで一度だけ表示。合成履歴と固定した旧版・回帰・配布記録を検査。", ["#138 check1","#138 check2","#138 check3"]),
    124: ("同一ブラウザーでタブごとに選択したプロジェクトの保持、再ログイン、直接URL、ログアウト、再読み込みを合成2案件で確認。", ["#124 check1","#124 check2","#124 check3"]),
    126: ("本人認証済みアカウントの参加申請、現職POが権限内での期限付き承認、本人確認、失効と監査。公開とは独立した隔離試験。", ["#126 check1","#126 check2","#126 check3","#126 check4"]),
    127: ("POの明示的な選択を固定した匿名閲覧ページの隔離試験。非公開初期値、項目制限、停止、監査。本番の公開や認証変更は対象外。", ["#127 check1","#127 check2","#127 check3","#127 check4"]),
    134: ("憲章に明記した種別だけ担当を制限。人とAIの選択、PMO担当表、現在担当するAIからの限定引き継ぎ、権限とUIを合成課題で確認。", ["#134 check1","#134 check2","#134 check3","#134 check4","#134 check5"]),
    135: ("憲章と課題上での担当者ワークフロー図と一覧の一致。承認や状態変更の実行は行わず、候補や差し戻しの条件を確認。", ["#135 check1","#135 check2","#135 check3","#135 check4"]),
    136: ("F5相当のブラウザー再読み込み直後だけ、自動復元した見出しの赤枠を抑制。直リンクと手動操作のフォーカスを維持。", ["#136 check1","#136 check2"]),
    125: ("合成課題の適任者への引継ぎから担当AIの初動分析・報告、二重着手と権限逸脱の防止。実装や公開の自動化は対象外。", ["#125 check1","#125 check2","#125 check3","#125 check4"]),
    128: ("上位規程と課題を経由する命令の遮断、確認と原文保持。日英の既知例、操作権限の分離と検出限界を検査。", ["#128 check1","#128 check2","#128 check3"]),
    129: ("Webの.NET 11移行と旧Webへの切り戻し、再適用。合成課題で旧ワーカーとDBを維持。", ["#129 check1","#129 check2"]),
    130: ("課題の選択項目だけの翻訳依頼と原文・参考訳、失効と失敗。模擬応答のみ。実訳品質や契約単価は対象外。", ["#130 check1","#130 check2"]),
    131: ("憲法と要件・基本・詳細設計の見出し、段落、重複、改版時の履歴、Git章へのリンクを合成文書で検査。", ["#131 check1","#131 check2"]),
    132: ("稼働中のWeb配布版3桁の左サイドバー表示と狭い画面の開閉、他操作との両立。", ["#132 check1","#132 check2"]),
    133: ("以前のWeb反映（7616ae0）の固定済み配布記録と照合結果の検証。今回の配布、現時点の稼働や公開の判定は対象外。", ["#133 check1","#133 check2","#133 check3"]),
    123: ("公開一覧が消える合成障害の8工程、引継ぎ・停止・再発・切り戻し、資源分離を検査。本番操作なし。", ["#123 check1","#123 check2","#123 check3","#123 check4"]),
    122: ("合成作業実績の人・AI・待ち、重複・欠測・期間と権限・改善先。実在メンバーの調査は行わない。", ["#122 check1","#122 check2","#122 check3","#122 check4"]),
    121: ("製品Gitの固定手順を合成2課題で隔離実行、承認・証跡の分離と後片付け。実製品への操作なし。", ["#121 check1","#121 check2","#121 check3","#121 check4"]),
    119: ("合成課題と承認済み3文書の要件確認、テスト例・原文と人の判断、失効の検証。実文書送信なし。", ["#119 check1","#119 check2","#119 check3","#119 check4"]),
    105: ("要求IDと3文書の追跡、差分と権限を合成データで確認。実文書への適用は対象外", ["#105 check1","#105 check2"]),
    106: ("専用の説明担当AIの権限、版、根拠表示と履歴。模擬回答のみで実モデルの精度は対象外", ["#106 check1","#106 check2"]),
    107: ("ローカルGitと合成リモートを読み取り専用で利用し、承認と統合、障害復旧を確認。外部Gitへの書込みなし", ["#107 check1","#107 check2"]),
    108: ("合成のメンバー・監査・通知・憲法・プロジェクト名の履歴を時系列で検証。実データ変更なし", ["#108 check1","#108 check2"]),
    120: ("行政AIの作業委託における実装・再試行・提出の制限。隔離環境と模擬入力のみ、実費請求・本番公開なし", ["#120 check1","#120 check2","#120 check3","#120 check4"]),
    117: ("複数プロジェクトの司法AI受付とPMOの独立受入れ。合成環境の分離・失効試験と、初回の固定版PostWPの受入れ記録の照合。製品の再実行は対象外", ["#117 check1","#117 check2","#117 check3"]),
    118: ("開発と保守の改善策を絞るための調査報告。9対象の一次資料参照、発言・施策・目標と実績の区別、活用案・測定法の記載を検査。リンク先の再取得・個別発言の真偽の再認定は対象外", ["#118 check1","#118 check2"]),
    102: ('作業スレッドの任意連携。合成の通常・子スレッドと実際の追跡API、画面、再起動。実T3への接続・アプリへの貼り付けは対象外',
         ['#102 input','#102 registration','#102 privacy','#102 directions',
          '#102 unlink','#102 restart','#102 integrity','#102 optional',
          '#102 limit']),
    103: ('要件定義書、基本設計書、詳細設計書の一括改訂。専用AIの入出力は合成回答を使い、実モデルの判断精度と実文書送信は対象外',
         ['#103 roles','#103 proposal','#103 waiting','#103 analyst',
          '#103 report','#103 approval','#103 revision','#103 revocation',
          '#103 persistence','#103 screens']),
    104: ('プロジェクト憲章の現行憲法全文と改正履歴。合成12版で管理者と閲覧者の画面、通信断、再起動、適用版を検証。本番の改正は対象外',
         ['#104 full','#104 source','#104 timeline','#104 navigation',
          '#104 permissions','#104 versions','#104 retry','#104 ballot']),
    100: ('課題のタグ単独変更と独立受入れの保全。合成課題と模擬回答が対象。本番の分類結果と配備の再認定は対象外',
         ['#100 tag rights','#100 tag isolation','#100 tag editor',
          '#100 tag concurrency','#100 tag coverage','#100 tag history',
          '#100 tag review','#100 tag receipt','#100 tag audit']),
    101: ('プロジェクト憲章の導線、権限、現行版と履歴。合成案件のブラウザとAPIに限定し、本番の設定変更は対象外',
         ['#101 charter navigation','#101 charter routes','#101 charter diagram',
          '#101 charter mobile','#101 charter versions','#101 charter recovery',
          '#101 charter roles','#101 charter approval','#101 charter ballot']),
    99: ('通常課題の独立受入れ。合成の課題と模擬AI回答でPMOの依頼、照合、保留、完了を検証。実運用や正式な三権判定は対象外',
         ['missing, duplicate, swapped','PMO excludes answered','scoped authentication','partial checklist',
          'opt-in, old answers','failure, inconclusive','comments, charter amendment','a pre-registered review',
          'PMO self-assignment','replay from another request','independent offline tests','PMO mobile receipt',
          'PMO dependency chain','PMO stale waits','PMO candidate pins']),
    95: ('AIの委任・独立判定・実行環境・監査復元。隔離した合成案件と模擬機密のみ。本番への攻撃、外部保管・実請求の検証は対象外',
         ['REST and MCP scopes','G02 three-branch','G02 expired peer','A17 alternate clients',
          'PMO reference pass','PMO rechecks all dependencies','emergency stop excludes PMO',
          'identity child environment','offline reconstruction of','read-only offline CLI recovery']),
    96: ('司法AIの環境変数と専用認証の選択・拒否を合成プロファイルで検証。実端末の分離、専用アカウントへの移行と実認証は対象外',
         ['identity child environment','identity Git and request','identity preflight and cleanup',
          'identity partial setup','identity account and certificate']),
    97: ('プロジェクトの緊急停止と明示再開。ローカルの合成案件、実プロセスと模擬再生端末。実端末の停止や外部推論の中断は対象外',
         ['emergency stop across restart','emergency stop invalidates the lease','queued review stays cancelled',
          'local review and child exited','emergency stop removes the running work container',
          'emergency stop interrupts an active order','emergency stop excludes PMO','replay pending across resume']),
    98: ('本人用端末の追加・個別解除とロールバック。隔離環境の合成証明書のみ。実機のWindows鍵・ブラウザ・既存TLS接続の遮断は対象外',
         ['device before enrollment','device after enrollment','device after removal','generation 2','isolated encrypted recovery']),
    88: ('Gitによる分担・引継ぎ、PR単独と組合せの検証、統合待ちと履歴の照合。ローカルGitと模擬GitHubのみ。実際の外部接続・統合・公開は対象外',
         ['#88 Chrome PR changes', '#88 file pagination', '#88 linked PR status',
          '#88 planned paths', '#88 real Git three-PR candidate', '#88 timeline handover',
          '#88 exclusive branch', '#88 submitted paths', '#88 mobile planned overlap',
          '#88 narrow approval queue', '#88 timeline order rationale', '#88 issue detail shows',
          '#88 combined merge proof', '#88 real three-merge chain', '#88 original review order',
          '#88 narrow merge mismatch', '#88 merged tree compared', '#88 late merged response',
          '#88 queue, verified trees', '#88 simultaneous path updates', '#88 owner-only stop',
          '#88 partial integration', '#88 approved Git tree', '#88 automatic result held',
          '#88 single PR automatic', '#88 wrong single tree']),
    94: ('PMOの完了候補、憲法による許可と自動完了、依存先、監査。隔離した合成課題のみ。実課題の変更と公開は対象外',
         ['PMO preview','PMO reference','PMO opt-in','PMO rechecks','PMO audit']),
    1: ('DG-001 オフラインの兼任拒否と4区分、入力境界。人間の議決と公開は対象外', []),
    89: ('詳細と同じMarkdownでコメントを投稿・閲覧。隔離環境のみ', ['comment markdown preview, reload and reader','comment markdown rights and compatibility','markdown attachment persistence and access']),
    87: ('入力欄からの実行キーの選択と改行。隔離環境のみ', ['shortcut modes','shortcut markdown']),
    86: ('画面上部の通知の手動・自動消去。隔離環境のみ', ['notice dismissal','notice timeout']),
    93: ('IPA用語の画面表示、入力保持と定型文の照合。自由記述の自動校正は対象外', ['IPA labels','IPA history','IPA vocabulary']),
    92: ('プロジェクト内の表示名。隔離環境のみ', ['display name UI','display identity','display persistence']),
    91: ('メンバーの変更履歴。隔離環境のみ', ['member timeline UI','member timeline audit','member timeline restart']),
    90: ('プロジェクト設定のロゴ変更と表示。隔離環境のみ', ['project logo UI','project logo rights','project logo persistence']),
    85: ('プロジェクト名の編集と作成・改名履歴。隔離環境のみ', ['project name UI','project name rights','project name persistence']),
    84: ('ダッシュボード・課題一覧・カンバン・詳細のアイコン、文字ラベル、動きの低減。美観は本人確認', ['dashboard icons','issue icons','workspace 1440','workspace 390','workspace 320','workspace 960']),
    83: ('プロジェクト憲法の閲覧・改正と議決条件。隔離環境のみ', ['charter screen','charter permissions','charter rules']),
    82: ('一覧とカンバンの末尾から件名で詳細を開く。隔離環境のみ',
         ['title navigation']),
    81: ('複数の終了状態と個別の遷移条件。隔離環境のみ',
         ['terminal editor','transition policy']),
    80: ('一覧とカンバンの表示、詳細での状態操作。隔離環境のみ',
         ['issue listing','detail transitions']),
    79: ('本人向けの名称選択と記録。候補の採否は本人が決定する。隔離環境のみ',
         ['choice privacy','choice screen','check name','choice history']),
    78: ('メンバー一覧と招待画面の分離、招待と権限制御。隔離環境のみ',
         ['invite navigation','invite kind','invite submit','invite access','invite pending']),
    76: ('状態遷移図と段階承認、課題への適用と履歴。隔離環境のみ',
         ['flow editor','flow validation','flow gates','flow history']),
    77: ('AIメンバーの登録、権限の制限、専用キー失効と三権分掌。隔離環境のみ',
         ['agent roster','agent permissions','agent revocation','agent duty']),
    75: ('タイムライン末尾の追加操作、要件適合チェックの依頼と取消、編集差分、画像添付とダウンロード。隔離環境のみ',
         ['timeline composer','timeline request','timeline edit','timeline attachment']),
    74: ('未確定手順のタブ遷移、初回確定と閲覧者による再取得、チェック依頼の権限。隔離環境のみ',
         ['empty playback navigation','draft, first publication','review handoff and permission']),
    73: ('PostWP 由来の Markdown 編集、貼り付け画像の保存と閲覧。隔離環境のみ',
         ['markdown toolbar, paste and preview','markdown attachment persistence and access']),
    72: ('プロジェクトと課題・意思決定の一覧および詳細のパス。隔離環境のみ',
         ['project paths, issue number','direct link isolation']),
    71: ('課題の時系列、コメント・添付、意思決定と要件適合チェックの導線。隔離環境のみ',
         ['timeline decision and comment order','timeline review chronology']),
    69: ('意思決定の書体選定とParisienneの表示。隔離環境のみ',
         ['Parisienne on login','mobile, desktop','owner, project','restart and unchanged']),
    70: ('人間とAIの担当区分、割当と解除。自動起動は対象外。隔離環境のみ',
         ['browser registration','write isolation']),
    68: ('要件適合チェックの要件別表示、誤合格拒否と履歴。隔離環境のみ',
         ['missing, duplicate, swapped','automatic review UI','scoped authentication','partial checklist']),
    67: ('プロジェクト別の色とラベル、未設定時の導線、複数タグ、検索、管理・編集・閲覧権限、再起動。隔離環境のみ',
         ['permissions, duplicate, stale, in use','empty tags','tag colors and labels','multiple tags',
          'tag search','tag filter','reader access','separate catalogs','Chrome desktop, 375px','writer assigns tags','project isolation, deletion and restart']),
    66: ('課題工数の登録・編集・一覧・進捗・再起動と合成移行。本番データ移行の証明は対象外',
         ['hours creation','hours UI 390','hours UI 1440','hours progress','hours migration','hours versions','hours restart']),
    2: ('DG-001 オフライン判定器の4区分と承認入力', []),
    3: ('DG-001 事前8条件と承認票の反例', []),
    4: ('隔離した合成案件の暗号化復元・親子/依存・添付照合と模擬本人証明書交換。実環境の鍵は対象外',
        ['generation 1','generation 2','isolated encrypted recovery']),
    5: ('G02 三権分離、兼任・失効・別名の拒否', ['G02 three-branch','G02 expired peer']),
    6: ('G01 議決、改版、失効と監査', ['G01 A16 legislation roles','G01 concurrent']),
    7: ('G03 委託、予算と取消、隔離作業', ['G03 sandbox isolation','G03 work orders','G03 cancellation','A22 expired order']),
    8: ('G04/G05 計画固定と証拠、4区分', ['G04/G05 judiciary','G04/G05 mandatory']),
    9: ('G06/G07 追跡と改善', ['G06/G07 bidirectional','G07 failed','A18 version-pinned']),
    10: ('G08 充足率・保留と権限', ['G08 A23 dashboard','A23 distinct','G08 appeal resolved']),
    11: ('A16〜A23 合成の独立した受入れテスト。実参加者と実公開は対象外', ['G01 A16','A17 alternate','A18 version','G04/G05 judiciary','A20 original','A21 auditor','A22 expired','A23 distinct'])
}


def fingerprint(root):
    h = hashlib.sha256()
    for p in sorted(root.rglob('*')):
        if p.is_file() and '__pycache__' not in p.parts:
            h.update(p.relative_to(root).as_posix().encode()+b'\0'+hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def run(args, cwd, seconds, env, data=None, active=lambda: True, capture=None):
    with (capture.open('a+b') if capture else tempfile.TemporaryFile()) as output:
        proc = sp.Popen(args, cwd=cwd, env=env, stdin=sp.PIPE if data else sp.DEVNULL,
                        stdout=output, stderr=sp.STDOUT, creationflags=sp.CREATE_NO_WINDOW)
        try:
            if data:
                proc.stdin.write(data)
                proc.stdin.close()
            until = time.monotonic()+seconds
            while proc.poll() is None:
                try:
                    proc.wait(timeout=15)
                except sp.TimeoutExpired:
                    if time.monotonic() >= until or not active():
                        raise TimeoutError()
        finally:
            if proc.poll() is None:
                sp.run(['taskkill.exe','/T','/F','/PID',str(proc.pid)],env=child_env(),capture_output=True,timeout=15)
                proc.wait(timeout=10)
        output.seek(0)
        return proc.returncode, output.read().decode('utf-8','replace')


def codex(scope, facts, active):
    exe=next((Path(os.environ['APPDATA'])/'npm/node_modules/@openai/codex').rglob('codex.exe'))
    schema=dict(type='object',additionalProperties=False,required=['outcome','summary'],
                properties=dict(outcome=dict(type='string',enum=['pass','fail','inconclusive']),
                                summary=dict(type='string')))
    prompt=('独立した要件適合チェック。与えた合成データによるテストの観測結果だけを評価し、IPAの基本情報技術者試験シラバスの用語（回帰テスト、受入れテストなど）を用い、日本語で根拠と限界を300字以内で報告。'
            'ツールを使わず、実運用・本番の合格を主張しない。検査未完了、証明不足ならinconclusive。'
            '観測した要件違反だけfail。全必須条件を確認できた範囲のみpass。対象と証拠\n'+scope+'\n'+facts)
    env=child_env()
    with tempfile.TemporaryDirectory() as folder:
        d=Path(folder)
        (d/'format.json').write_text(json.dumps(schema))
        args=[str(exe),'exec','--ignore-user-config','--ephemeral','--skip-git-repo-check',
              '--sandbox','read-only','--disable','shell_tool','--disable','apps','--disable','plugins',
              '-c','web_search="disabled"','-c','model_reasoning_effort="low"','-m',MODEL,
              '--output-schema',str(d/'format.json'),'-o',str(d/'result.json'),'-']
        code,log=run(args,d,150,env,prompt.encode(),active)
        if code:
            raise RuntimeError('Codex unavailable')
        answer=json.loads((d/'result.json').read_text(encoding='utf8'))
        if answer['outcome'] not in ('pass','fail','inconclusive') or not answer['summary'].strip():
            raise ValueError()
        return answer


def preflight(env,number,partial,active):
    checks=[['version','--format','{{.Server.Os}}']]
    if number in (4,7,11,66,88,95,97,98,121,137):
        checks.append(['image','inspect','python:3.12-slim-bookworm','--format','{{.Os}}'])
    if number in (4,98):
        checks.append(['image','inspect','nginx:stable-alpine','--format','{{.Os}}'])
    for args in checks:
        for delay in (0,2,5):
            time.sleep(delay)
            if not active():
                raise InterruptedError()
            try:
                proc=sp.run(['docker',*args],env=env,capture_output=True,timeout=12,
                            creationflags=sp.CREATE_NO_WINDOW)
                if proc.returncode==0 and proc.stdout.strip()==b'linux':
                    break
                reason=f'exit={proc.returncode}'
            except sp.TimeoutExpired:
                reason='timeout'
            with partial.open('ab') as log:
                log.write(('preflight '+str(args)+' '+reason+'\n').encode())
        else:
            raise ConnectionError('Docker preflight')


def save_proof(evidence,log):
    proof=hashlib.sha256(log).hexdigest()
    dest=evidence/(proof+'.log')
    if not dest.exists():
        dest.write_bytes(log)
    if hashlib.sha256(dest.read_bytes()).hexdigest()!=proof:
        raise OSError('evidence verification failed')
    return proof


def evaluate(root, expected, number, active, request_id=None, findings=None):
    evidence=root.parent/'evidence'
    evidence.mkdir(exist_ok=True)
    partial=evidence/(str(uuid.UUID(request_id) if request_id else uuid.uuid4())+'.partial')
    partial.write_text(f'review={number} suite={expected} request={partial.stem}\n',encoding='ascii')
    try:
        return evaluate_scope(root,expected,number,active,partial,findings)
    except Exception as exc:
        with partial.open('ab') as output:
            output.write(('\ninterrupted: '+type(exc).__name__+'\n').encode())
        proof=save_proof(evidence,partial.read_bytes())
        return 'inconclusive',expected,f'検証中断（{type(exc).__name__}）。検証ログ SHA-256 {proof}'


def offline_results(root, code, log):
    required=(root/'experiments/governance/required-tests.txt').read_text(encoding='utf-8').splitlines()
    cases=re.findall(r'^test_\w+ \(((?:test_independent|test_boundary)\.\w+\.test_\w+)\) \.\.\. ok\s*$',log,re.M)
    independent=sum(name.startswith('test_independent.') for name in required)
    boundary=sum(name.startswith('test_boundary.') for name in required)
    complete=(code==0 and (independent,boundary)==(26,4) and len(set(required))==len(required)
              and sorted(cases)==sorted(required) and re.search(r'\nRan 30 tests in [\d.]+s\s+OK\s*\Z',log) is not None)
    facts='DG-001 独立テスト26件成功、実装側の入力検証の回帰テスト4件成功' if complete else 'DG-001 テスト未完了'
    return complete,facts,'\n'.join(cases)


def integration_summary(count, hits):
    return f'Docker統合テスト PASS {count}行。確認項目 '+', '.join(hits)


def terminology_observations(passes, markers):
    shared = {
        'PASS charter screen: adoption, amendment, mobile read-only history and escaped text',
        'PASS charter permissions: writer isolation, concurrent edits, protected tests and projects',
        'PASS charter rules: quorum, votes, separation, pinned revision and restart',
    }
    end='PASS review scope 93'
    details=[]
    common=checks=unknown=0
    for line in passes:
        if any(line.startswith('PASS '+key+': ') for key in markers):
            checks+=1
        elif line in shared:
            common+=1
        elif line!=end:
            # Unclassified console output may include local identifiers.
            unknown+=1
            line='PASS 未分類（内容非送信）'
        details.append(line[:195])
    facts=(integration_summary(len(details), markers)+f'。必須{len(markers)}項目の成功記録{checks}行、'
           f'共通テスト{common}行、終了記録{passes.count(end)}行、未分類{unknown}行')
    return facts, '\n'.join(details)


def pull_observations(passes,markers):
    checks=[]
    common=[]
    end='PASS review scope 88'
    for line in passes:
        if any(line.startswith('PASS '+m) for m in markers):
            checks.append(line[:195])
        elif re.fullmatch(r'PASS A11 [0-9a-f-]{36} zero automatic posts, one approved, one ambiguous without retry',line):
            common.append('PASS A11 '+line.split(' ',3)[3])
        elif line=='PASS GitHub import, permissions, external ID, MCP, links, failures, posting controls and restart':
            common.append(line)
    ends=passes.count(end)
    extra=len(passes)-len(checks)-len(common)-ends
    # Only fixed test output may cross the model boundary.
    detail=checks+common+['PASS 未分類（内容非送信）']*extra+[end]*ends
    facts=(f'Docker統合テスト PASS {len(detail)}行。内訳は #88 専用テスト{len(checks)}行'
           f'（必須{len(markers)}項目）、共通テスト{len(common)}行、終了記録{ends}行、未分類{extra}行')
    return facts,'\n'.join(detail)


def cleanup_review(root,env,number):
    project='dgtest'+uuid.UUID(env['DG_TEST_UUID']).hex
    def docker(*args,check=True):
        return sp.run(['docker',*args],cwd=root,env=env,capture_output=True,
                      timeout=80,creationflags=sp.CREATE_NO_WINDOW,check=check)

    try:
        if 'DG_REVIEW_LABEL' in env:
            # The proxy, work container and archive are outside Compose.
            label='label='+env['DG_REVIEW_LABEL']
            for resource in ('container','volume'):
                query=(resource,'ls','-q','--filter',label)
                if resource=='container':
                    query+=('-a','--no-trunc')
                for ident in docker(*query).stdout.decode('ascii').split():
                    if not re.fullmatch('[a-f0-9]{64}',ident):
                        raise RuntimeError('Unexpected review resource')
                    docker(resource,'rm',*(['-f'] if resource=='container' else []),ident,check=False)
                if docker(*query).stdout.strip():
                    raise RuntimeError('Review resource still present')
    finally:
        try:
            if number in (4,98):
                docker('compose','-p',project+'restore','down','-v')
        finally:
            cleanup=['compose','-p',project]
            if 'DG_PULL_FIXTURE' in env:
                override=Path(env['DG_PULL_FIXTURE'])/'mock.yaml'
                if override.is_file():
                    cleanup.extend(['-f','compose.yaml','-f',str(override)])
            docker(*cleanup,'down','-v','--rmi','local',check=number in (4,88,95,97,98,99,*PROJECT_REVIEWS))


def evaluate_scope(root, expected, number, active, partial, findings=None):
    digest=fingerprint(root)
    if digest!=expected:
        proof=save_proof(partial.parent,partial.read_bytes()+b'fingerprint mismatch')
        return 'inconclusive',digest,'固定した検証環境が変更されたため実行を停止しました。検証ログ SHA-256 '+proof
    scope,markers=SUITES.get(number,('対応する専用テストなし。汎用の回帰テストのみ。証明不足。',[]))
    offline=number in (1,2,3)
    python=Path(sys.executable).with_name('python.exe')
    tests=['ops/justice_scope.py',str(number)] if number in SUITES else ['ops/verify.py']
    if number in PROJECT_REVIEWS and number>=105:
        tests=['ops/development_review_test.py',str(number)]
    if number==96:
        tests=['ops/justice_env_test.py','--scope']
    if number in (69,70):
        tests=['ops/wordmark_test.py' if number==69 else 'ops/issue_agents_test.py','--scope']
    if number==76:
        tests=['ops/issue_flow_test.py','--scope']
    if number==88:
        tests=['ops/github_test.py','--scope']
    if number==89:
        tests=['ops/markdown_test.py','--scope','--comments']
    if number==87:
        tests=['ops/issue_agents_test.py','--scope','--shortcuts']
    if number==86:
        tests=['ops/issue_agents_test.py','--scope','--notice']
    if number==92:
        tests=['ops/issue_agents_test.py','--scope','--display']
    if number==91:
        tests=['ops/issue_agents_test.py','--scope','--member-history']
    if number==90:
        tests=['ops/issue_agents_test.py','--scope','--project-name','--logo']
    if number==85:
        tests=['ops/issue_agents_test.py','--scope','--project-name']
    if number==84:
        tests=['ops/ux_test.py','--workspace','--scope']
    if number==93:
        tests=['ops/issue_agents_test.py','--scope','--charter','--terms']
    if number==83:
        tests=['ops/issue_agents_test.py','--scope','--charter']
    if number==82:
        tests=['ops/issue_flow_test.py','--scope','--titles']
    if number==81:
        tests=['ops/issue_flow_test.py','--scope','--flex']
    if number==80:
        tests=['ops/issue_flow_test.py','--scope','--listing']
    if number==79:
        tests=['ops/wordmark_test.py','--scope','--choices']
    if number==78:
        tests=['ops/issue_agents_test.py','--scope','--invite']
    if number==77:
        tests=['ops/issue_agents_test.py','--scope','--permissions']
    if number==75:
        tests=['ops/wordmark_test.py','--scope','--timeline']
    if number==74:
        tests=['ops/markdown_test.py','--scope','--navigation']
    if number==73:
        tests=['ops/markdown_test.py','--scope']
    if number==72:
        tests=['ops/wordmark_test.py','--scope','--routes']
    if number==71:
        tests=['ops/timeline_test.py','--scope']
    if number==68:
        tests=['ops/justice_test.py','--ui','--scope']
    if number==99:
        tests=['ops/justice_test.py','--acceptance','--scope']
    args=[str(python),'-u','-B','-X','utf8']+(
        ['-m','unittest','discover','-s','experiments/governance','-v'] if offline else tests)
    env=dict(child_env(),DG_WORK_UI='1',PYTHONDONTWRITEBYTECODE='1',PYTHONNOUSERSITE='1')
    env['DOCKER_CONTEXT']='desktop-linux'
    # A killed test process cannot clean up its own isolated Compose project.
    env['DG_TEST_UUID']=uuid.uuid4().hex
    workspace=tempfile.TemporaryDirectory() if number in (4,88,95,96,97,98,121,137) else None
    if number in (88,137):
        env['DG_PULL_FIXTURE']=workspace.name
    elif workspace:
        env.update(TEMP=workspace.name,TMP=workspace.name)
        if number!=96:
            env['DG_REVIEW_LABEL']='io.demiglace.review='+env['DG_TEST_UUID']
    try:
        if not offline and number!=96:
            preflight(env,number,partial,active)
        code,log=run(args,root,850,env,active=active,capture=partial)
    finally:
        try:
            if not offline and number!=96:
                cleanup_review(root,env,number)
        finally:
            if workspace:
                workspace.cleanup()
    if not active():
        raise InterruptedError()
    passes=[line for line in log.splitlines() if line.startswith('PASS ')]
    if offline:
        complete,facts,detail=offline_results(root,code,log)
    else:
        hits=[m for m in markers if any(line.startswith('PASS '+m) for line in passes)]
        complete=bool(markers) and code==0 and hits==markers and f'PASS review scope {number}' in passes
        if 66<=number<=99 or number in PROJECT_REVIEWS:
            complete=complete and all(sum(line.startswith('PASS '+m) for line in passes)==1 for m in markers)
        if number==88:
            complete=complete and passes.count('PASS review scope 88')==1
            facts,detail=pull_observations(passes,markers)
        elif number==93:
            complete=complete and passes.count('PASS review scope 93')==1 and passes[-1]=='PASS review scope 93'
            complete=complete and all(any(line.startswith('PASS '+m+': ') for line in passes) for m in markers)
            facts,detail=terminology_observations(passes,markers)
        elif 95<=number<=99 or number in PROJECT_REVIEWS:
            end=f'PASS review scope {number}'
            complete=complete and passes.count(end)==1 and passes[-1]==end
            endings=passes.count(end)
            if number in PROJECT_REVIEWS:
                # Nested suites also report unrelated successes. Only exact, scoped observations may reach the model.
                observations=[line for line in passes if line.startswith('PASS #')]
                passes=[line for line in observations if line[5:].partition(': ')[0] in markers
                        and line.partition(': ')[2].strip() and len(line)<=195]
                complete=complete and len(passes)==len(observations)==len(markers)
                evidence=passes
            else:
                evidence=[line[:195] for line in passes if any(line.startswith('PASS '+m) for m in markers)]
            facts=f'専用の必須検査{len(markers)}項目。該当する成功記録{len(evidence)}行。終了記録{endings}行'
            detail='\n'.join(evidence+[end]*endings)
        else:
            facts=integration_summary(len(passes),hits)
            detail='\n'.join(line[:195] for line in passes if any(line.startswith('PASS '+m) for m in hits))
            if 66<=number<=94:
                detail+='\n'+f'PASS review scope {number}' if complete else '\n検査の欠落・重複または異常終了'
    complete=complete and fingerprint(root)==digest
    facts+=f'。終了コード {code}。必須検査充足={complete}'
    proof=save_proof(partial.parent,partial.read_bytes())
    # Keep the test output until the runner durably records the response.
    try:
        answer=codex(scope,facts+'\n'+detail,active)
        outcome=answer['outcome'] if complete else 'inconclusive'
        summary=answer['summary'][:1100]
    except (RuntimeError,ValueError,OSError,KeyError,TypeError,TimeoutError):
        outcome,summary='inconclusive','Codexの評価を取得できませんでした。再依頼が必要です。'
    if findings is not None:
        if offline:
            findings.append(dict(key='offline',status='pass' if complete else 'inconclusive',evidence=facts[:240]))
        for marker in markers:
            matches=[line for line in passes if line.startswith('PASS '+marker)]
            ok=len(matches)==1
            if not ok:
                outcome='inconclusive'
            findings.append(dict(key=marker,status='pass' if ok else 'inconclusive',
                                 evidence=matches[0][:220] if ok else '成功記録の欠落または重複'))
        findings.append(dict(key='assessment',status=outcome,evidence=summary[:240]))
    return outcome,digest,f'{scope}\n{facts}\n{summary}\n検証ログ SHA-256 {proof}'

