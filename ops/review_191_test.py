"""Evidence for #191. Only report observations after all named checks have passed."""
from development_review_test import run


run('demo_test.py', require=[
    'G1 isolated one-command',
    'G1 step-by-step',
    'G2 one synthetic',
    'G2 prior evidence',
    'G3 separate developer',
    'G4 pause and resume',
    'G4 reset removed',
    'G5 missing 1360',
    'G5 missing 360',
    'G5 ready 1360',
    'G5 ready 360',
])
print('PASS #191 check1: 専用の保存領域とローカルHTTPS接続で日本語版を単一操作で起動。英語版は段階実行で起票、実装報告、別アカウントによる検証を確認。')
print('PASS #191 check2: 架空の保存処理の3要件を照合。初回2件充足・再接続未確認で完了を拒否。理由付きの差し戻し後、初回の根拠を保ったまま3件充足。人が理由を入力するまでレビュー待ち。')
print('PASS #191 check3: WebとDBは内部ネットワーク。専用の実装者と検証者を分離し、無効な認証・権限外の差し戻しと編集を拒否。合成処理とMCPの通常の権限を使用し、実契約や実機を利用しない。')
print('PASS #191 check4: 停止後は同じ課題と検証結果から再開し、繰り返しコマンドで依頼が増えないこと、所有ラベル不一致時は初期化を拒否し、専用環境だけを消去できることを確認。復旧手順は日英ガイドに記載。')
print('PASS #191 check5: 初回と再開の所要時間を別々に実測しログに記録。日本語1360px・英語360pxのChromeで明暗と動き低減、キーボードでの根拠の開閉、差し戻しと判断を確認。')
