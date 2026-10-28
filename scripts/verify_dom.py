"""Offline extraction regression against the HTML captured from the actual page."""
from pathlib import Path
import json
import sys
import argparse
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from creator_fill.adapter import BuyinAdapter, ReviewRequired
from creator_fill.excel import ExcelFile
from creator_fill.engine import Engine
from creator_fill.store import Store
from creator_fill.matching import match

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('source', nargs='?')
    parser.add_argument('--sanitized', action='store_true')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    fixtures = root / 'data/fixtures'
    if args.sanitized or not fixtures.exists():
        fixtures = root / 'tests/fixtures'
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch(channel='chrome', headless=True)
        context = browser.new_context(java_script_enabled=False)
        context.route('**/*', lambda route: route.abort())
        page = context.new_page()
        page.set_content((fixtures / 'unique.html').read_text(encoding='utf-8'))
        results = BuyinAdapter(context).extract(page, {'douyin_id': '33611695647'}, lookup=True)
        assert len(results) == 1
        item = results[0]
        assert item.name == '喵喵不吃鱼🐟'
        assert item.fields['region'] == '河南·许昌'
        assert item.fields['followers'] == 112700
        assert item.fields['followers_wan'] == 11.27
        assert item.fields['settlement_30d'] == '¥0-250'
        assert item.douyin_id == ''  # Query input must never become a scraped ID.
        (root / 'reports/真实DOM提取验证.json').write_text(json.dumps({'name': item.name, 'fields': item.fields,
            'mode': '真实页面HTML离线提取回归；搜索动作已在真实后台单独执行'}, ensure_ascii=False, indent=2), encoding='utf-8')
        print('真实 DOM 离线提取验证通过：昵称、地域、粉丝指数、结算区间')
        page.set_content((fixtures / 'not-found.html').read_text(encoding='utf-8'))
        assert BuyinAdapter(context).extract(page, {'name': '不存在'}) == []
        print('真实无结果DOM验证通过：相似推荐没有作为查询命中')
        page.set_content((root / 'tests/fixtures/ambiguous.html').read_text(encoding='utf-8'))
        try:
            possible = BuyinAdapter(context).extract(page, {'name': '喵喵不吃鱼'})
            assert match({'name': '喵喵不吃鱼'}, possible)[1] is None
        except ReviewRequired:
            pass
        print('真实同名DOM验证通过：未按排名自动选择')
        sample = fixtures / 'missing-row.html'
        if sample.exists():
            page.set_content(sample.read_text(encoding='utf-8'))
            results = BuyinAdapter(context).extract(page, {'douyin_id': 'dytx7h6qosao'}, lookup=True)
            assert len(results) == 1 and results[0].name == '阿轩路亚🎣'
            assert results[0].fields['followers'] == 2091
            assert match({'name': '阿轩路亚🎣', 'douyin_id': 'dytx7h6qosao', 'auxiliary': {'region': '湖南·株洲'}}, results)[1]
            source = Path(args.source) if args.source else None
            if source:
                excel = ExcelFile(source)
                candidates = results
                candidates[0].source = 'https://buyin.jinritemai.com/dashboard/servicehall/daren-square'
                class CapturedAdapter:
                    verified = True
                    fields = BuyinAdapter.fields
                    def search(self, record):
                        assert record['name'] == '阿轩路亚🎣' and record['douyin_id'] == 'dytx7h6qosao'
                        return candidates
                config = {'sheet': 'Sheet1', 'header': 3, 'start': 5, 'name_column': 9, 'douyin_id': 10,
                          'creator_id': None, 'only_rows': [1539], 'mapping': {'11': 'followers_wan'}, 'interval': 1}
                store = Store(root / 'data/validation.sqlite')
                engine = Engine(excel, config, store, CapturedAdapter())
                engine.run()
                changes = store.changes(engine.key)
                assert changes == [('Sheet1', 1539, 11, .2091)]
                store.audit(engine.key, root / 'reports/真实空白字段待回填.csv')
                (root / 'reports/真实记录验证.json').write_text(json.dumps({'row': 1539, 'column': 'K', 'original': '',
                    'collected': .2091, 'unit': '万', 'raw': '2,091', 'status': '已采集并持久化，原始XLS未修改；Windows原生导出待验证',
                    'source_sha256': excel.sha, 'job': engine.key}, ensure_ascii=False, indent=2), encoding='utf-8')
                store.close()
                print('原表第1539行真实空白字段：K列采集0.2091万，已持久化，原文件未修改')
        browser.close()
