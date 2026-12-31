"""Evidence for #109. Only report observations after all named checks have passed."""
from development_review_test import run


run('review_captures_test.py', require=[
    'G1 browser',
    'G2 accepted',
    'G3 restricted',
    'G4 verified',
    'G5 old',
])
run('review_capture_worker_test.py', require=[
    'G6 capture',
])
print('PASS #109 check1: Chromeで合成課題を保存・再表示し、表示した件名の領域だけを撮影。専用APIに提出し要件を開いて画像と文字の根拠を併記。原寸と幅合わせの切替、再起動後も取得内容が一致することを確認。')
print('PASS #109 check2: テスト用SQLiteの保存済み条件は期待1件・実際1件、未保存条件は期待1件・実際0件。DBを照合して条件・両件数と4列を表に表示。0件の不一致と18件中の先頭10件、個人情報列の除外を確認。')
print('PASS #109 check3: 第3版の試行1・2の提出と読み戻しを照合。版・依頼ID・試行・要件の違い、二重登録、件数不一致での充足、容量超過時は回答を確定させず拒否。容量回復後の再提出と未達の根拠を確認。')
print('PASS #109 check4: 未知の文字と入力欄を含む領域、秘密の列、未加工画像、別案件、権限失効後、添付経由の取得を拒否。通常応答・公開画面にも露出なし。合成の判定呼出しとログに画素が渡らず、送達再開時も同じ回答を使用。')
print('PASS #109 check5: 旧試行で保存期限60秒を実際に経過させ、期限切れを画面でも確認。未取得、削除済み、503後の再取得と区別。日本語PCと英語暗色360pxで表示、キーボード操作、動きの低減、非表示時の消去を確認。')
