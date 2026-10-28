"""Regression for persistent telemetry, delayed results and detail navigation."""
from pathlib import Path
import unittest
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from creator_fill.adapter import BuyinAdapter
from creator_fill.readiness import ContentWatch, wait_content


class ReadinessTests(unittest.TestCase):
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
            raise unittest.SkipTest('Requires installed Chrome or Edge')

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.runtime.stop()

    def setUp(self):
        self.context = self.browser.new_context()
        self.context.route('**/*', lambda route: route.fulfill(body='ok'))
        self.page = self.context.new_page()
        self.page.goto('https://buyin.jinritemai.com/dashboard/servicehall/daren-square')

    def tearDown(self):
        self.context.close()

    def square(self):
        fixture = Path(__file__).parent / 'fixtures/unique.html'
        self.page.set_content(fixture.read_text(encoding='utf-8') + '''
        <button id="search" onclick="this.className='auxo-btn-loading';
          setTimeout(()=>{document.querySelector('tr[data-row-key] .auxo-dorami-info-card-title-content').textContent='新测试达人';
          this.className='';},1200)">搜索</button>
        <script>setInterval(()=>fetch('/heartbeat').catch(()=>{}),80)</script>''')

    def test_search_completes_with_continuous_requests_and_delayed_result(self):
        self.square()
        with self.assertRaises(PlaywrightTimeout):
            self.page.wait_for_load_state('networkidle', timeout=400)
        messages = []
        adapter = BuyinAdapter(self.context, messages.append)
        result = adapter.search({'name': '新测试达人'})
        self.assertEqual([item.name for item in result], ['新测试达人'])
        self.assertTrue(any('搜索完成' in message for message in messages))

    def test_unchanged_old_content_is_not_accepted_as_new_result(self):
        self.square()
        watch = ContentWatch(self.page, 'table')
        try:
            with self.assertRaisesRegex(TimeoutError, '等待新结果超时'):
                wait_content(self.page, lambda: 'old', '等待新结果', lambda page: None,
                             watch=watch, changed_from='old', require_change=True, timeout=1.1)
        finally:
            watch.close()

    def test_enters_verified_square_after_shop_homepage_login(self):
        self.page.goto('https://fxg.jinritemai.com/ffa/mshop/homepage/index')
        fixture = (Path(__file__).parent / 'fixtures/unique.html').read_text(encoding='utf-8')
        self.context.route('**/daren-square', lambda route: route.fulfill(body=fixture, content_type='text/html; charset=utf-8'))
        adapter = BuyinAdapter(self.context)
        square = adapter.page()
        self.assertIn('/servicehall/daren-square', square.url)
        self.assertIs(adapter.page(), square)
        self.assertEqual(len(self.context.pages), 2)

    def test_square_entry_keeps_login_window_for_manual_handling(self):
        from creator_fill.browser import HumanRequired
        self.page.goto('https://fxg.jinritemai.com/ffa/mshop/homepage/index')
        self.context.route('**/daren-square', lambda route: route.fulfill(
            body='<input placeholder="手机号码">', content_type='text/html; charset=utf-8'))
        adapter = BuyinAdapter(self.context)
        with self.assertRaises(HumanRequired):
            adapter.page()
        self.assertFalse(adapter.square_page.is_closed())

    def test_detail_filters_wait_for_delayed_metrics_despite_background_requests(self):
        from creator_fill.detail import DetailCollector
        from creator_fill.matching import Candidate
        fixture = Path(__file__).parent / 'fixtures/detail-schema.html'
        self.page.set_content(fixture.read_text(encoding='utf-8'))
        self.page.evaluate('''() => {
            const original = render;
            window.render = () => setTimeout(original, 1400);
            setInterval(()=>fetch('/heartbeat').catch(()=>{}),80);
        }''')
        collector = DetailCollector(BuyinAdapter(self.context))
        collector.tab(self.page, '场景分析')
        # Existing listener references render directly; replace it to simulate
        # the real delay between a checkbox update and its returned metrics.
        self.page.evaluate('''() => {
            const old=document.querySelector('#commerce');
            const next=old.cloneNode(true);old.replaceWith(next);
            next.addEventListener('change',()=>render());
        }''')
        collector.scene(self.page, '视频', False)
        self.assertEqual(collector.scene_raw(self.page, '播放量'), '4.63万')
        collector.scene(self.page, '视频', True)
        self.assertEqual(collector.scene_raw(self.page, '视频数量'), '0')

    def test_popup_about_blank_waits_for_profile_navigation(self):
        from creator_fill.detail import DetailCollector
        from creator_fill.matching import Candidate
        fixture = (Path(__file__).parent / 'fixtures/detail-schema.html').read_text(encoding='utf-8')
        self.context.route('**/daren-profile*', lambda route: route.fulfill(body=fixture, content_type='text/html'))
        self.page.set_content('''<button onclick="const p=window.open('about:blank');setTimeout(()=>
          p.location='https://buyin.jinritemai.com/dashboard/servicehall/daren-profile?test',900)">达人详情</button>''')
        item = Candidate('测试达人')
        result = DetailCollector(BuyinAdapter(self.context)).open_and_collect(
            self.page, self.page.get_by_role('button', name='达人详情'), item, {'item_price'})
        self.assertEqual(result.fields['item_price'], 18.8)
        self.assertEqual(len(self.context.pages), 1)
