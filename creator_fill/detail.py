"""Visible detail controls and metric DOM inspected on 2026-10-28.

Scene filters are always set explicitly; never derive a median from table rows.
"""
import re
import time
from urllib.parse import urlparse
from .browser import HumanRequired, StructureChanged
from .units import followers
from .readiness import ContentWatch, wait_content

DETAIL_FIELDS = {'play_median_30d', 'item_price', 'lives_30d', 'commerce_videos_30d'}
SCENE = '[data-react-components*="/scene-analysis/index.tsx_"]'
PROFILE_NAME = '.daren-profile-v2 > [class*="info-wrapper"] .auxo-dorami-info-card-title-content'
MISSING = {'', '-', '--', '暂无', '暂无数据', '未授权', '无权限'}
METRICS = '[class*="key-data-value"], .data-overview-core, [class*="key-data-name"]'


def metric_value(raw, count=False, money=False):
    text = re.sub(r'\s+', '', raw)
    if text in MISSING:
        return None
    number = followers(re.sub(r'^[¥￥]', '', text) if money else text)
    if number is not None:
        if count and (not isinstance(number, int) or number < 0):
            raise StructureChanged('场次数量格式异常：' + raw)
        return number
    # A displayed range is not an exact number. Keep its original display.
    if not count and re.fullmatch(r'[¥￥]?\d+(?:\.\d+)?[万亿]?[-~～至][¥￥]?\d+(?:\.\d+)?[万亿]?', text):
        return raw.strip()
    raise StructureChanged('无法确认指标数值格式：' + raw)


class DetailCollector:
    def __init__(self, adapter, checkpoint=lambda: True):
        self.adapter, self.checkpoint = adapter, checkpoint

    def check(self):
        if not self.checkpoint():
            raise InterruptedError('已安全停止')

    def control(self, page, kind, name):
        # Live Auxo inputs have width/height 0 and pointer-events:none. The
        # visible label is the interactive control; read checked from its input.
        pattern = name if hasattr(name, 'search') else re.compile(r'^\s*' + re.escape(name) + r'\s*$')
        labels = page.locator('label').filter(has_text=pattern).filter(
            has=page.locator('input[type="' + kind + '"]'))
        visible = [label for label in labels.all() if label.is_visible()]
        if len(visible) != 1:
            raise StructureChanged('详情筛选控件不唯一或不可见：' + str(name))
        return visible[0].locator('input[type="' + kind + '"]'), visible[0]

    def content_state(self, page):
        if any(item.is_visible() for item in page.get_by_role('img', name='loading', exact=True).all()):
            return None
        name = page.locator(PROFILE_NAME)
        if name.count() != 1 or not name.is_visible():
            return None
        # Capture only visible business data. Analytics requests and unrelated
        # page widgets are intentionally excluded from the readiness condition.
        roots = page.locator(SCENE + ', .sell-analysis .data-overview-core')
        values = []
        for root in roots.all():
            if not root.is_visible():
                continue
            cards = root.locator('[class*="key-data-name"], [class*="key-data-value"], '
                                 '.data-overview-dashboard-items-item__label, '
                                 '.data-overview-dashboard-items-item__value')
            values.append(tuple(cards.all_inner_texts()) if cards.count() else
                          ('暂无数据' if root.get_by_text('暂无数据', exact=True).count() else ''))
        values = tuple(values)
        return name.inner_text().strip(), values

    def settle(self, page, stage='等待详情页面', read=None, watch=None, previous=None,
               require_change=False):
        self.check()
        wait_content(page, read or (lambda: self.content_state(page)), stage,
                     self.adapter.guard, self.checkpoint, watch, previous, require_change)
        self.check()

    def period(self, page):
        radio, _ = self.control(page, 'radio', '近30天')
        if not radio.is_checked():
            raise StructureChanged('详情统计窗口不是近30天，已停止采集')
        text = page.locator('body').inner_text()
        found = re.search(r'数据统计时间[：:]\s*(\d{4}/\d{2}/\d{2})\s*至\s*(\d{4}/\d{2}/\d{2})', text)
        if not found:
            raise StructureChanged('详情数据统计日期不可见')
        return f'{found[1]} 至 {found[2]}'

    def tab(self, page, name):
        self.check()
        tab = page.get_by_role('tab', name=name, exact=True)
        if tab.count() != 1:
            raise StructureChanged('详情页入口变化：' + name)
        self.adapter.emit('详情：切换' + name + '，设置近30天')
        if tab.get_attribute('aria-selected') != 'true':
            self.action(page, lambda: tab.click(timeout=15000), '等待' + name + '页面数据')
        radio, label = self.control(page, 'radio', '近30天')
        if not radio.is_checked():
            self.action(page, lambda: label.click(timeout=15000), '等待近30天指标刷新')
        else:
            self.settle(page, '等待' + name + '近30天数据')
        if tab.get_attribute('aria-selected') != 'true':
            raise StructureChanged('详情标签未成功切换：' + name)
        self.period(page)

    def action(self, page, operation, stage):
        previous = self.content_state(page)
        watch = ContentWatch(page, METRICS)
        try:
            operation()
            self.settle(page, stage, watch=watch, previous=previous, require_change=True)
        finally:
            watch.close()

    def scene(self, page, mode, commerce):
        self.check()
        mode_control, mode_label = self.control(page, 'radio', mode)
        self.adapter.emit('详情：' + mode + '，' + ('只看带货' if commerce else '包含全部') + '，等待指标更新')
        # Each control can trigger a separate request. Finish the scene change
        # before changing commerce, otherwise the first response can masquerade
        # as the final filter's data.
        if not mode_control.is_checked():
            self.action(page, lambda: mode_label.click(timeout=15000), '等待' + mode + '场景数据')
        box, box_label = self.control(page, 'checkbox', re.compile(r'^只看带货' + mode + r'\s*$'))
        if box.is_checked() != commerce:
            self.action(page, lambda: box_label.click(timeout=15000), '等待只看带货筛选数据')
        else:
            self.settle(page, '等待' + mode + '指标')
        if not mode_control.is_checked() or box.is_checked() != commerce:
            raise StructureChanged('场景筛选未生效，未读取指标')
        self.period(page)

    def scene_raw(self, page, label):
        root = page.locator(SCENE)
        root.wait_for(state='visible', timeout=15000)
        names = root.locator('[class*="key-data-name"]').filter(has_text=re.compile(r'^\s*' + re.escape(label) + r'\s*$'))
        if names.count() == 0:
            # The empty live overview has no metric cards. Absence is never zero.
            overview = root.locator('.content-box').filter(has=page.get_by_text('重点指标', exact=True))
            if (root.locator('[class*="key-data-name"]').count() == 0 and overview.count() == 1
                    and overview.get_by_text('暂无数据', exact=True).count()):
                return ''
            raise StructureChanged('场景指标结构变化：' + label)
        if names.count() != 1:
            raise StructureChanged('场景指标不唯一：' + label)
        cell = names.locator('xpath=ancestor::div[contains(concat(" ",normalize-space(@class)," ")," auxo-col ")][1]')
        value = cell.locator('[class*="key-data-value"]')
        if value.count() != 1:
            raise StructureChanged('场景指标数值位置变化：' + label)
        return value.inner_text().strip()

    def price_raw(self, page):
        root = page.locator('.sell-analysis .data-overview-core')
        root.wait_for(state='visible', timeout=15000)
        cards = root.locator('.data-overview-dashboard-items-item').filter(
            has=page.locator('.data-overview-dashboard-items-item__label').filter(has_text=re.compile(r'^\s*平均件单价\s*$')))
        if cards.count() != 1:
            raise StructureChanged('核心数据平均件单价位置变化；未使用直播/视频件单价替代')
        value = cards.locator('.data-overview-dashboard-items-item__value')
        if value.count() != 1:
            raise StructureChanged('平均件单价数值位置变化')
        return value.inner_text().strip()

    def collect(self, page, candidate, requested):
        values, evidence = {}, {}

        def add(field, raw, mode, commerce=None, note='', count=False, money=False):
            value = metric_value(raw, count=count, money=money)
            if value is not None and not note:
                values[field] = value
            evidence[field] = {'source_url': page.url, 'raw_value': raw,
                'period': '近30天', 'date_range': self.period(page), 'detail_tab': mode,
                'commerce_only': commerce, 'note': note,
                'business_mapping': '用户2026-10-28确认详情页位置及筛选口径'}
            self.adapter.emit('详情指标：' + self.adapter.fields[field] + ' = ' + (raw or '页面缺失'))

        if 'item_price' in requested:
            self.tab(page, '带货分析')
            add('item_price', self.price_raw(page), '带货分析', money=True)
        if requested & (DETAIL_FIELDS - {'item_price'}):
            self.tab(page, '场景分析')
            if 'lives_30d' in requested:
                self.scene(page, '直播', False)
                add('lives_30d', self.scene_raw(page, '直播场次'), '场景分析/直播', False, count=True)
            if 'play_median_30d' in requested:
                self.scene(page, '视频', False)
                quantity = metric_value(self.scene_raw(page, '视频数量'), count=True)
                add('play_median_30d', self.scene_raw(page, '播放量'), '场景分析/视频', False,
                    note='视频数量为0或缺失，无有效播放量中位数' if quantity in (0, None) else '')
            if 'commerce_videos_30d' in requested:
                self.scene(page, '视频', True)
                add('commerce_videos_30d', self.scene_raw(page, '视频数量'), '场景分析/视频', True, count=True)
        if page.locator(PROFILE_NAME).inner_text().strip() != candidate.name:
            raise StructureChanged('采集期间详情达人发生变化，当前行未保存')
        candidate.fields.update(values)
        candidate.evidence.setdefault('field_evidence', {}).update(evidence)
        return candidate

    def open_and_collect(self, square, title, candidate, requested):
        from playwright.sync_api import TimeoutError as PlaywrightTimeout
        before = set(self.adapter.context.pages)
        detail, keep_open = None, False
        try:
            title.click(timeout=15000)
            end = time.monotonic() + 20
            while time.monotonic() < end:
                self.check()
                opened = [p for p in self.adapter.context.pages if p not in before]
                if len(opened) > 1:
                    raise StructureChanged('点击达人后出现多个新页面，无法确认详情')
                if opened:
                    detail = opened[0]
                    detail.wait_for_load_state('domcontentloaded', timeout=20000)
                    break
                if '/servicehall/daren-profile' in square.url:
                    detail = square
                    break
                square.wait_for_timeout(100)
            if detail is None:
                raise StructureChanged('点击达人后未出现详情页')
            # Popups can first appear as about:blank before their navigation starts.
            detail.wait_for_url('https://buyin.jinritemai.com/dashboard/servicehall/daren-profile**',
                                wait_until='domcontentloaded', timeout=20000)
            parsed = urlparse(detail.url)
            if parsed.scheme != 'https' or parsed.netloc != 'buyin.jinritemai.com' or parsed.path != '/dashboard/servicehall/daren-profile':
                raise StructureChanged('达人详情页地址不符合已验证路径')
            self.settle(detail)
            name = detail.locator(PROFILE_NAME)
            name.wait_for(state='visible', timeout=15000)
            if name.count() != 1 or name.inner_text().strip() != candidate.name:
                raise StructureChanged('详情昵称与已匹配达人不一致')
            result = self.collect(detail, candidate, requested)
            return result
        except (HumanRequired, StructureChanged):
            keep_open = True
            self.adapter.blocked_detail = detail
            self.adapter.blocked_square = square
            raise
        except PlaywrightTimeout as error:
            keep_open = True
            self.adapter.blocked_detail = detail
            self.adapter.blocked_square = square
            operation = str(error).strip()[:900]
            raise TimeoutError('达人详情操作超时：' + operation) from error
        finally:
            # Keep a blocked page visible for the user to handle login/verification.
            if detail and not keep_open:
                from contextlib import suppress
                with suppress(Exception):
                    if detail is square:
                        detail.go_back(wait_until='domcontentloaded', timeout=30000)
                    else:
                        detail.close()
