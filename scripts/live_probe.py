"""Visible development probe. No session export or private requests. Commands over stdin."""
from pathlib import Path
import json
import sys
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from creator_fill.browser import URL


def snapshot(tab, output, index):
    payload = {'url': tab.url, 'text': tab.locator('body').inner_text(timeout=5000),
               'aria': tab.locator('body').aria_snapshot(timeout=5000),
               'inputs': tab.locator('input').evaluate_all('(nodes) => nodes.map(n => ({tag:n.tagName,role:n.getAttribute("role"),placeholder:n.getAttribute("placeholder"),type:n.type}))'),
               'links': tab.locator('a').evaluate_all('(nodes) => nodes.filter(n=>n.innerText.trim()).map(n=>({text:n.innerText,href:n.href}))')}
    if 'buyin.jinritemai.com/' in tab.url:
        (output / f'page-{index}.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        (output / f'page-{index}.html').write_text(tab.locator('body').inner_html(timeout=5000), encoding='utf-8')
    print(json.dumps(payload, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    output = ROOT / 'data' / 'live-inspection'
    output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch(channel='chrome', headless=False)
        context = browser.new_context()
        page = context.new_page()
        try:
            page.goto(URL, wait_until='domcontentloaded')
            snapshot(page, output, 0)
            for line in sys.stdin:
                try:
                    command = json.loads(line)
                    action = command['action']
                    if action == 'quit':
                        break
                    if action == 'tabs':
                        print(json.dumps([{'index': i, 'url': p.url} for i, p in enumerate(context.pages)], ensure_ascii=False), flush=True)
                        continue
                    index = command.get('page', len(context.pages)-1)
                    tab = context.pages[index]
                    tab.set_default_timeout(10000)
                    if action == 'snapshot':
                        snapshot(tab, output, index)
                        continue
                    if action == 'inspect':
                        print(tab.locator(command['selector']).evaluate_all('(nodes)=>nodes.map(n=>({tag:n.tagName,attrs:[...n.attributes].map(a=>[a.name,a.value]),text:n.innerText}))'), flush=True)
                        continue
                    if action == 'screenshot':
                        tab.screenshot(path=str(output / '验证截图.png'), full_page=False)
                        print('截图已保存', flush=True)
                        continue
                    if 'placeholder' in command:
                        target = tab.get_by_placeholder(command['placeholder'], exact=True)
                    elif 'role' in command:
                        target = tab.get_by_role(command['role'], name=command.get('name'), exact=True)
                    else:
                        target = tab.get_by_text(command['text'], exact=True)
                    if action == 'fill':
                        target.fill(command['value'])
                    elif action == 'click':
                        target.click()
                    elif action == 'press':
                        target.press(command['key'])
                    elif action == 'check':
                        target.check()
                    print('动作已执行；请再次读取 snapshot 核对结果。', flush=True)
                except Exception as error:
                    print(type(error).__name__ + ': ' + str(error).split('Call log:')[0], flush=True)
        finally:
            context.close()
            browser.close()
