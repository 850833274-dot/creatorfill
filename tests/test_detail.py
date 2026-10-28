"""Local DOM/control regressions. No backend requests or login required."""
from pathlib import Path
import unittest
from creator_fill.adapter import BuyinAdapter
from creator_fill.browser import StructureChanged
from creator_fill.detail import DetailCollector, DETAIL_FIELDS, metric_value
from creator_fill.matching import Candidate


class MetricTests(unittest.TestCase):
    def test_display_precision_zero_missing_and_range(self):
        self.assertEqual(metric_value('4.63 万'), 46300)
        self.assertEqual(metric_value('47', count=True), 47)
        self.assertEqual(metric_value('0', count=True), 0)
        self.assertEqual(metric_value('¥ 18.8', money=True), 18.8)
        self.assertEqual(metric_value('¥10-25', money=True), '¥10-25')
        for raw in ('', '-', '暂无数据', '无权限'):
            self.assertIsNone(metric_value(raw))
        for raw in ('3.5', '约47', '1-5'):
            with self.assertRaises(StructureChanged):
                metric_value(raw, count=True)


class DetailDOMTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.runtime = sync_playwright().start()
        for channel in ('chrome', 'msedge'):
            try:
                cls.browser = cls.runtime.chromium.launch(channel=channel, headless=True)
                break
            except Exception:
                continue
        else:
            cls.runtime.stop()
            raise unittest.SkipTest('需安装本机 Chrome 或 Edge 才能执行本地详情DOM回归')

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.runtime.stop()

    def setUp(self):
        self.context = self.browser.new_context()
        html = (Path(__file__).parent / 'fixtures/detail-schema.html').read_text(encoding='utf-8')
        self.context.route('**/*', lambda route: route.fulfill(body=html, content_type='text/html'))
        self.page = self.context.new_page()
        self.page.goto('https://buyin.jinritemai.com/dashboard/servicehall/daren-profile?uid=local-fixture')
        self.collector = DetailCollector(BuyinAdapter(self.context))
        self.item = Candidate('测试达人', source='https://buyin.jinritemai.com/dashboard/servicehall/daren-square')

    def tearDown(self):
        self.context.close()

    def test_all_four_fields_filters_and_sources(self):
        result = self.collector.collect(self.page, self.item, DETAIL_FIELDS)
        self.assertEqual(result.fields, {'item_price': 18.8, 'lives_30d': 47,
                                        'play_median_30d': 46300, 'commerce_videos_30d': 0})
        evidence = result.evidence['field_evidence']
        self.assertFalse(evidence['play_median_30d']['commerce_only'])
        self.assertTrue(evidence['commerce_videos_30d']['commerce_only'])
        self.assertFalse(evidence['lives_30d']['commerce_only'])
        self.assertEqual(evidence['item_price']['raw_value'], '¥18.8')
        self.assertEqual(evidence['lives_30d']['date_range'], '2026/09/28 至 2026/10/28')
        self.assertTrue(all('/daren-profile?' in v['source_url'] for v in evidence.values()))

    def test_missing_card_is_not_zero_or_other_metric(self):
        self.collector.tab(self.page, '场景分析')
        self.page.locator('#metrics').inner_html()  # Ensure a local fixture is loaded.
        self.page.evaluate("document.querySelector('#metrics').innerHTML='<div>暂无数据</div>'")
        self.assertEqual(self.collector.scene_raw(self.page, '直播场次'), '')
        self.page.evaluate("document.querySelector('#metrics').innerHTML='<div class=auxo-col><span class=index-module__key-data-name___x>其他指标</span><div class=index-module__key-data-value___x>999</div></div><div>暂无数据</div>'")
        with self.assertRaises(StructureChanged):
            self.collector.scene_raw(self.page, '直播场次')

    def test_wrong_period_and_safe_stop_block_read(self):
        with self.assertRaises(StructureChanged):
            self.collector.period(self.page)
        with self.assertRaises(InterruptedError):
            DetailCollector(BuyinAdapter(self.context), lambda: False).collect(self.page, self.item, {'item_price'})

    def test_zero_videos_do_not_create_a_median(self):
        self.page.evaluate("window.emptyVideos=true; render()")
        result = self.collector.collect(self.page, self.item, {'play_median_30d'})
        self.assertNotIn('play_median_30d', result.fields)
        self.assertIn('无有效播放量中位数', result.evidence['field_evidence']['play_median_30d']['note'])

    def test_adapter_opens_exact_matched_row_and_closes_own_detail(self):
        # All URLs are intercepted above. This exercises the real click -> new
        # tab -> identity check -> collection -> close code against local DOM.
        square = self.context.new_page()
        square.goto('https://buyin.jinritemai.com/dashboard/servicehall/daren-square')
        square.set_content('''<table><tr data-row-key="selected"><td><a class="auxo-dorami-info-card-title-content" target="_blank" href="https://buyin.jinritemai.com/dashboard/servicehall/daren-profile?uid=local-fixture">测试达人</a></td></tr></table>''')
        self.item.evidence['row_key'] = 'selected'
        adapter = BuyinAdapter(self.context)
        result = adapter.enrich(self.item, {'item_price'})
        self.assertEqual(result.fields['item_price'], 18.8)
        self.assertEqual(len(self.context.pages), 2)
        self.item.evidence['row_key'] = 'wrong'
        with self.assertRaises(StructureChanged):
            adapter.enrich(self.item, {'item_price'})


if __name__ == '__main__':
    unittest.main()
