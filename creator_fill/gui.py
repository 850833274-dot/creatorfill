from __future__ import annotations
import json
import os
from pathlib import Path
import queue
import sys
import threading
from PySide6.QtCore import QCoreApplication, QEvent, QLockFile, QStandardPaths, QThread, Signal
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget)
from .browser import BrowserSession, UnverifiedAdapter
from .engine import Engine, job_key
from .excel import ExcelFile
from .fields import proposal
from .store import Store
from .adapter import BuyinAdapter
from . import __version__


def export_collected(excel, store, key):
    changes = store.changes(key)
    if not changes:
        return None
    output = excel.default_output()
    count = excel.export(changes, output)
    store.audit(key, str(output) + '.采集明细.csv')
    return output, count


class BrowserWorker(QThread):
    message = Signal(str)
    batch_finished = Signal()

    def __init__(self, profile, channel):
        super().__init__()
        self.profile, self.channel = profile, channel
        self.stop_event = threading.Event()
        self.commands = queue.Queue()
        self.batch_active = False
        self.engine = None
        self.cancel_batch = threading.Event()

    def run(self):
        session = BrowserSession(self.profile, self.channel)
        try:
            session.open()
            self.message.emit('浏览器已打开，请手动登录并进入精选联盟 → 找达人 → 达人广场。')
            while not self.stop_event.is_set():
                if not session.context.pages:
                    break
                try:
                    path, config, db, retry = self.commands.get_nowait()
                except queue.Empty:
                    session.context.pages[0].wait_for_timeout(250)
                    continue
                store = Store(db, recover=True)
                try:
                    self.engine = Engine(ExcelFile(path), config, store, BuyinAdapter(session.context), self.message.emit)
                    if self.cancel_batch.is_set():
                        self.engine.stop()
                    self.engine.run(retry)
                    self.message.emit('本轮处理结束，结果已保存到本机任务数据库，可导出。')
                    try:
                        exported = export_collected(self.engine.excel, store, self.engine.key)
                        if exported:
                            output, count = exported
                            self.message.emit(f'已自动生成结果：{output}；实际回填 {count} 个单元格')
                    except Exception as error:
                        self.message.emit(f'自动导出提示：{error}。采集结果已保存在数据库，可用导出按钮重试。')
                except Exception as error:
                    self.message.emit(f'任务中断：{error}')
                finally:
                    store.close()
                    self.batch_active = False
                    self.engine = None
                    self.batch_finished.emit()
        except Exception as error:
            self.message.emit(f'浏览器错误：{error}')
        finally:
            self.batch_active = False
            self.batch_finished.emit()
            session.close()


class BatchWorker(QThread):
    message = Signal(str)

    def __init__(self, path, config, db, adapter, retry):
        super().__init__()
        self.path, self.config, self.db, self.adapter, self.retry = path, config, db, adapter, retry
        self.engine = None

    def run(self):
        store = Store(self.db, recover=True)
        try:
            self.engine = Engine(ExcelFile(self.path), self.config, store, self.adapter, self.message.emit)
            self.engine.run(self.retry)
            self.message.emit('本轮处理已结束，结果可导出；请查看异常统计。')
        except Exception as error:
            self.message.emit(f'任务未启动或已中断：{error}')
        finally:
            store.close()


class Window(QMainWindow):
    def __init__(self, data_dir=None):
        super().__init__()
        self.setWindowTitle('精选联盟达人补全工作台 ' + __version__)
        self.resize(1160, 850)
        self.data = Path(data_dir or QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
        self.data.mkdir(parents=True, exist_ok=True)
        self.db = self.data / 'tasks.sqlite'
        self.excel = self.info = self.worker = self.browser = None
        self.adapter = BuyinAdapter(None)
        body = QWidget()
        self.setCentralWidget(body)
        layout = QVBoxLayout(body)
        title = QLabel('精选联盟 · 达人信息补全')
        title.setStyleSheet('font-size:24px;font-weight:600;padding:8px 0')
        layout.addWidget(title)
        self.banner = QLabel('已核实列表及详情：粉丝指数、地域、结算总额、播放量中位数、平均件单价、直播场次、带货视频数。仅填真实空白；同名不确定时跳过。XLS 导出需要 Windows + Microsoft Excel。')
        self.banner.setWordWrap(True)
        self.banner.setStyleSheet('background:#fff2d6;color:#694500;padding:12px;border-radius:6px')
        layout.addWidget(self.banner)
        row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setPlaceholderText('选择原始 .xls / .xlsx 文件；原文件始终保留')
        self.path.setReadOnly(True)
        select = QPushButton('选择 Excel')
        select.clicked.connect(self.choose)
        row.addWidget(self.path, 1)
        row.addWidget(select)
        layout.addLayout(row)
        settings = QHBoxLayout()
        self.sheet, self.names, self.uid, self.douyin = [QComboBox() for _ in range(4)]
        self.header, self.start = QSpinBox(), QSpinBox()
        for spin in (self.header, self.start):
            spin.setRange(1, 1048576)
        self.interval = QSpinBox()
        self.interval.setRange(3, 300)
        self.interval.setValue(8)
        self.retries = QSpinBox()
        self.retries.setRange(1, 3)
        self.retries.setValue(2)
        for label, widget in [('工作表', self.sheet), ('表头行', self.header), ('数据起始行', self.start), ('昵称列', self.names)]:
            settings.addWidget(QLabel(label))
            settings.addWidget(widget)
        refresh = QPushButton('重新分析')
        refresh.clicked.connect(self.reanalyze)
        settings.addWidget(refresh)
        layout.addLayout(settings)
        self.sheet.currentTextChanged.connect(self.sheet_changed)
        self.summary = QLabel('尚未选择文件')
        layout.addWidget(self.summary)
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(['Excel 列', '字段名称', '已有值', '空白', '占位符', '公式', '后台字段映射', '口径/单位说明'])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(7, QHeaderView.Stretch)
        layout.addWidget(self.table, 1)
        row = QHBoxLayout()
        for label, widget in [('达人唯一ID列', self.uid), ('抖音号列', self.douyin), ('查询间隔（秒）', self.interval), ('最多尝试', self.retries)]:
            row.addWidget(QLabel(label))
            row.addWidget(widget)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.channel = QComboBox()
        self.channel.addItem('Microsoft Edge', 'msedge')
        self.channel.addItem('Google Chrome', 'chrome')
        self.persist = QCheckBox('授权在本机保存专用浏览器会话')
        login = QPushButton('打开浏览器登录')
        login.clicked.connect(self.login)
        self.save_mapping = QPushButton('保存映射配置')
        self.save_mapping.clicked.connect(self.export_mapping)
        load = QPushButton('加载映射配置')
        load.clicked.connect(self.load_mapping)
        for w in (self.channel, self.persist, login, self.save_mapping, load):
            row.addWidget(w)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.buttons = {}
        for name, callback in [('开始', lambda: self.run_batch(False)), ('暂停', self.pause), ('继续', self.resume),
                               ('安全停止', self.stop), ('仅重试失败', lambda: self.run_batch(True)),
                               ('导出结果', self.export_result), ('导出异常', self.export_errors)]:
            btn = QPushButton(name)
            btn.clicked.connect(callback)
            self.buttons[name] = btn
            row.addWidget(btn)
        layout.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setValue(0)
        self.progress.setFormat('尚未开始')
        layout.addWidget(self.progress)
        self.logs = QPlainTextEdit()
        self.logs.setReadOnly(True)
        self.logs.setMaximumBlockCount(1500)
        self.logs.setMaximumHeight(150)
        layout.addWidget(self.logs)
        self.log(f'程序版本：{__version__}；任务和会话目录：{self.data}')
        self.stats_label = QLabel('处理统计：尚无运行记录')
        layout.addWidget(self.stats_label)
        self.setup_widgets = [select, refresh, load, self.save_mapping, self.sheet, self.names,
                              self.uid, self.douyin, self.header, self.start, self.interval,
                              self.retries, self.table, self.channel, self.persist]

    def log(self, text):
        from datetime import datetime
        self.logs.appendPlainText(datetime.now().strftime('%H:%M:%S ') + text)
        with open(self.data / '运行日志.log', 'a', encoding='utf-8') as file:
            file.write(datetime.now().isoformat() + ' ' + text + '\n')
        if hasattr(self, 'stats_label') and self.info:
            store = Store(self.db)
            try:
                stats = store.stats(job_key(self.excel.sha, self.config()))
                total = sum(stats.values())
                self.stats_label.setText('处理统计：' + (' · '.join(f'{k} {v}' for k, v in stats.items()) or '尚无运行记录'))
                self.progress.setMaximum(max(1, self.info['rows']))
                self.progress.setValue(total)
                self.progress.setFormat(f'已处理 {total} 行 / 数据范围 {self.info["rows"]} 行')
            except ValueError:
                pass
            finally:
                store.close()

    def error(self, error):
        self.log(str(error))
        QMessageBox.warning(self, '操作提示', str(error))

    def busy(self):
        return self.worker is not None and self.worker.isRunning() and self.worker.batch_active

    def batch_finished(self):
        for widget in self.setup_widgets:
            widget.setEnabled(True)
        self.log('任务状态已保存；可导出、重试或重新开始续跑')

    def choose(self):
        if self.busy():
            return self.error('请先安全停止任务')
        path, _ = QFileDialog.getOpenFileName(self, '选择 Excel', '', 'Excel 文件 (*.xls *.xlsx)')
        if path:
            self.open_file(path)

    def open_file(self, path):
        try:
            self.excel = ExcelFile(path)
            self.path.setText(str(self.excel.path))
            self.sheet.blockSignals(True)
            self.sheet.clear()
            self.sheet.addItems(self.excel.sheets)
            self.sheet.blockSignals(False)
            self.sheet_changed(self.sheet.currentText())
        except Exception as error:
            self.error(error)

    def sheet_changed(self, sheet):
        if not self.excel or not sheet:
            return
        try:
            self.info = self.excel.analyze(sheet)
            self.header.setValue(self.info['header'])
            self.start.setValue(self.info['start'])
            self.populate()
        except Exception as error:
            self.table.setRowCount(0)
            self.info = None
            self.summary.setText(str(error))

    def reanalyze(self):
        if self.excel:
            try:
                self.info = self.excel.describe(self.sheet.currentText(), self.header.value(), self.start.value())
                self.populate()
            except Exception as error:
                self.error(error)

    def populate(self):
        info = self.info
        for combo in (self.names, self.uid, self.douyin):
            combo.clear()
        self.uid.addItem('不使用', None)
        self.douyin.addItem('不使用', None)
        self.table.setRowCount(len(info['fields']))
        for i, f in enumerate(info['fields']):
            for combo in (self.names, self.uid, self.douyin):
                combo.addItem(f"{f['column']} · {f['label'].replace(chr(10), '')}", f['column'])
            for c, text in enumerate([f['column'], f['label'], f['已有值'], f['空白'], f['占位符'], f['公式']]):
                self.table.setItem(i, c, QTableWidgetItem(str(text)))
            mapping = QComboBox()
            mapping.addItem('不补充', '')
            p = proposal(f['label'])
            if p:
                if p[0] not in self.adapter.fields:
                    mapping.addItem('未支持：' + p[0], p[0])
            for key, label in self.adapter.fields.items():
                mapping.addItem(label, key)
            default = p[0] if p and p[0] in self.adapter.fields else None
            if default:
                mapping.setCurrentIndex(mapping.findData(default))
            if '公式' in f['label']:
                mapping.setEnabled(False)
            self.table.setCellWidget(i, 6, mapping)
            self.table.setItem(i, 7, QTableWidgetItem(p[1] if p else ('保护列' if '公式' in f['label'] else '默认保留，不做业务推测')))
        self.names.setCurrentIndex(self.names.findData(info['name_column']))
        for f in info['fields']:
            if f['label'] in ('平台账号ID', '抖音号'):
                self.douyin.setCurrentIndex(self.douyin.findData(f['column']))
        rows = self.excel.values(info['sheet'])[info['start'] - 1:]
        active = sum(len(r) >= info['name_column'] and r[info['name_column']-1] not in ('', None) for r in rows)
        self.summary.setText(f"{info['sheet']} · 数据范围 {info['rows']} 行 · 有昵称 {active} 行 · 完整度含空昵称行；已有值、占位符和公式均保留")
        self.log(f"已分析 {info['sheet']}：表头 {info['header']}，数据起始 {info['start']}")

    def config(self):
        if not self.info:
            raise ValueError('请先选择有数据的工作表')
        if (self.header.value(), self.start.value()) != (self.info['header'], self.info['start']):
            raise ValueError('行号已修改，请先点击重新分析')
        mapping = {str(f['column']): self.table.cellWidget(i, 6).currentData()
                   for i, f in enumerate(self.info['fields']) if self.table.cellWidget(i, 6).currentData()}
        regions = [int(col) for col, key in mapping.items() if key == 'region']
        return {'sheet': self.info['sheet'], 'header': self.header.value(), 'start': self.start.value(),
                'name_column': self.names.currentData(), 'creator_id': self.uid.currentData(),
                'douyin_id': self.douyin.currentData(), 'interval': self.interval.value(), 'retries': self.retries.value(),
                'mapping': mapping, 'auxiliary': {'region': regions[0]} if len(regions) == 1 else {}}

    def export_mapping(self):
        try:
            config = self.config()
            path, _ = QFileDialog.getSaveFileName(self, '保存映射', '字段映射.json', '配置 (*.json)')
            if path:
                Path(path).write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding='utf-8')
        except Exception as error:
            self.error(error)

    def load_mapping(self):
        if not self.excel:
            return self.error('请先选择 Excel')
        path, _ = QFileDialog.getOpenFileName(self, '加载映射', '', '配置 (*.json)')
        if not path:
            return
        try:
            config = json.loads(Path(path).read_text(encoding='utf-8'))
            self.sheet.setCurrentText(config['sheet'])
            self.header.setValue(int(config['header']))
            self.start.setValue(int(config['start']))
            self.reanalyze()
            for combo, key in [(self.names, 'name_column'), (self.uid, 'creator_id'), (self.douyin, 'douyin_id')]:
                combo.setCurrentIndex(max(0, combo.findData(config.get(key))))
            for i, f in enumerate(self.info['fields']):
                combo = self.table.cellWidget(i, 6)
                index = combo.findData(config.get('mapping', {}).get(str(f['column']), ''))
                if index < 0:
                    raise ValueError('配置包含当前不可用的后台字段，请重新核对')
                combo.setCurrentIndex(index)
            self.interval.setValue(int(config.get('interval', 8)))
            self.retries.setValue(int(config.get('retries', 2)))
            self.log('映射已加载；仍须实际页面验证，配置不能解除采集门禁')
        except Exception as error:
            self.error(error)

    def login(self):
        if self.browser and self.browser.isRunning():
            return self.error('登录浏览器已打开')
        profile = self.data / 'browser-profile' if self.persist.isChecked() else None
        self.browser = BrowserWorker(profile, self.channel.currentData())
        self.browser.message.connect(self.log)
        self.browser.batch_finished.connect(self.batch_finished)
        self.browser.start()

    def run_batch(self, retry):
        try:
            if self.busy():
                raise ValueError('已有任务正在运行')
            config = self.config()
            if not self.adapter.verified:
                raise ValueError('实际页面适配尚未验证')
            if not self.browser or not self.browser.isRunning():
                raise ValueError('请先打开浏览器并手动登录、进入达人广场')
            unsupported = set(config['mapping'].values()) - set(self.adapter.fields)
            if unsupported:
                raise ValueError('存在尚未支持的字段，请改为不补充：' + '、'.join(unsupported))
            self.worker = self.browser
            self.worker.cancel_batch.clear()
            self.worker.batch_active = True
            self.worker.commands.put((self.excel.path, config, self.db, retry))
            for widget in self.setup_widgets:
                widget.setEnabled(False)
            self.log('任务已提交；当前达人及每行状态将在日志中显示')
        except Exception as error:
            self.error(error)

    def pause(self):
        if self.busy() and self.worker.engine:
            self.worker.engine.pause()
            self.log('已请求暂停，当前可见页面操作完成后暂停')

    def resume(self):
        if self.busy() and self.worker.engine:
            self.worker.engine.resume()
            self.log('已继续')
        elif not self.busy():
            self.run_batch(False)

    def stop(self):
        if self.busy():
            self.worker.cancel_batch.set()
            if self.worker.engine:
                self.worker.engine.stop()
            self.log('已请求安全停止，已采集字段保留在任务数据库')

    def export_result(self):
        self.export(False)

    def export_errors(self):
        self.export(True)

    def export(self, errors):
        store = None
        try:
            if self.busy():
                raise ValueError('请先安全停止，再导出一致的结果')
            config = self.config()
            key = job_key(self.excel.sha, config)
            store = Store(self.db)
            changes = store.changes(key)
            if not errors and not changes:
                raise ValueError('当前任务没有已采集数据；尚未生成补全结果')
            default = str(self.excel.default_output()) if not errors else '异常记录.csv'
            path, _ = QFileDialog.getSaveFileName(self, '导出异常' if errors else '导出结果', default)
            if path:
                if errors:
                    store.export_errors(key, path)
                else:
                    count = self.excel.export(changes, path)
                    store.audit(key, str(path) + '.采集明细.csv')
                    self.log(f'实际回填 {count} 个原始空白单元格：{path}')
        except Exception as error:
            self.error(error)
        finally:
            if store:
                store.close()

    def closeEvent(self, event):
        if self.busy():
            self.stop()
            self.error('正在安全停止，请待本轮结束后关闭')
            event.ignore()
            return
        if self.browser and self.browser.isRunning():
            self.browser.stop_event.set()
            if not self.browser.wait(3000):
                self.error('浏览器正在关闭，请稍后再次关闭窗口')
                event.ignore()
                return
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setOrganizationName('CreatorFill')
    app.setApplicationName('CreatorFill')
    data = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
    data.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(data / 'application.lock'))
    if not lock.tryLock(100):
        QMessageBox.warning(None, '已在运行', '工作台已打开，请使用原有窗口')
        return 1
    window = Window(data)
    window.show()
    result = app.exec()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    return result
