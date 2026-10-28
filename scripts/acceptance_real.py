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
    from creator_fill.browser import HumanRequired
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
    session = BrowserSession(channel='chrome')
    store = None
    config = {'sheet': '验收', 'header': 1, 'start': 2, 'name_column': 1,
              'douyin_id': 2, 'creator_id': None, 'interval': 8, 'retries': 2,
              'mapping': {'3': 'play_median_30d', '4': 'item_price',
                          '5': 'lives_30d', '6': 'commerce_videos_30d'}}
    attempt = 0
    try:
        session.open()
        while True:
            print('窗口保留供连续验收：登录选店后输入 run；输入 quit 关闭（不保存登录会话）。', flush=True)
            if input().strip() != 'run':
                return 0
            # Development-only reload keeps this same authorized in-memory
            # browser session while exercising the latest production modules.
            import importlib
            from creator_fill import matching, readiness, detail, adapter as adapter_module, engine as engine_module
            for module in (matching, readiness, detail, adapter_module, engine_module):
                importlib.reload(module)
            adapter = adapter_module.BuyinAdapter(session.context, lambda message: print(message, flush=True))
            try:
                adapter.page()
            except HumanRequired as error:
                print(str(error) + '；窗口保留，处理完成后再次输入 run。', flush=True)
                continue
            attempt += 1
            store = Store(output / f'验收-{attempt}.sqlite')
            try:
                engine = engine_module.Engine(ExcelFile(test_file), config, store, adapter,
                                lambda message: print(message, flush=True))
                engine.pause = engine.stop
                engine.run()
                exported = export_collected(engine.excel, store, engine.key)
                summary = {'stats': store.stats(engine.key), 'source_rows': args.rows,
                           'output': str(exported[0]) if exported else None,
                           'cells': exported[1] if exported else 0,
                           'source_unchanged': ExcelFile(args.source).sha == original.sha}
                (output / f'验收结果-{attempt}.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
                print(json.dumps(summary, ensure_ascii=False), flush=True)
            finally:
                store.close()
                store = None
    finally:
        session.close()
        if store:
            store.close()


if __name__ == '__main__':
    raise SystemExit(main())
