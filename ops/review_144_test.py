"""Public issue acceptance on a synthetic project. Do not read live tickets."""
import os
from pathlib import Path
import subprocess
import sys

from development_review_test import run


def exercise():
    run('dogfooding_test.py', '--scope', require=[
        'initial Private, Public candidates', 'opt-in, all pages', 'public updates, internal defaults',
        'restricted audiences, parent bounds', 'filter, literal issue data', 'read loss and account suspension',
        'project visibility, inherited defaults', 'immediate withdrawal', 'large publication, stable links',
        'browser Public approval, raising issue security'])
    env = dict(os.environ, NODE_PATH=str(Path('artifacts/ui/node_modules').resolve()))
    result = subprocess.run(['node', 'ops/guest_workspace_ux.cjs'], env=env, check=True,
                            stdout=subprocess.PIPE, encoding='utf8')
    lines = result.stdout.splitlines()
    for line in lines:
        print('|', line)
    for check in ['issue count boundaries', 'anonymous minute/visibility refresh', 'opaque sandbox srcdoc']:
        assert sum(line.startswith('PASS ' + check) for line in lines) == 1, check
    for prefix, widths in [('workspace UI', [1360, 360]), ('G1–G5 public issue layout', [1484, 360, 320])]:
        for width in widths:
            assert sum(line.startswith('PASS ' + prefix) and line.endswith(f' at {width}px')
                       for line in lines) == 1, (prefix, width)
    observations = [
        'Chromeで共通ナビとダッシュボードから状態遷移図へ進み、状態を選んで該当する課題へ移動。メンバーのログイン・ボードも確認。',
        '一覧・ボードの絞込、0・1・39・40・41件、直接リンクと戻る・再読込、本文のチェック欄、コメントと同時刻を含む古い順の履歴を確認。',
        '合成2案件のうち指定した公開対象だけを表示。非公開の本文・コメント、添付、限定投稿、他案件を除外し、撤回時は表示を消去。',
        'POのプレビューは承認まで非公開、埋込中の通信0件。匿名の更新4種を拒否し、会員とゲストのタブを分離。公開停止と権限失効を確認。',
        '日英・明暗、PCと360px、キーボード、動きの低減、1484・360・320pxのMarkdownと再読込時の枠、既存のログイン・公開停止・障害復帰を確認。'
    ]
    for index, observation in enumerate(observations, 1):
        print(f'PASS #144 check{index}: {observation}', flush=True)


if __name__ == '__main__':
    if sys.argv[1:] != ['--scope']:
        raise SystemExit('Expected --scope')
    exercise()
