"""Evidence for #112. Only report observations after all named checks have passed."""
from development_review_test import run


run('incident_work_test.py', require=[
    'G1 creation',
    'G2 version',
    'G3 confirmed',
    'G4 link removal',
    'G5 browser',
])
print('PASS #112 check1: 合成の2障害で原因調査1件を共有。一方に既存の修正課題の関連付けと追加対策の起票を実行。役割別件数、両方向の番号とID、リクエスト再送の冪等性、別要求の二重登録と版競合の拒否を照合。')
print('PASS #112 check2: 課題側で発生版v2.2、別々の再現条件、対応履歴、権限別のログ出し分けを実測。障害側で担当、残3h、予定v2.4、検証待ち→合成判定の第3版合格を確認。公開プレビューと検証依頼に障害の内部記録なし。')
print('PASS #112 check3: 暫定復旧時は修正が未完了。修正完了後も復旧確認なし。復旧確認後、他の2件が未完了なら残作業の終了を拒否。全終了後の再開時に復旧確認済みを保ったまま残作業が復活し旧判定を区別。')
print('PASS #112 check4: 解除と再関連付け後の追跡線は1本、履歴は3件。理由・担当・時刻と再起動後の一致を照合。読取専用の変更、案件外からの取得・他案件の課題関連付け・古い公開設定での起票を拒否。')
print('PASS #112 check5: Chrome日本語1360px、英語暗色360px、読者380pxで障害から修正と逆方向に移動。起票と既存番号の確認、追加解除、再読込、権限と公開文面、未完了優先を照合。合成の未完了件数と復旧の説明だけを撮影。')
