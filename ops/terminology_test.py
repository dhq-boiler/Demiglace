"""Check maintained UI and report templates, never user content or third-party catalogs."""
import re
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
WEB=ROOT/'src/wwwroot'


def check_terms():
    sources=[*WEB.glob('*.js'),*WEB.glob('*.html'),*ROOT.joinpath('src').glob('*.cs'),
             ROOT/'ops/justice_ai.py',ROOT/'ops/justice_runner.py']
    forbidden=re.compile(r'回帰(?!テスト)|リグレッション|退行テスト|受入(?!れ)|必須試験|試験計画|'
                         r'統合試験|独立試験|自己試験|サーバー|ブラウザー|フォルダー|インターフェース')
    errors=[]
    for path in sources:
        for number,line in enumerate(path.read_text(encoding='utf-8').splitlines(),1):
            if path.name=='ReviewCriteria.cs' and 'line.StartsWith("Docker統合試験 PASS "' in line:
                continue
            if match:=forbidden.search(line):
                errors.append(f'{path.name}:{number} {match[0]}')
    assert not errors,errors
    for filename,phrase in [('comparison.js','回帰テスト用に固定'),('journal.js','回帰テスト結果の判定'),
                            ('journal.js',"'pmo.wait':'PMOが依存先の解決を待機'"),
                            ('journal.js',"'pmo.complete':'PMOによる自動完了'"),
                            ('regressions.js','回帰テスト v'),('legislation.js','受入れ基準'),
                            ('board.js','テスト範囲で充足'),('dashboard.js','必須テスト'),
                            ('trial-budget.js','ネットワークインタフェース')]:
        assert phrase in (WEB/filename).read_text(encoding='utf-8'),filename
    ai=(ROOT/'ops/justice_ai.py').read_text(encoding='utf-8')
    assert 'Docker統合テスト PASS ' in ai and '入力検証の回帰テスト' in ai
    print('PASS IPA vocabulary: interface, audit labels and new review templates')


if __name__=='__main__':
    check_terms()
