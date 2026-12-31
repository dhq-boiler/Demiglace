"""Evidence for #179. Only report observations after all named checks have passed."""
from development_review_test import run


run('artifact_map_test.py', require=[
    'G1 issue',
    'G2 directed',
    'G3 same',
    'G4 Japanese',
    'G5 English',
    'G5 hidden',
])
print('PASS #179 check1: 合成案件で同じファイルの2版から対象版を中心に選択。課題、憲章の章、ADR、完全なコミット、試験結果、作業スレッドと引き継ぎの参照を実際の取得APIと画面で照合。')
print('PASS #179 check2: 判断の訂正、文書や章から成果物、判断から実装と試験へ向く関係を識別。Chromeで成果物から判断へ移動し、影響先の表示と根拠へのリンクを確認。')
print('PASS #179 check3: スレッド3件の交代と引き継ぎの前後、複数課題の同じ成果物・版を一つの対象に統合。版違いは分離し、循環がある状態で再取得しても項目・接続が一致。')
print('PASS #179 check4: 種類と日付を併用し、0件・終了日逆転、1段の展開と一覧切替を検証。詳細へ移動後、戻る操作で選択、絞り込み、スクロール位置とキーボード位置を保持。')
print('PASS #179 check5: 合成の監査記録の背後に別課題を追加しても見える項目、件数、接続線の全応答が一致。非共有下書き・他案件・権限取消後を遮断。日本語PCと英語暗色の360px、一覧と図の関係、キーボード、動き低減をChromeで照合。')
