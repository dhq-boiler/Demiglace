"""#200. Require API, upgrade and browser evidence from the same disposable projects."""
from development_review_test import run
from workspace_display_test import REVIEW_BASE


run('workspace_display_test.py', '--legacy-image', REVIEW_BASE, require=[
    'G1 project created on the previous Web release',
    'G1 new projects default to light',
    'G1 upgrade preserved the full menu',
    'G2 four levels, every additional feature',
    'G2 four presets, additive options',
    'G3 membership, invitation',
    'G3 owner and reader review conditions',
    'G3 changes logged once',
    'G1 G3 G4 light, pending decision',
    'G3 detail, preserved edits',
    'G4 shared setting persisted',
    'G5 temporary expansion',
    'G3–G5 administrator conflict',
])
print('PASS #200 check1: 旧Webで作った合成案件を更新し、再起動後も全表示で憲章・ADR・PR・端末を確認。新規2案件はLv.1で開始。課題・AI連携・通知・設定を表示し、PRやクラウドは折りたたまれた。')
print('PASS #200 check2: 4段階と個別に足せる全12機能の組合せをAPIと照合。検索から設定を開き、独立検証で文書・PRを追加、チーム開発で運用、統治・監査でクラウドを確認。全表示からライトへ直接戻せた。')
print('PASS #200 check3: 全4段階で管理者の審査依頼可・閲覧者の依頼不可と審査条件、課題と状態遷移図が不変。管理権失効後は403。ライトでも通知・判断待ち1件から発議を開き、直リンク・再読込と審査ボタンを確認。')
print('PASS #200 check4: 追加した文書は再起動後も同じ案件の閲覧者に反映し、別案件はライトのまま。閲覧者は一時展開しても権限外機能を使えず、ログアウト・再ログインで一時展開だけが解除された。')
print('PASS #200 check5: Chromeで日本語PC明色と英語320px暗色、動き低減時のアニメーション停止、Enter・矢印・Escapeを確認。一時展開で編集中の件名を保持。競合時の再取得、狭幅メニューの移動・開閉も成功。')
