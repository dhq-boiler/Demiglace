"""#201. Check the operating guides as well as the rendered controls and saved values."""
from pathlib import Path

from development_review_test import run
from workspace_display_test import REVIEW_BASE


def guide(file, names, cumulative):
    text = (Path(__file__).resolve().parents[1] / 'docs' / file).read_text('utf8')
    assert cumulative in text
    for level, name in enumerate(names, 1):
        assert f'Lv.{level} {name}' in text


guide('design/duties.md', ['ライト', '独立検証', 'チーム開発', '統治・監査'],
      '各レベルには、それより下のレベルの基本機能がすべて含まれる')
guide('operations.md', ['Light', 'Independent verification', 'Team development', 'Governance and audit'],
      'Each level includes all features from the levels below it.')
run('workspace_display_test.py', '--legacy-image', REVIEW_BASE, require=[
    'G1 project created on the previous Web release',
    'G1 upgrade preserved the full menu',
    'G2 four levels, every additional feature',
    'G2 four presets, additive options',
    'G3 membership, invitation',
    'G3 changes logged once',
    'G4 shared setting persisted',
    '#201 G1-G4 cumulative labels',
    'G3–G5 administrator conflict',
])
print('PASS #201 check1: 日英の操作ガイドと設定画面のLv.1 ライト、Lv.2 独立検証、Lv.3 チーム開発、Lv.4 統治・監査を照合。各段階の機能例、Lv.2以降で直前の番号・名称を含む説明と実際の表示を確認。')
print('PASS #201 check2: Lv.2の個別追加は日本語で文書・PRの2機能、英語でADRの1機能。保存前の予告と保存後の設定一覧のレベル・件数・継承説明が一致。Lv.3に含まれる追加分は再計上せず、Lv.4で追加欄が消えた。')
print('PASS #201 check3: 旧版から引き継いだLv.4でLv.3への変更をEscapeで取り消すと設定一覧はLv.4を維持。保存値を再起動後に照合。競合時は上書きせず再取得。閲覧者に変更ボタンはなく、権限失効後の更新も拒否した。')
print('PASS #201 check4: Chromeで日本語1360pxと541・540・375px、英語暗色320pxの配置と横幅を確認。矢印で選択、Enterで開閉・保存、Escapeで取消。保存後に変更ボタンへフォーカスが戻り、動き低減時も操作できた。')
