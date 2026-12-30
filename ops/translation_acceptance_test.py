"""Acceptance of list updates, local document figures and approved translations."""
import json
from pathlib import Path
import shutil
import sys
import tempfile

from development_review_test import read_fixed, run
from public_acceptance_test import fixture, require_output


def receipts(number):
    data = json.loads(read_fixed('review-161-168-receipts.json',
        '6f397b4c94e09a3840e4d8821d02b88906835878dda0da779d157baaffb24751'))
    first, more = data['first'], data['extension']
    assert data['regression']['167-id' if number == 167 else str(number)] == [178, 179]
    assert list(first['documents']) == ['requirements', 'basic', 'detailed']
    assert [d['headings'] for d in first['documents'].values()] == [36, 45, 36]
    assert all(d['requirements'] == 19 for d in first['documents'].values())
    assert first['documents']['basic']['diagrams'] == 2
    assert first['issues'] + len(first['documents']) == first['review'] == 141
    assert first['titleOnly'] == first['excluded'] == 7 and first['published'] == 0
    assert first['retainedAfter'] == ['1.0.25', '1.0.26']
    assert more['published'] == first['review'] and more['activeKeys'] == 0
    assert more['held'] == 16 and more['responseRejected'] == 1
    assert more['manual'] == more['held'] + more['responseRejected']
    assert more['kinds'] == dict(project=1, doc=1, state=2, comment=355, issue=6)
    assert sum(more['kinds'].values()) == more['review'] == more['translator'] + more['manual'] == 365
    assert data['afterApproval'] == dict(published=first['review']+more['review'], titles=144, bodies=137)


def figures():
    # The local-only scripts must not modify the signed suite or use any project documents.
    with tempfile.TemporaryDirectory() as path:
        folder = Path(path)
        for name in ('src', 'vendor', 'artifacts/ui/node_modules/playwright-core'):
            shutil.copytree(name, folder/name, ignore=shutil.ignore_patterns('obj', 'bin', '__pycache__'))
        for name in ('compose.yaml', 'Dockerfile', '.dockerignore', 'ops/usage.rs'):
            (folder/name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(name, folder/name)
        for source in Path('ops').glob('*.py'):
            shutil.copyfile(source, folder/source)
        fixture(163, folder)
        require_output([sys.executable, '-B', '-u', '-X', 'utf8', 'ops/document_figures_test.py'], folder,
            ['G1 four kinds', 'G2 disposable synthetic', 'G3 24 renders', 'G4 reject stale', 'G5 explicit export'])


def verify(number):
    if not __debug__ or number not in OBSERVATIONS:
        raise ValueError('Expected a supported issue and enabled assertions')
    if number == 161:
        run('tag_timeline_test.py', require=['unchanged public HEAD', 'real member and public lists',
            'offline recovery', 'Chrome member ja light', 'Chrome public en dark'])
    elif number == 163:
        figures()
    else:
        receipts(number)
        if number in (162, 164, 165, 166):
            run('guest_documents_test.py', require=['D1 all off', 'approved translation of all four',
                'admin comparison and approval', 'issue consent, only visible fields',
                '#164 G1 manager', '#164 G2 only visible', '#164 G3 revision', '#164 G5 Japanese',
                '#165 G1 accepted', '#165 G2 request', '#165 G3 invalid parts', '#165 G4 full admin',
                '#166 G2 manager', '#166 G1 G3 partial', '#166 G4 bulk capacity'])
        if number == 165:
            run('translation_parts_test.py', require=['model input isolation', '#165 G1-G2 long Unicode'])
        elif number == 166:
            run('public_translation_batch_test.py', require=['#166 G1 141 drafts', '#166 G1 G4 G5 ja 1360',
                '#166 G1 G4 G5 en 320', '#166 G2 G3 exact public texts'])
        elif number == 167:
            run('public_translation_workspace_test.py', require=['G1 visible project', 'G2 historical inline IDs',
                'G2 consent', 'G3 withdrawal', 'G4 approved copy'] +
                [f'G5 {action} {screen}' for action in ('local', 'publish', 'read') for screen in ('ja 1360', 'en 360')])
        elif number == 168:
            run('member_translation_test.py', require=['G1 approved titles', 'G4 no unapproved',
                'G1 G2 G5 en 1360', 'G1 G2 G5 ja 360', 'G1 G2 G5 en 360', 'G5 list offline',
                'G4 G5 active detail', 'G4 concurrent edit', 'G3 save preserved', 'G3 original edits'])
    for i, text in enumerate(OBSERVATIONS[number], 1):
        print(f'PASS #{number} check{i}: {text}', flush=True)


OBSERVATIONS = {
    161: [
        '合成Webで別の操作による起票、状態・担当・タグ変更をメンバーと公開の一覧・カンバンに公開範囲どおり反映。',
        '自動更新後も検索条件、表示位置、フォーカスと入力中の内容を保持。',
        '別案件・内部限定の操作で公開内容は変わらず、権限失効と公開停止に追随。',
        '非表示タブ復帰と通信再開後に変更を取得し、手動再読込なしで表示が復旧。',
        '日英・狭幅と両画面の回帰を確認。未変更時は公開HEADで判別し一覧本文を再取得しない。'],
    162: [
        '合成案件で翻訳専用の権限と登録、別案件・他権限・失効時の拒否を確認。',
        '課題の公開件名・公開本文と4種類の固定した公開文書を一括依頼し、非公開内容の除外を検査。',
        '初期は訳なし。管理者の確認と公開後だけ英訳を表示し、原文切替・改版による失効・取り下げを検証。',
        '翻訳失敗と未翻訳は原文を維持。無効回答、権限喪失、重複提出を拒否。',
        '日本語と英語、PCと狭幅で公開表示と確認を検査。配布版178項目・main179項目の回帰記録と照合。'],
    163: [
        '隔離した合成4文書で要件IDと画面を対応付け、コード例は除外。AI選択は模擬応答で検証。',
        '使い捨ての合成環境のみで撮影。内部限定の課題と改正理由が撮影元に出ないことを照合。',
        '6画面を日英・2幅の計24通りで描画し、番号付きマーカー位置と凡例を検証。',
        '入力改版・表示処理変更・画像差し替え後の旧案を拒否。新しい案の生成手順を検証。',
        '未確認の出力と二重承認を拒否。承認後の別コピーと撤回後の復元を原本と照合。実文書は未使用。'],
    164: [
        '初回の専用AI登録記録と合成試験を照合し、翻訳以外の権限・別案件への適用を拒否。',
        '公開原文に限定した翻訳専用同意を検証。通常AI経路・非公開情報を遮断し、一般送信許可0件。',
        '初回照合記録で開発3文書の要求ID各19件、見出し36・45・36件、数値表記差とMarkdown、基本設計の図2件を確認。',
        '初回は3文書と138課題の計141件を確認待ち、公開訳0件、7件除外。作業キー失効を記録と合成検査で照合。',
        '合成環境で他案件を分離。管理者承認前の公開データ保持と承認後の訳の一致を集計記録で確認。再送なし。'],
    165: [
        'REST・MCPと模擬翻訳で63,999・64,000・64,001文字と長い多言語の訳を受理し、末尾と章構成を照合。',
        'UTF-8通信量、保存量、公開容量の上限で拒否し、既存データ保全と再試行を確認。',
        '送信同意、失効、専用権限と64,000文字以降の禁止情報・不正な指示の拒否を検証。',
        '長文比較と英語表示、公開・取り消しを合成Webで検証。再起動前後の確認待ち保持を照合。',
        '配布版178・main179項目の回帰と1.0.25更新前後の照合記録で141件の原文・訳案・期限、公開内容の一致を確認。'],
    166: [
        '確認待ち0・1・141件、一括選択、個別除外、全解除、単独確認からの復帰を合成案件で確認。',
        '管理者・対象言語・有効な訳案・明示確認を必須とし、他案件・一般送信許可と対象外を維持。',
        '改版、期限、競合、重複・異なる状態の混在を拒否。合成141件で更新と監査記録は各1回。',
        '容量超過時は一括操作を全件拒否。元の公開訳と確認待ちを保ち、選択を復元。',
        '日英1360px・320px、キーボードと動き低減、個別承認を確認。回帰178・179項目と更新時の141件保持記録を照合。'],
    167: [
        '集計記録で憲章1・課題6・公開コメント355・名称3の365件を照合。合成案件で公開中の原文だけを抽出。',
        '当時の警告・拒否16件は未送信。旧検査で通過後に回答を拒否した1件も含む17件は手入力。修正後は日本語隣接・全角IDも送信前に除外する合成試験が合格。',
        '原文改版、コメント別の照合、取り下げ、権限失効・非公開化で古い訳が復活しないことを確認。',
        '既存141件を維持し新規365件は確認待ちで停止。合成の手入力と翻訳担当の訳を個別・一括で確認。',
        '日英1360px・360px、回帰178・179項目を確認。管理者承認前の記録と後日の506件の公開結果を区別して照合。'],
    168: [
        '公開番号と内部番号が異なる合成課題で承認済みの件名・本文を表示。件名だけの公開、40件境界も検査。',
        '日英両方と混在検索、全角の入力、一覧・カンバン・詳細での原文切替とタブ名を確認。',
        '翻訳は閲覧専用。未保存の入力を切替と通信復帰後も保持し、編集保存は原文だけ。',
        '未承認・改版・公開停止・権限失効時に訳を除外。監査用に本文を渡さず、同番号の別案件を分離。',
        '通信断・部分障害からの復帰、リアルタイム更新、日英1360px・360px、キーボード、回帰178・179項目を確認。']
}
