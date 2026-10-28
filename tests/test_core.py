from pathlib import Path
import tempfile
import threading
import time
import unittest
import openpyxl
from openpyxl.styles import PatternFill
from creator_fill.browser import HumanRequired, StructureChanged, UnverifiedAdapter
from creator_fill.engine import Engine, job_key, identifier
from creator_fill.excel import ExcelFile, fingerprint, kind
from creator_fill.matching import Candidate, match
from creator_fill.store import Store
from creator_fill.units import followers


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / 'input.xlsx'
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.title = '达人'
        sheet.append(['标题'])
        sheet.append(['达人昵称', '抖音号', '地域', '公式勿动', '粉丝'])
        sheet.append(['张三', '00123', None, '=IF(1=1,"",1)', None])
        sheet.append(['李四', '00456', '已有地域', None, 0])
        sheet.append(['王五', '00789', '-', None, None])
        sheet['C3'].fill = PatternFill('solid', fgColor='FFFF00')
        sheet['A3'].hyperlink = 'https://example.com/creator'
        sheet.freeze_panes = 'C3'
        sheet.column_dimensions['C'].width = 28
        book.create_sheet('保留')
        book.save(self.source)
        self.excel = ExcelFile(self.source)
        self.store = Store(self.root / 'state.sqlite')
        self.config = {'sheet': '达人', 'header': 2, 'start': 3, 'name_column': 1,
                       'douyin_id': 2, 'creator_id': None, 'mapping': {'3': 'region'}, 'interval': 1, 'retries': 2}

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_analysis(self):
        report = self.excel.analyze('达人')
        self.assertEqual((report['header'], report['start'], report['name_column']), (2, 3, 1))
        self.assertEqual(report['fields'][3]['公式'], 1)
        self.assertEqual(report['fields'][2]['空白'], 1)

    def test_protected_values_and_types(self):
        self.assertEqual(kind(0), '已有值')
        self.assertEqual(kind(' '), '已有值')
        self.assertEqual(kind('-'), '占位符')
        self.assertEqual(kind('=IF(1, "", 2)'), '公式')
        original = fingerprint(self.source)
        output = self.root / 'output.xlsx'
        count = self.excel.export([('达人', 3, 3, '河南'), ('达人', 4, 3, '覆盖'),
                                   ('达人', 5, 3, '覆盖'), ('达人', 3, 4, '覆盖'), ('达人', 4, 5, 123)], output)
        self.assertEqual(count, 1)
        final = openpyxl.load_workbook(output)
        self.assertEqual(final['达人']['C3'].value, '河南')
        self.assertEqual(final['达人']['C3'].fill.fgColor.rgb, '00FFFF00')
        self.assertEqual(final['达人']['A3'].hyperlink.target, 'https://example.com/creator')
        self.assertEqual(final['达人'].freeze_panes, 'C3')
        self.assertEqual(final.sheetnames, ['达人', '保留'])
        self.assertEqual(fingerprint(self.source), original)
        self.assertEqual(final['达人']['D3'].data_type, 'f')

    def test_formula_injection_literal(self):
        output = self.root / 'literal.xlsx'
        self.excel.export([('达人', 3, 3, '=HYPERLINK("https://example.com")')], output)
        self.assertEqual(openpyxl.load_workbook(output)['达人']['C3'].data_type, 's')

    def test_no_overwrite_and_source_change(self):
        with self.assertRaises(ValueError):
            self.excel.export([], self.source)
        output = self.root / 'out.xlsx'
        output.write_text('existing')
        with self.assertRaises(FileExistsError):
            self.excel.export([], output)
        book = openpyxl.load_workbook(self.source)
        book.active['A1'] = 'changed'
        book.save(self.source)
        with self.assertRaises(ValueError):
            self.excel.export([], self.root / 'new.xlsx')

    def test_exact_match_not_ranking(self):
        a = Candidate('张三', douyin_id='00123', fields={'region': '河南'})
        b = Candidate('张三', douyin_id='00999', fields={'region': '北京'})
        self.assertIs(match({'name': '张三', 'douyin_id': '00123'}, [b, a])[1], a)
        self.assertEqual(match({'name': '张三'}, [a, b])[0], '待人工确认')
        self.assertIs(match({'name': '张三', 'auxiliary': {'region': '河南'}}, [a, b])[1], a)
        self.assertEqual(match({'name': '张三', 'douyin_id': 'other'}, [a])[0], '待人工确认')
        self.assertEqual(match({'name': '张三'}, [])[0], '未找到')

    def test_conflicting_ids(self):
        a = Candidate('张三', creator_id='a', douyin_id='x')
        self.assertIsNone(match({'creator_id': 'a', 'douyin_id': 'y'}, [a])[1])

    def test_query_is_not_scraped_id_and_unique_account_allows_rename(self):
        item = Candidate('张三', fields={'region': '河南'}, evidence={'search_id': '00123'})
        self.assertIs(match({'name': '张三', 'douyin_id': '00123'}, [item])[1], item)
        self.assertEqual(item.douyin_id, '')
        self.assertIs(match({'name': '张三旧昵称', 'douyin_id': '00123'}, [item])[1], item)
        self.assertIs(match({'name': '张三', 'douyin_id': '00123', 'auxiliary': {'region': '北京'}}, [item])[1], item)
        self.assertIsNone(match({'name': '张三', 'douyin_id': '00123'}, [item, item])[1])
        item.douyin_id = 'other'
        self.assertIsNone(match({'name': '张三', 'douyin_id': '00123'}, [item])[1])

    def test_units(self):
        self.assertEqual(followers('11.27 万'), 112700)
        self.assertEqual(followers('11.27 万', wan=True), 11.27)
        self.assertEqual(followers('3,622'), 3622)
        for text in ('-', '1-2万', '约1万', '未知'):
            self.assertIsNone(followers(text))

    def test_identifier_precision(self):
        self.assertEqual(identifier(123.0), '123')
        self.assertEqual(identifier('00123'), '00123')
        with self.assertRaises(ValueError):
            identifier(3650849992875860.0)

    def engine(self, adapter):
        engine = Engine(self.excel, self.config, self.store, adapter)
        # Remove real delay in pure fixture tests.
        engine.checkpoint = lambda seconds=0: not engine.stop_event.is_set()
        return engine

    def test_unverified_adapter_blocked(self):
        engine = self.engine(UnverifiedAdapter())
        with self.assertRaises(StructureChanged):
            engine.run()
        self.assertEqual(self.store.changes(engine.key), [])

    def test_batch_checkpoint_and_duplicate_protection(self):
        class Adapter:
            verified = True
            fields = {'region': '地域'}
            calls = 0
            def search(self, record):
                self.calls += 1
                return [Candidate(record['name'], douyin_id=record['douyin_id'], fields={'region': '河南'}, source='https://example.com/visible')]
        adapter = Adapter()
        engine = self.engine(adapter)
        engine.run()
        engine.run()
        self.assertEqual(adapter.calls, 1)
        self.assertEqual(self.store.status(engine.key, 3), '完成')
        self.assertEqual(self.store.status(engine.key, 4), '无待补充字段')
        self.assertEqual(len(self.store.changes(engine.key)), 1)

    def test_missing_data_and_no_results(self):
        class Adapter:
            verified = True
            fields = {'region': '地域'}
            def search(self, record):
                return [Candidate(record['name'], douyin_id=record['douyin_id'], source='https://example.com')]
        engine = self.engine(Adapter())
        engine.run()
        self.assertEqual(self.store.status(engine.key, 3), '数据缺失')
        self.assertEqual(self.store.changes(engine.key), [])

    def test_retries_bounded_and_failed_only(self):
        class Adapter:
            verified = True
            fields = {'region': '地域'}
            calls = 0
            def search(self, record):
                self.calls += 1
                raise TimeoutError('页面超时')
        adapter = Adapter()
        engine = self.engine(adapter)
        engine.run()
        self.assertEqual(adapter.calls, 2)
        self.assertEqual(self.store.status(engine.key, 3), '失败')
        engine.run(retry_failed=True)
        self.assertEqual(adapter.calls, 4)

    def test_crash_recovery(self):
        self.store.mark('job', 8, '处理中')
        self.store.save_fields('job', 7, '达人', {3: '河南'}, 'https://example.com')
        self.store.close()
        self.store = Store(self.root / 'state.sqlite', recover=True)
        self.assertEqual(self.store.status('job', 8), '待处理')
        self.assertEqual(len(self.store.changes('job')), 1)

    def test_speed_change_keeps_checkpoint(self):
        self.assertEqual(job_key(self.excel.sha, self.config), job_key(self.excel.sha, {**self.config, 'interval': 10, 'retries': 3}))

    def test_formula_column_mapping_rejected(self):
        class Adapter:
            verified = True
            fields = {'region': '地域'}
        self.config['mapping'] = {'4': 'region'}
        with self.assertRaises(ValueError):
            self.engine(Adapter()).run()

    def test_pause_and_safe_stop(self):
        engine = self.engine(UnverifiedAdapter())
        del engine.checkpoint
        engine.pause()
        result = []
        thread = threading.Thread(target=lambda: result.append(engine.checkpoint()))
        thread.start()
        time.sleep(.03)
        self.assertTrue(thread.is_alive())
        engine.stop()
        thread.join(1)
        self.assertEqual(result, [False])

    def test_detail_after_match_and_per_field_audit(self):
        class Adapter:
            verified = True
            fields = {'region': '地域', 'item_price': '件单价'}
            enriched = []
            def search(self, record):
                return [Candidate(record['name'], douyin_id=record['douyin_id'],
                                  fields={'region': '河南'}, source='https://example.com/list')]
            def enrich(self, item, requested, checkpoint):
                self.enriched.append(requested)
                item.fields['item_price'] = 18.8
                item.evidence['field_evidence'] = {'item_price': {'source_url': 'https://example.com/detail',
                    'raw_value': '¥18.8', 'period': '近30天', 'commerce_only': None}}
                return item
        self.config['mapping'] = {'3': 'region', '5': 'item_price'}
        adapter = Adapter()
        engine = self.engine(adapter)
        engine.run()
        self.assertEqual(adapter.enriched, [{'region', 'item_price'}, {'item_price'}])
        entries = list(self.store.db.execute('SELECT col,source,metadata FROM fields WHERE job=? AND row=3', (engine.key,)))
        self.assertEqual({c: url for c, url, _ in entries}, {3: 'https://example.com/list', 5: 'https://example.com/detail'})
        self.assertIn('¥18.8', next(m for c, _, m in entries if c == 5))
        output = self.root / 'detail-output.xlsx'
        self.excel.export(self.store.changes(engine.key), output)
        self.assertEqual(openpyxl.load_workbook(output)['达人']['E3'].value, 18.8)

    def test_ambiguous_identity_never_opens_detail(self):
        class Adapter:
            verified = True
            fields = {'region': '地域'}
            def search(self, record):
                return [Candidate('张三', douyin_id='00123'), Candidate('张三', douyin_id='00123')]
            def enrich(self, *args):
                raise AssertionError('未匹配不得打开详情')
        engine = self.engine(Adapter())
        engine.run()
        self.assertEqual(self.store.status(engine.key, 3), '待人工确认')
        self.assertEqual(self.store.changes(engine.key), [])

    def test_renamed_unique_lookup_opens_detail_and_audits_both_names(self):
        class Adapter:
            verified = True
            fields = {'region': '地域'}
            def search(self, record):
                return [Candidate('新昵称', fields={'region': '河南'}, source='https://example.com/profile',
                                  evidence={'search_id': record['douyin_id']})]
            def enrich(self, *args):
                self.opened = True
                return args[0]
        adapter = Adapter()
        self.config['only_rows'] = [3]
        engine = self.engine(adapter)
        engine.run()
        self.assertEqual(self.store.status(engine.key, 3), '完成')
        self.assertTrue(adapter.opened)
        metadata = self.store.db.execute('SELECT metadata FROM fields WHERE job=? AND row=3', (engine.key,)).fetchone()[0]
        self.assertIn('新昵称', metadata)
        self.assertIn('张三', metadata)
        self.assertIn('00123', metadata)


if __name__ == '__main__':
    unittest.main()
