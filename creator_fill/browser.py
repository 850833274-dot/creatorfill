"""Only verified site adapters may perform searches. No invented selectors or endpoints."""
URL = 'https://fxg.jinritemai.com/ffa/mshop/homepage/index'


class HumanRequired(RuntimeError):
    pass


class StructureChanged(RuntimeError):
    pass


class BrowserSession:
    def __init__(self, profile=None, channel='msedge'):
        self.profile = profile
        self.channel = channel
        self.runtime = self.context = None

    def open(self):
        from playwright.sync_api import sync_playwright
        self.runtime = sync_playwright().start()
        try:
            if self.profile:
                self.context = self.runtime.chromium.launch_persistent_context(
                    str(self.profile), channel=self.channel, headless=False)
            else:
                self.browser = self.runtime.chromium.launch(channel=self.channel, headless=False)
                self.context = self.browser.new_context()
            self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
            self.page.goto(URL, wait_until='domcontentloaded', timeout=45000)
        except Exception:
            self.close()
            raise

    def close(self):
        from contextlib import suppress
        if self.context:
            with suppress(Exception):
                self.context.close()
            self.context = None
        if self.runtime:
            if getattr(self, 'browser', None):
                with suppress(Exception):
                    self.browser.close()
                self.browser = None
            with suppress(Exception):
                self.runtime.stop()
            self.runtime = None


class UnverifiedAdapter:
    verified = False
    fields = {}

    def search(self, record):
        raise StructureChanged('尚未验证精选联盟实际页面：请完成登录、搜索入口及字段验证后接入采集适配器。')
