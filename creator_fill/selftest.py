"""Exercise the shipped binary without user files, login, or network requests."""
import json
import os
from pathlib import Path
import platform
import tempfile
import traceback


def run(report_path):
    from . import __version__
    report = {'version': __version__, 'system': platform.system(),
              'machine': platform.machine(), 'checks': {}, 'ok': False,
              'limitations': ['Real platform login and collection require manual acceptance.',
                              'Excel COM XLS export requires installed Microsoft Excel.']}
    try:
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        from .gui import Window, export_collected
        from .excel import ExcelFile, fingerprint
        from .store import Store
        from .detail import metric_value
        import openpyxl
        from playwright.sync_api import sync_playwright

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory(prefix='CreatorFill-') as folder:
            root = Path(folder)
            source = root / '测试原表.xlsx'
            book = openpyxl.Workbook()
            book.active.append(['达人昵称', '近30天直播场数', '已有值', '公式'])
            book.active.append(['自检样本', None, 0, '=1+1'])
            book.save(source)
            original = fingerprint(source)
            window = Window(root / 'state')
            window.open_file(source)
            assert window.config()['mapping'] == {'2': 'lives_30d'}
            window.show()
            app.processEvents()
            assert window.isVisible()
            window.close()
            report['checks']['gui_and_chinese_path'] = True
            store = Store(root / 'state.sqlite')
            try:
                store.save_fields('selftest', 2, 'Sheet', {2: 47, 3: 99, 4: 99}, 'https://example.com/selftest')
                output, count = export_collected(ExcelFile(source), store, 'selftest')
                result = openpyxl.load_workbook(output)
                assert count == 1 and result.active['B2'].value == 47
                assert result.active['C2'].value == 0 and result.active['D2'].value == '=1+1'
                result.close()
                assert fingerprint(source) == original
                assert Path(str(output) + '.采集明细.csv').is_file()
            finally:
                store.close()
            report['checks']['sqlite_xlsx_export_formula_and_source_protection'] = True
            assert metric_value('4.63万') == 46300
            assert metric_value('¥18.8', money=True) == 18.8
            report['checks']['metric_units'] = True
            with sync_playwright() as runtime:
                browser = None
                for channel in ('msedge', 'chrome'):
                    try:
                        browser = runtime.chromium.launch(channel=channel, headless=True)
                        break
                    except Exception:
                        continue
                if browser is None:
                    raise RuntimeError('Install Microsoft Edge or Google Chrome for browser self-test')
                page = browser.new_page()
                page.set_content('<div id="ready">CreatorFill browser ready</div>')
                assert page.locator('#ready').inner_text() == 'CreatorFill browser ready'
                browser.close()
            report['checks']['bundled_playwright_driver_and_local_browser'] = True
            if os.name == 'nt':
                import pythoncom
                import win32com.client
                pythoncom.CoInitialize()
                pythoncom.CoUninitialize()
                report['checks']['win32com_imports'] = True
        report['ok'] = True
    except Exception:
        report['error'] = traceback.format_exc()
    target = Path(report_path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return 0 if report['ok'] else 1
