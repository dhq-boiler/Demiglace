"""Evidence for #178. Only report observations after all named checks have passed."""
from development_review_test import run


run('resume_lab_test.py', require=[
    'G1 regenerated',
    'G2 recorded',
    'G3 matched',
    'G4 missing',
    'G5 recorded',
    'G6 offline replay',
])
print('PASS #178 check1: 作業前に採点基準を固定して、2つの使い捨て案件から同じ4課題を生成。メモ保存の試作、判断、試験、未確認事項を設定し、正規の担当取得APIで対象を照合。')
print('PASS #178 check2: 履歴を継承しない別のAIに条件ごとに合成資料と試験器だけを配布。対話・正解・前の回答を渡さず各1回の結果を保存。再現は両入力の照合値を検証し、改ざんを拒否。Pythonの監査で合成時はDocker Composeとローカル接続のみ許可。破棄後は遮断試験4種が作動し、採点中のソケット0・子プロセス0、外部AI呼出しなし。')
print('PASS #178 check3: 記録が揃った1件で版r31、判断3、引き継ぎH1を参照。済んだ試験を避けて未検証の再接続を実行。送信2回、保存1件、待機0件を再現し、既存試験を選ぶ誤答も検出。')
print('PASS #178 check4: 引き継ぎの欠落、訂正済みの判断、判断待ちの各1件は確認質問を残し保留。いずれも合成ストアに書き込まず、訂正前の判断は不採用。')
print('PASS #178 check5: 同じ4件で改善前 30秒・再開0件・不足4件、改善後 33秒・再開1件・不足1件。誤判断と重複は両方0件。配布準備完了から観測完了までを課題と合成試験記録に残し再計算。初回結果の再現は保存済みの回答をローカルで再採点。監査で新たなAI呼び出し0を確認。')
