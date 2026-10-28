"""Wait for visible business content, never for analytics/network idleness."""
import time


class ContentWatch:
    """Observe metric/result mutations across an action, including fast renders."""
    def __init__(self, page, selector):
        self.page = page
        page.evaluate('''selector => {
            window.__creatorFillWatch?.observer.disconnect();
            const state = {revision: 0};
            const matches = n => n.nodeType === 1 &&
                (n.matches(selector) || n.querySelector(selector));
            const observer = new MutationObserver(changes => {
                if (changes.some(m => (m.target.nodeType === 1 ? m.target : m.target.parentElement)
                        ?.closest(selector) || [...m.addedNodes, ...m.removedNodes].some(matches)))
                    state.revision++;
            });
            observer.observe(document.body, {subtree:true, childList:true,
                characterData:true, attributes:true});
            window.__creatorFillWatch = {state, observer};
        }''', selector)

    def changed(self):
        return self.page.evaluate('() => (window.__creatorFillWatch?.state.revision || 0) > 0')

    def close(self):
        from contextlib import suppress
        with suppress(Exception):
            self.page.evaluate('() => {window.__creatorFillWatch?.observer.disconnect(); delete window.__creatorFillWatch;}')


def wait_content(page, read, stage, guard, checkpoint=lambda: True, watch=None,
                 changed_from=None, require_change=False, timeout=45):
    """Require fresh, stable content; unrelated requests cannot block completion.

    read() returns None while loading. Its value includes the business content and
    active filter state, so rapid filter updates alone cannot count as settled data.
    """
    end = time.monotonic() + timeout
    previous = object()
    stable_since = None
    next_guard = 0
    while time.monotonic() < end:
        if not checkpoint():
            raise InterruptedError('已安全停止')
        now = time.monotonic()
        if now >= next_guard:
            guard(page)
            next_guard = now + 1
        value = read()
        fresh = not require_change or (watch and watch.changed()) or value != changed_from
        if value is not None and fresh:
            if value != previous:
                previous, stable_since = value, now
            elif stable_since is not None and now - stable_since >= .7:
                return value
        else:
            previous, stable_since = object(), None
        page.wait_for_timeout(100)
    raise TimeoutError(stage + '超时：未能确认新数据已加载完成；请检查页面或网络后重试')
