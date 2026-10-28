"""Adapter based on inspected 2026-10-28 visible daren-square DOM.

No HTTP requests are issued directly. Query ID is lookup evidence, never a scraped UID.
"""
import re
import time
from .browser import HumanRequired, StructureChanged
from .matching import Candidate
from .units import followers
from .readiness import ContentWatch, wait_content

SQUARE = 'https://buyin.jinritemai.com/dashboard/servicehall/daren-square'
SEARCH = '搜达人昵称、抖音号、带货品牌、主推类目'
NAME = '.auxo-dorami-info-card-title-content'
DESC = '._daren-cell-desc'
ROWS = 'tr[data-row-key]'


class ReviewRequired(RuntimeError):
    pass


class BuyinAdapter:
    verified = True
    fields = {'followers_wan': '粉丝指数（万）', 'followers': '粉丝指数（换算总数）',
              'region': '达人地域', 'settlement_30d': '近30天结算总额（原区间）',
              'play_median_30d': '近30天视频播放量中位数（全部视频）',
              'item_price': '近30天平均件单价（带货分析核心数据）',
              'lives_30d': '近30天直播场次（全部直播）',
              'commerce_videos_30d': '近30天带货视频数'}

    def __init__(self, context, emit=lambda message: None):
        self.context = context
        self.emit = emit
        self.checkpoint = lambda: True

    def enrich(self, candidate, requested, checkpoint=lambda: True):
        from .detail import DetailCollector, DETAIL_FIELDS
        if not (set(requested) & DETAIL_FIELDS):
            return candidate
        page = self.page()
        self.guard(page)
        # Recheck the exact row selected by the matcher, never a result by rank.
        hits = [r for r in page.locator(ROWS).all()
                if r.get_attribute('data-row-key') == candidate.evidence.get('row_key')
                and r.locator(NAME).inner_text().strip() == candidate.name]
        if len(hits) != 1:
            raise StructureChanged('搜索结果已变化，无法核对待打开的达人')
        collector = DetailCollector(self, checkpoint)
        self.emit('已核对达人身份，正在点击昵称打开详情：' + candidate.name)
        return collector.open_and_collect(page, hits[0].locator(NAME), candidate, set(requested))

    def page(self):
        for page in self.context.pages:
            if '/servicehall/daren-square' in page.url:
                return page
        # A successful shop login can leave the browser on the shop homepage.
        # Enter the already verified visible square route using this same session.
        from playwright.sync_api import TimeoutError as PlaywrightTimeout
        target = getattr(self, 'square_page', None)
        if target is None or target.is_closed():
            target = self.context.new_page()
            self.square_page = target
        self.emit('正在进入精选联盟达人广场；如出现登录或店铺选择，请在此窗口完成')
        try:
            target.goto(SQUARE, wait_until='domcontentloaded', timeout=45000)
            self.guard(target)
            search = target.get_by_placeholder(SEARCH, exact=True)
            search.wait_for(state='visible', timeout=15000)
            if '/servicehall/daren-square' not in target.url:
                raise HumanRequired('达人广场尚未打开，请在程序浏览器完成登录和店铺选择后继续')
            return target
        except PlaywrightTimeout as error:
            self.guard(target)
            raise HumanRequired('进入达人广场未完成，请在新开的程序浏览器完成登录/选店，看到达人搜索框后继续') from error

    def guard(self, page):
        if page.get_by_placeholder('手机号码', exact=True).is_visible():
            raise HumanRequired('登录已失效，请在浏览器手动登录后点击继续')
        text = page.locator('body').inner_text(timeout=5000)
        if re.search(r'请完成.{0,8}验证|操作过于频繁|访问受限|访问被限制|账号异常|安全验证|滑块验证', text):
            raise HumanRequired('页面出现安全验证或访问限制，请人工处理后点击继续')

    def extract(self, page, record, lookup=False):
        self.guard(page)
        # This site keeps recommending unrelated creators after a failed search.
        if page.get_by_text('当前查询无结果，以下为相似达人推荐', exact=True).is_visible():
            return []
        headers = [x.strip() for x in page.get_by_role('columnheader').all_inner_texts()]
        for label in ('达人信息', '粉丝指数', '结算总额'):
            if headers.count(label) != 1:
                raise StructureChanged('达人列表字段结构变化，停止采集：' + label)
        positions = {k: headers.index(k) for k in ('达人信息', '粉丝指数', '结算总额')}
        rows = page.locator(ROWS)
        count = rows.count()
        complete = page.get_by_text('没有更多了', exact=True).is_visible()
        if count == 0:
            if page.get_by_text('未找到相关达人，请调整筛选内容', exact=True).is_visible():
                return []
            raise StructureChanged('未能确认搜索结果已加载，未采集旧页面数据')
        if not complete:
            raise ReviewRequired('搜索结果尚有更多数据，无法确认唯一身份；请用完整抖音号缩小查询范围')
        candidates = []
        for row in rows.all():
            cells = row.get_by_role('cell')
            if cells.count() <= max(positions.values()):
                raise StructureChanged('达人列表单元格结构变化')
            title = row.locator(NAME)
            if title.count() != 1:
                raise StructureChanged('达人昵称定位失效')
            name = title.inner_text().strip()
            raw = cells.nth(positions['粉丝指数']).inner_text().strip()
            settlement = cells.nth(positions['结算总额']).inner_text().strip()
            values = {}
            for key, wan in [('followers', False), ('followers_wan', True)]:
                value = followers(raw, wan)
                if value is not None:
                    values[key] = value
            if settlement not in ('', '-', '--', '暂无'):
                values['settlement_30d'] = settlement
            desc = row.locator(DESC).locator('span').all_inner_texts()
            if len(desc) == 3 and desc[-1].strip() not in ('', '-', '未知', '暂无'):
                values['region'] = desc[-1].strip()
            # A complete unique full-ID search is lookup evidence. Never write the input
            # identifier back as freshly collected data and never support UID enrichment.
            candidates.append(Candidate(name, fields=values, source=page.url, evidence={
                                            'raw_followers': raw, 'raw_settlement': settlement,
                                            'row_key': row.get_attribute('data-row-key'),
                                            'period': '近30天（页面声明更新延迟一天）',
                                            'search_id': record.get('douyin_id', '') if lookup and count == 1 else '',
                                            'match': '完整抖音号检索唯一结果，允许原表昵称不同' if lookup and count == 1 else '昵称完整结果核对',
                                            'identifier_note': '查询输入仅用作匹配证据，未作为新采集UID回填',
                                            'precision': '按页面显示精度换算，不推算后台隐藏精确数值',
                                            'business_mapping': '粉丝指数→粉丝数、结算总额→月销售额，用户2026-10-28确认'}))
        return candidates

    def search(self, record):
        from playwright.sync_api import TimeoutError as PlaywrightTimeout
        try:
            return self._search(record)
        except PlaywrightTimeout as error:
            detail = str(error).split('Call log:')[0].strip()
            raise TimeoutError('搜索操作超时：' + detail) from error

    def result_state(self, page):
        # The inspected search button changes its accessible name to “loading 搜索”.
        # Wait for the actual search control and result content, not page requests.
        button = page.get_by_role('button', name='搜索', exact=True)
        if button.count() != 1 or not button.is_visible():
            return None
        if button.is_disabled() or 'loading' in (button.get_attribute('class') or ''):
            return None
        for text in ('当前查询无结果，以下为相似达人推荐', '未找到相关达人，请调整筛选内容'):
            if page.get_by_text(text, exact=True).is_visible():
                return ('empty', text)
        rows = page.locator(ROWS)
        if not rows.count():
            return None
        return ('rows', tuple(rows.all_inner_texts()),
                page.get_by_text('没有更多了', exact=True).is_visible())

    def _search(self, record):
        blocked = getattr(self, 'blocked_detail', None)
        if blocked and not blocked.is_closed():
            self.guard(blocked)
            # Resume always starts with a new search and identity match.
            if '/servicehall/daren-square' not in blocked.url:
                if blocked is getattr(self, 'blocked_square', None):
                    blocked.go_back(wait_until='domcontentloaded', timeout=30000)
                else:
                    blocked.close()
        self.blocked_detail = None
        page = self.page()
        self.guard(page)
        if record.get('creator_id'):
            raise ReviewRequired('当前页面没有展示可核对的原始达人UID，请使用抖音号；不会把加密链接参数填入UID列')
        query = record.get('douyin_id') or record.get('name')
        if not query:
            raise ReviewRequired('缺少可查询的名称或抖音号')
        box = page.get_by_placeholder(SEARCH, exact=True)
        if box.count() != 1 or not box.is_visible():
            raise StructureChanged('达人搜索框结构变化')
        self.emit('搜索达人：输入' + ('完整抖音号' if record.get('douyin_id') else '昵称'))
        previous = self.result_state(page)
        watch = ContentWatch(page, 'table')
        try:
            box.fill(str(query), timeout=15000)
            page.get_by_role('button', name='搜索', exact=True).click(timeout=15000)
            self.emit('搜索已提交，等待搜索结果更新')
            wait_content(page, lambda: self.result_state(page), '等待搜索结果', self.guard,
                         self.checkpoint, watch=watch, changed_from=previous, require_change=True)
        finally:
            watch.close()
        self.guard(page)
        if box.input_value().strip() != str(query).strip():
            raise StructureChanged('搜索条件与当前记录不一致')
        result = self.extract(page, record, lookup=bool(record.get('douyin_id')))
        self.emit(f'搜索完成，已读取 {len(result)} 个候选达人')
        return result
