import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
import tempfile
import unittest
import openpyxl
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QCoreApplication, QEvent
from creator_fill.gui import Window, export_collected
from creator_fill.excel import ExcelFile
from creator_fill.store import Store


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_sheet_selection_mapping_and_protected_columns(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'input.xlsx'
            book = openpyxl.Workbook()
            book.active.append(['达人昵称', '平台账号ID', '粉丝数', '地域（RPA）', '分级（公式勿动）'])
            book.active.append(['张三', '00123', None, None, '=1'])
            book.create_sheet('空表')
            book.save(source)
            window = Window(Path(folder) / 'state')
            window.open_file(source)
            config = window.config()
            self.assertEqual(config['name_column'], 1)
            self.assertEqual(config['douyin_id'], 2)
            self.assertEqual(config['mapping'], {'3': 'followers_wan', '4': 'region'})
            self.assertFalse(window.table.cellWidget(4, 6).isEnabled())
            window.sheet.setCurrentText('空表')
            self.assertIsNone(window.info)
            window.sheet.setCurrentText('Sheet')
            self.assertEqual(window.config()['name_column'], 1)
            window.close()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_automatic_result_and_audit_export(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'input.xlsx'
            book = openpyxl.Workbook()
            book.active.append(['达人昵称', '粉丝数'])
            book.active.append(['样本', None])
            book.save(source)
            store = Store(Path(folder) / 'state.sqlite')
            try:
                store.save_fields('job', 2, 'Sheet', {2: .2091}, 'https://example.com')
                output, count = export_collected(ExcelFile(source), store, 'job')
                self.assertEqual(count, 1)
                self.assertNotEqual(source, output)
                self.assertEqual(openpyxl.load_workbook(output).active['B2'].value, .2091)
                self.assertIsNone(openpyxl.load_workbook(source).active['B2'].value)
                self.assertTrue(Path(str(output) + '.采集明细.csv').exists())
            finally:
                store.close()

    def test_confirmed_detail_fields_default_mapping(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'detail.xlsx'
            book = openpyxl.Workbook()
            book.active.append(['达人昵称', '近30天播放量中位数(RPA)', '平均件单价（RPA）', '近30天直播场数', '近30天带货视频数', '月视频数（RPA）'])
            book.active.append(['样本'])
            book.save(source)
            window = Window(Path(folder) / 'state')
            window.open_file(source)
            self.assertEqual(window.config()['mapping'], {'2': 'play_median_30d', '3': 'item_price',
                '4': 'lives_30d', '5': 'commerce_videos_30d'})
            window.close()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


if __name__ == '__main__':
    unittest.main()
