"""Small real-site acceptance using the production browser, adapter and engine.

Requires manual login. Creates a new XLSX test copy; never edits the input XLS.
No authentication state is saved. Run only when real-site acceptance is intended.
"""
import argparse
import json
from pathlib import Path
import sys
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    import openpyxl
    from creator_fill.browser import BrowserSession
    from creator_fill.excel import ExcelFile
    from creator_fill.adapter import BuyinAdapter
    from creator_fill.engine import Engine
    from creator_fill.gui import export_collected
    from creator_fill.store import Store
    parser = argparse.ArgumentParser()
    parser.add_argument('source')
    parser.add_argument('--rows', type=int, nargs='+', default=[1539])
    args = parser.parse_args()
    if not 1 <= len(args.rows) <= 3:
        parser.error('Use 1 to 3 records for acceptance')
    original = ExcelFile(args.source)
    rows = original.values('Sheet1')
    output = ROOT / 'data' / ('acceptance-' + datetime.now().strftime('%Y%m%d-%H%M%S'))
    output.mkdir(parents=True, exist_ok=False)
    test_file = output / '真实小样本.xlsx'
    book = openpyxl.Workbook()
    book.active.title = '验收'
    book.active.append(['达人昵称', '平台账号ID', '近30天播放量中位数(RPA)',
                        '平均件单价（RPA）', '近30天直播场数', '近30天带货视频数'])
    for number in args.rows:
        row = rows[number - 1]
        book.active.append([row[8], str(row[9])])
    book.save(test_file)
    store = Store(output / '验收.sqlite')
    session = BrowserSession(channel='chrome')
    try:
        session.open()
        print('请在新开的独立Chrome窗口手动登录、选择店铺并进入达人广场。完成后输入 run。', flush=True)
        if input().strip() != 'run':
            return 1
        config = {'sheet': '验收', 'header': 1, 'start': 2, 'name_column': 1,
                  'douyin_id': 2, 'creator_id': None, 'interval': 8, 'retries': 2,
                  'mapping': {'3': 'play_median_30d', '4': 'item_price',
                              '5': 'lives_30d', '6': 'commerce_videos_30d'}}
        engine = Engine(ExcelFile(test_file), config, store, BuyinAdapter(session.context),
                        lambda message: print(message, flush=True))
        # Manual interruptions should end this bounded acceptance rather than wait forever.
        engine.pause = engine.stop
        engine.run()
        exported = export_collected(engine.excel, store, engine.key)
        summary = {'stats': store.stats(engine.key), 'source_rows': args.rows,
                   'output': str(exported[0]) if exported else None,
                   'cells': exported[1] if exported else 0,
                   'source_unchanged': ExcelFile(args.source).sha == original.sha}
        (output / '验收结果.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(summary, ensure_ascii=False), flush=True)
        return 0 if summary['cells'] and summary['source_unchanged'] else 1
    finally:
        session.close()
        store.close()


if __name__ == '__main__':
    raise SystemExit(main())
