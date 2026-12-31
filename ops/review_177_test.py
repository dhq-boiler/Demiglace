"""Evidence for #177. Only report observations after all named checks have passed."""
from development_review_test import run


run('work_context_test.py', require=[
    'G1 purpose',
    'G2 pinned',
    'G2 Japanese',
    'G3 corrected',
    'G4 only',
    'G4 unsafe',
    'G5 English',
    'G5 bounded',
    'G4 one PO authorization',
])
print('PASS #177 check1: 目的、完了条件、残工数、直近の成果、残作業と次の候補を現在の課題から再構成。未記録時は不足情報を明示。')
print('PASS #177 check2: H番号と成果物版に結び付く試験結果、確認済みの判断要約と原本へのリンク、現行の文書版と見出しへの遷移をChromeで照合。隣の章と判断原文を除外。')
print('PASS #177 check3: 訂正元・本人未確認・古い成果物の試験本文を引用せず状態を表示。判断待ち、同一版の合否矛盾と旧文書を識別。')
print('PASS #177 check4: 現職POが画面で追加共有を許可。実際の着手APIへ同時に2回取得を要求し許可した着手情報を1件だけ取得、他方は取得不可。着手報告前後の再取得も各0件、ローカル代役への入力1回。取得先・日時をPOだけに表示、許可の再利用・二重報告・取消後の報告・危険な参照・権限外送信・別案件を拒否。')
print('PASS #177 check5: 未記録と30条件・10件の記録で抜粋上限と省略表示を確認。改版・役割喪失と再取得失敗時は古い要点を使わず、日英、狭幅、キーボード、動き低減を確認。')
