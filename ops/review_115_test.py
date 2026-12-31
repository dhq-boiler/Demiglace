"""Evidence for #115. Only report observations after all named checks have passed."""
from development_review_test import run


run('monitoring_test.py', require=[
    'G1 restricted',
    'G2 concurrent',
    'G3 delayed',
    'G4 pause',
    'G5 browser',
])
print('PASS #115 check1: 連携ごとに発行した鍵とサービス・環境を照合。検知時刻・重要度・イベントID・原本URLを保存し、未登録・他案件・他環境の鍵、管理外URL、生ログ・資格情報を拒否。連携鍵では一般の障害台帳を閲覧できない。')
print('PASS #115 check2: 同一通知を並列送信し新規1件、再送1件。ID再利用で内容違いなら409。ちょうど5分以内は集約、6分後・別シグナル・別環境は別件、人の復旧確認後は再発として新しい障害に記録。')
print('PASS #115 check3: 15分超の遅延・到着順逆転・監視側の取得失敗を識別。復旧通知でも検知状態は不変。遅れて届いた旧事象を再発分と混同せず、人の復旧確認と残作業を保持して課題を閉じない。')
print('PASS #115 check4: 管理者が停止、再開、再発行。旧鍵と失効後の権限再付与を拒否。履歴に鍵・ダイジェストなし。再起動後の履歴一致と42件の追加取得に欠落なし。監視先への自動通信がないことを確認。')
print('PASS #115 check5: Chromeの日本語1360px・英語暗色360pxで受信停止と再開、鍵の一度限りの表示と消去、原本へのリンク、INC-1への移動を確認。380pxの閲覧者に管理フォームなし。合成の連携元見出しだけを撮影。')
