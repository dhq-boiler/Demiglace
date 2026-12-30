"""Independent checks for public projects and document workflows, without live project access."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from uuid import UUID
from zipfile import ZipFile

from development_review_test import read_fixed, run
from justice_ai import FIXTURES


def fixture(number, folder):
    source = Path(f'artifacts/review-{number}.zip')
    if sha256(source.read_bytes()).hexdigest() != FIXTURES[number]:
        raise ValueError('Unexpected synthetic fixture')
    with ZipFile(source) as archive:
        archive.extractall(folder)


def recorded():
    receipt = json.loads(read_fixed('review-145-160-receipts.json',
        '4eba9fb86ac86b6e3be231d589f580387bb4ecd27361ed409f9a433ecbbbf170'))
    assert receipt['regression']['commit'] == '37aaac7' and receipt['regression']['count'] == 178
    return receipt


def require_output(command, cwd, prefixes):
    env = dict(os.environ, NODE_PATH=str(Path('artifacts/ui/node_modules').resolve()))
    proc = subprocess.run(command, cwd=cwd, env=env, stdout=subprocess.PIPE, encoding='utf8')
    lines = proc.stdout.splitlines()
    for line in lines:
        print('|', line)
    proc.check_returncode()
    for prefix in prefixes:
        assert sum(s.startswith('PASS ' + prefix) for s in lines) == 1, prefix


def tags(legacy=False):
    markers = ['public creation, standalone change', 'historical labels, publication scope',
               'Docker restart preserves', 'Chrome member ja light 1280', 'Chrome member en dark 360',
               'Chrome public ja light 1280', 'Chrome public en dark 360']
    if not legacy:
        run('tag_timeline_test.py', require=markers)
        return
    assert '155 four original labels with four distinct colors on 148' in recorded()['checks']
    tag = 'dg-old-tag-' + UUID(os.environ['DG_TEST_UUID']).hex + ':local'
    with tempfile.TemporaryDirectory() as folder:
        fixture(155, folder)
        subprocess.run(['docker', 'build', '--target', 'app', '-t', tag, folder], check=True)
        try:
            os.environ['DG_LEGACY_TAG_IMAGE'] = tag
            run('tag_timeline_test.py', require=markers+['legacy issue creation, edit and tag-only removal',
                'legacy chips match list ja 1280', 'legacy chips match list en 360'])
        finally:
            os.environ.pop('DG_LEGACY_TAG_IMAGE', None)
            subprocess.run(['docker', 'image', 'rm', tag], check=True)


def posting():
    run('public_posting_test.py', require=['G1 discoverable passkey', 'G1 session expiry', 'G2 confirmation, public projection',
        'G3 timed ban expires', 'G4 keyboard cancellation',
        'member UI and public issue', 'G3 mTLS boundary', 'G4 agent scope', 'G5 manager-only hiding'])


def audit():
    with tempfile.TemporaryDirectory() as folder:
        fixture(148, folder)
        shutil.copytree('artifacts/ui/node_modules/playwright-core',
                        Path(folder)/'artifacts/ui/node_modules/playwright-core')
        require_output([sys.executable, '-B', '-u', '-X', 'utf8', 'ops/poster_audit_test.py'], folder,
            ['A1 cancelled earlier ban', 'A2–A3 clear violation only', 'A4 manager-only restore',
             'A5 prior restoration survives', 'A6 changed publication', 'G3 mTLS boundary', 'G5 manager-only hiding'])


def workspace(mermaid=False):
    command = ['node', 'ops/guest_workspace_ux.cjs']
    if mermaid:
        require_output(command+['--mermaid'], '.', ['#160 G2 altered renderer', '#160 G1/G2 isolated preview']+
            [f'#160 {name} {width}' for width in [1360, 320] for name in [
                'G1/G5 two document chapters, zoom, source, theme, language and width',
                'G2/G3 code, body, comments, unsafe and invalid sources, independent success',
                'G4 navigation, revocation and recovery remove obsolete diagrams']])
        return
    source = Path('src/GuestWorkspace.js').read_text('utf8')
    assert 'item.dataset.state = tone(issue.state)' in source and "el('meta').dataset.state = tone(issue.state)" in source
    assert "'lane ' + tone(id)" in source and 'item.dataset.state=x.state' in Path('src/wwwroot/board.js').read_text('utf8')
    require_output(command, '.', ['opaque sandbox', 'anonymous minute/visibility', 'issue count boundaries']+
        [f'workspace UI, keyboard, filters, board, workflow, deep links, timeline and preferences at {w}px'
         for w in (1360, 360)])


def fields():
    design = read_fixed('design/public-issue-fields.md',
                        '55e718c2d60d30dc23ba3e218955bd72a26beff40545dc8b949537d8f9527870')
    for keyword in ('ipa.go.jp', 'ncsc.gov.uk', '組み合わせ', '実装者', 'AI名', '条件付き', '認証情報', '内部URL'):
        assert keyword in design, keyword
    run('dogfooding_test.py', '--scope', require=['opt-in, all pages', 'restricted audiences, parent bounds',
         'read loss and account suspension', 'initial Private', 'immediate withdrawal', 'browser Public approval'])


def public_docs(extra=()):
    run('guest_documents_test.py', require=['D1 all off', 'D2 proposals excluded', 'D3 approved Git chapters',
        'D4 issue publication', 'D5 narrow admin', 'P1 adding PM', 'P2 additional role', 'P3 role removal',
        '#159 G1 exact previews', '#159 G2 real values', '#159 G3 explain 422', '#160 G1 authenticated sandbox']+
        ['G1-G5 navigation, permissions, 0/1/4 public documents, key presses, reload and layout '+mode
         for mode in ['ja 1360', 'en 320']] + list(extra))


def guides():
    receipt = recorded()
    first, later = receipt['draft'], receipt['proposal']
    assert first['order'] == first['kinds'] == later['kinds'] == ['requirements', 'basic', 'detailed']
    assert first['headings'] == later['headings'] == [f'R-{i:03}' for i in [*range(1,16), *range(901,905)]]
    assert first['origins'] == first['acceptance'] == 19
    for k, a, b in zip(first['kinds'], first['lengths'], later['lengths'], strict=True):
        assert 0 < a < b <= 48000
        assert f'152/154 {k} 19 stable requirement headings, draft and extended guide {a} {b}' in receipt['checks']
        assert f'154 {k} proposal = approved v1 = local guide' in receipt['checks']
    assert '154 first proposal, three documents, PM and PO' in receipt['checks']


def documents():
    run('justice_scope.py', '103', require=['D1 document access', 'D2 proposal text', 'D3 dedicated AI',
        'D4 two explicit roles', 'D5 concurrency', 'D6 documents', 'D7 document navigation', 'D8 draft',
        'G3 duplicate headings', '#157 G1/G2/G5 full-length', '#158 G1-G5 history-first'])


def verify(number):
    if not __debug__ or number not in OBSERVATIONS:
        raise ValueError('Expected a supported issue and enabled assertions')
    if number in (145, 155):
        tags(legacy=number == 155)
    elif number in (146, 147):
        posting()
    elif number == 148:
        audit()
    elif number == 149:
        workspace()
    elif number == 150:
        fields()
    elif number in (151, 153, 159):
        public_docs()
    elif number in (152, 154):
        guides()
        if number == 154:
            public_docs()
    elif number in (156, 157, 158):
        documents()
        if number == 156:
            checks = recorded()['checks']
            assert '156 impact-only agent, same first proposal' in checks and '156 no active impact credential' in checks
            assert all(f'156 {k} result, evidence and recommendation match' in checks
                       for k in ['requirements', 'basic', 'detailed'])
        if number == 157:
            run('git_documents_test.py', require=[f'G{i} ' for i in range(1,6)])
        if number == 158:
            release = recorded()['release']
            assert release[0] == 'v1.0.20 [ 0, 0, 3 ]' and '360px' in release[1] and 'URLs released' in release[2]
    elif number == 160:
        workspace(mermaid=True)
        public_docs()
    else:
        raise ValueError('Missing checks')
    for i, observation in enumerate(OBSERVATIONS[number], 1):
        print(f'PASS #{number} check{i}: {observation}', flush=True)


OBSERVATIONS = {
    145: [
        '合成課題で起票、タグ単独、本文との同時編集を行い、追加・解除をそれぞれ当時の名前で照合。',
        '複数タグの付け替え、並べ替え、同一入力、競合・拒否で余分な履歴がない。',
        '改名・削除後も過去名と古い順を維持。タグ単独操作で課題版・既存審査を維持し再起動後も一致。',
        '限定した公開履歴とメンバー履歴を照合。非公開の変更、別案件の情報、内部識別子を除外。',
        'Chromeで会員と公開の日本語・明色1280px、英語・暗色360px、動き低減と再承認を確認。'],
    146: [
        '仮想認証器でパスキー登録、本人確認必須、8時間のCookie期限、ログアウトと再ログイン、使用済みチャレンジの401を確認。',
        '公開先と本文を確認して起票し、公開詳細に移動。実際の表示と送信内容を照合。',
        '証明書なしの内部API、別案件・Private化後の起票を拒否。メンバー権限を付与しない。',
        '同じ依頼の再送、重複、連投制限、投稿前の取消と入力エラーからの回復を確認。',
        '日本語PCと英語の狭幅・暗色、フォーム操作、既存メンバー画面と投稿停止後の動作を確認。'],
    147: [
        '管理者によるBAN権限の付与・取消、権限のない操作を拒否し、取消後に再付与しても旧キーは無効。',
        '2案件で同一外部投稿者へのBAN効果を分離し、管理権限と会員の操作を維持。',
        '期限付き・無期限の停止対象は既存ログインと再ログインからの起票を拒否。',
        '理由の検査、人とAIの処理範囲、権限変更と実行履歴、委任失効を照合。',
        '期限到達後の自動解除、手動解除後の投稿制限解除、管理者のみの個別非公開、既存投稿の保存とPrivate化を確認。'],
    148: [
        '隔離した0d12c13版で合成投稿だけを時系列で全件取得。案件・投稿者を分離し、過去の有用な投稿を残し最初の違反候補を確認。',
        '合成判定でスパム・宣伝・嫌がらせ・連投の明確な根拠がある投稿だけ論理削除。時刻による一括削除なし。',
        '批判、曖昧さ、根拠不一致、文中の指示を削除理由にせず保留。実投稿や外部判定サービスは未使用。',
        '管理者限定の復元、監査、非公開の維持を照合。古い版、重複、解除後の遅延操作を拒否。',
        '合成環境で不完全な結果を拒否。停止・設定変更による失効と復元後の再BANを確認。実運用なし。'],
    149: [
        '再開可能な完了を含む4状態で異なる背景色を確認。独自終端は既定色となり完了色に誤分類しない。',
        'Chromeで一覧・カンバン・詳細を移動。3画面の状態IDによる配色とメンバー側の状態ID設定を照合。',
        '1360pxと360px、日英・明暗、キーボード、公開停止・再取得と通信しないプレビューを確認。'],
    150: [
        '調査設計書の固定版でIPAとNCSCの出典、公開項目の組合せによるなりすましの判断基準を照合。',
        '担当・実装・レビューの役割と人・AIの表示条件、権限者や連絡先を推測できる項目を分けた判断表を確認。',
        '公開用データで限定投稿、内部情報、他案件を除外。権限喪失と公開停止も確認。表示範囲の変更なし。'],
    151: [
        '全種OFFの初期値、管理者だけの操作、他案件と古いプレビューを拒否。',
        '発議案を除外し確認済みの版だけを保持。改版後も旧公開版を維持し危険な実値を拒否。',
        '個別取り下げ、再起動、Private化での即時停止と再公開時の掲載解除を確認。',
        'Git承認済みの章だけを表示し、原本のパス、連絡先、内部情報を除外。',
        '4文書への直接リンクと表示、日英・明暗、1360pxと320px、事前確認の隔離を確認。'],
    152: [
        '照合記録で要件定義→基本設計→詳細設計の順と、草案24507・21879・26470文字が各48000以内であることを確認。',
        '3草案の要求IDはR-001〜015とR-901〜904の19件で重複・欠落なし。要件側の出所・受入欄も各19件。',
        '草案の後に加筆した別原稿を正式発議と照合。3草案と発議原稿を区別し再送・再登録なし。'],
    153: [
        'ドキュメントの開閉と憲章、要件定義、基本設計、詳細設計の順をChromeで確認。',
        '直リンク・再読み込みで現在の文書を展開し、選択位置を表示。',
        '権限別メニューと公開0・1・4種を確認。閲覧可能な文書がない場合の見出しも確認。',
        '日英・明暗、1360px・320px、Space等のキー操作と動きの低減設定を検査。',
        '既存の会員・公開文書ナビ、公開前確認と取り下げ後の動作を確認。'],
    154: [
        '操作・管理・復旧の記述を含む発議原稿3件を草案からの加筆と照合。共通19要求と文書上限を維持。',
        '合成案件で現職POのPM兼任により公開とAI権限を保持。別の役割変更時の失効と旧キー拒否を確認。',
        '初回発議の原稿・登録した3文書・承認済み第1版の全文一致記録を照合。合成発議では分析前の承認0件を確認。'],
    155: [
        '旧版2d6ec7cで4タグ起票、同時編集、タグ単独解除を保存して新版で再読込し、履歴3件を照合。',
        '改名・削除・同名再作成後も当時の表示と色を維持。別案件・非公開情報の混入を検査。',
        '一覧と復元タグの表示を日英で照合。会員・公開、1280px明色・360px暗色と動き低減を確認。',
        '配布後の本番148番で4ラベルと4色が一致した記録を確認。新規履歴と再起動後の永続化も再検査。'],
    156: [
        '影響分析だけの専用権限を記録で照合。合成案件でREST・MCPの権限超過、古い依頼、重複提出を拒否。',
        '初回発議と保存した分析結果の同一性、3文書それぞれの判定・根拠・提言が一致する照合記録を確認。再分析なし。',
        '専用キーが有効一覧に残らない照合記録と、合成環境での権限喪失、旧キー拒否、監査の秘匿を確認。'],
    157: [
        '長い現行版のMarkdownと原文をページ全体で表示。折返しとGitの3文書画面を確認。',
        '現行版、発議履歴の順にタブを操作。履歴0・1・複数件、再起動後の保持を確認。',
        '意思決定から履歴へ移動し、同名見出しと段落、承認後の旧版指定・直接リンクを照合。',
        'PM・PO、権限失効、Git連携の書込み制限、差し替え、再審査、統合・障害復旧を検証。',
        '日英、明暗、1280px・360px、キーボード、動き低減と従来の審議導線を確認。'],
    158: [
        '履歴から開くMarkdownでフローチャート、ER図、最小例の描画を確認。',
        '画像はBlobに限定。隔離と外部画像の遮断を維持し、通常文書の表示を確認。',
        '記法エラーと画像読込失敗から原文を読め、後続の正常な図が描画される。',
        '再描画、成功、失敗、画面離脱で生成URLを解放。表示回復と拡大も確認。',
        '狭幅・日英と文書回帰、配布版1.0.20の承認済み原文3図・360px暗色の照合記録を確認。'],
    159: [
        'API例等の技術記述を含む3文書のプレビューと公開本文を照合。',
        'コード内の実値・認証情報・連絡先・内部参照を拒否し、従来の公開版と通常投稿の検査を保持。',
        '拒否理由422、再選択と再試行、古い設定409での再取得を確認。エラー時は未公開。',
        '管理者限定、古い版・他案件の確認を拒否。憲章と他の文書の公開設定を分離。',
        '日英・明暗・狭幅の管理画面と匿名表示、直接リンクと公開停止後の回帰を確認。'],
    160: [
        '公開2章、課題本文、コメントと管理画面の事前確認で描画。通常コードを維持し本番相当のCSPでも確認。',
        '隔離プレビューの通信0件、図内操作・外部通信の遮断、変更された描画処理の拒否を確認。',
        '不正な図では原文を維持し、同じ画面の正常な図は独立して描画。',
        '画面切替、公開停止・再取得時に古い図を破棄。復旧後に再描画。',
        '1360px・320px、日英、テーマ切替、拡大・原文とキー操作、文書の公開・取り下げ回帰を確認。']
}
