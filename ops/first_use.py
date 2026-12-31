"""Local first-use exercise. The facilitator controls setup, recording and cleanup."""
import argparse
import csv
import io
import subprocess
import sys
import tempfile

from demo import DemoError, ReviewSample, Sandbox, require
import first_use_report as report


class Inventory(ReviewSample):
    profile = 'first-use-v1'
    project_name = 'Inventory · Local study'
    builder = 'inventory-builder'
    reviewer = 'inventory-check'
    checks = {
        'ja': ['列は商品番号、商品名、在庫数の順にする。',
               '商品名にカンマが含まれていても1つのセルに収める。',
               '販売を終了した商品は出力しない。'],
        'en': ['Export the product number, name and stock count in that order.',
               'Keep a product name containing a comma in one cell.',
               'Exclude discontinued products.'],
    }

    def content(self, lang):
        if lang == 'ja':
            return '在庫CSVに販売終了品が混ざる', '店舗の在庫一覧を表計算ソフトに取り込みたい。出力例を確認する。'
        return 'Inventory CSV includes discontinued products', 'A shop imports its inventory into a spreadsheet.'

    def progress_text(self, follow_up):
        return ('CSV作成時に販売終了品を除くよう修正しました。' if self.lang == 'ja'
                else 'Updated the CSV export to filter out discontinued products.')

    def verify(self, follow_up):
        require(not follow_up, 'This study ends at the first decision')
        products = [('A1', 'Pen', 3, True), ('B2', 'Bag', 5, False), ('C3', 'Book', 0, True)]
        sheet = io.StringIO(newline='')
        csv.writer(sheet).writerows(p[:3] for p in products if p[3])
        rows = list(csv.reader(io.StringIO(sheet.getvalue())))
        require(rows == [['A1', 'Pen', '3'], ['C3', 'Book', '0']], 'Unexpected inventory data')
        require(not any(',' in p[1] for p in products), 'Unexpected name in fixture')
        if self.lang == 'ja':
            return [('pass', '読込結果の先頭行は A1 / Pen / 3 の3列。'),
                    ('inconclusive', '商品名は Pen、Bag、Book。カンマを含む商品名は試験していない。'),
                    ('pass', '販売中の A1、C3 が残り、販売終了の B2 は0件。')], '合成データ3件でCSVを作成し、出力を読み取りました。'
        return [('pass', 'First row read back as three cells: A1 / Pen / 3.'),
                ('inconclusive', 'The names Pen, Bag and Book contain no comma. No such name was tested.'),
                ('pass', 'A1 and C3 were present. Discontinued item B2 was absent.')], 'Parsed an export of three sample products.'

    def prepare(self, slot):
        self.info['decider'] = self.box.compose('exec', '-T', 'web', 'dotnet', 'Demiglace.dll',
                                                'user', 'create', 'decider')
        revision = self.api('/members')['revision']
        self.api('/members/decider', dict(roles=['approve'], revision=revision, sensitive=[]),
                 method='PUT', status=204)
        self.api('/accept?revision=' + str(revision + 1), method='POST', who='decider', status=204)
        require(self.advance() == 'missing', 'Expected a pending decision')
        status = self.api(self.path + '/rechecks', who='decider')
        require(not status.get('sampleStep') and status['state'] == 'answered' and status['total'] == 1,
                'Unexpected exercise state')
        self.info['slot'] = slot
        self.box.save(self.info)


def start(box, lang, observe, folder):
    require(not box.owned(), '前回の環境が残っています。新しい参加者に渡す前に記録または破棄してください。')
    slot = len(report.read_rows(folder)) + 1 if observe else 0
    require(slot <= report.LIMIT, '実測は上限の5人に達しています。')
    require(not box.up(), 'Unexpected existing project')
    exercise = Inventory(box, lang)
    exercise.prepare(slot)
    print('初回導入の観察' if observe else 'リハーサル（保存なし）')
    print(exercise.link)
    print('HTTPS SHA-256', box.fingerprint)
    if sys.stdout.isatty():
        print('証明書を照合後、使い捨てブラウザーでログインしてください。')
        print('decider', exercise.info['decider'])
    else:
        print('キーは対話端末にだけ表示します。')
    print('観察票を開く　python ops/first_use.py record --confirm study')
    print('記録せず破棄　python ops/first_use.py discard --confirm study')


def record(box, folder, read):
    require(box.owned(), '観察用環境がありません。')
    try:
        if read('本人の参加・記録同意あり、実データ混入なしの場合だけ 1。その他は破棄 > ') != '1':
            print('保存しませんでした。')
            return
        info = box.saved()
        require(info and info.get('box') == box.name and type(info.get('slot')) is int,
                '観察の開始情報がありません。')
        slot = info['slot']
    finally:
        # A withdrawal or an interrupted interview must not leave a participant's input for the next person.
        box.stop(reset=True)
        print('この観察専用の環境を削除しました。')
    row = report.ask(read)
    if slot == 0:
        print(report.summary([row], rehearsal=True))
    elif read('観察済みの初見参加者1人分を匿名で保存する場合だけ 1 > ') == '1':
        report.save(row, slot, folder)
        print(report.summary(report.read_rows(folder)))
    else:
        print('保存しませんでした。')


def main():
    parser = argparse.ArgumentParser(description='初回導入の観察 · Local first-use study')
    actions = parser.add_subparsers(dest='action', required=True)
    cmd = actions.add_parser('start', help='既定では記録を残さないリハーサル')
    cmd.add_argument('--observe', action='store_true', help='同意のある初見の参加者を観察する場合だけ指定')
    cmd.add_argument('--lang', choices=['ja', 'en'], default='ja')
    for name, detail in (('record', '環境を削除して匿名の観察票を開く'),
                         ('discard', '記録せずに観察用環境を削除')):
        sub = actions.add_parser(name, help=detail, description=detail)
        sub.add_argument('--confirm', choices=['study'], required=True,
                         help='観察専用のコンテナと保存領域を削除します。保存済みの観察票は残ります。')
    actions.add_parser('report', help='匿名の実測だけを集計')
    actions.add_parser('rehearse', help='合成記録で集計を確認（ファイル出力なし）')
    args = parser.parse_args()
    if args.action == 'report':
        print(report.summary(report.read_rows()))
    elif args.action == 'rehearse':
        print(report.rehearsal())
    else:
        if args.action == 'start':
            require(sys.stdout.isatty(), 'キーを出力できる対話端末で起動してください。')
        with tempfile.TemporaryDirectory() as tmp:
            box = Sandbox(tmp, study=True)
            if args.action == 'start':
                start(box, args.lang, args.observe, report.DIRECTORY)
            elif args.action == 'discard':
                box.stop(reset=True)
                print('観察用環境を破棄しました。')
            else:
                require(sys.stdin.isatty() and sys.stdout.isatty(), '記録には対話端末を使用してください。')
                record(box, report.DIRECTORY, input)


if __name__ == '__main__':
    try:
        main()
    except (KeyboardInterrupt, EOFError, DemoError, OSError, ValueError, subprocess.SubprocessError, KeyError,
            StopIteration, TypeError) as error:
        print(str(error) if isinstance(error, DemoError) else '観察を中断しました。', file=sys.stderr)
        print('記録状況と環境の破棄は docs/first-use.md で確認してください。', file=sys.stderr)
        sys.exit(1)
