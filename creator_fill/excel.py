from __future__ import annotations

import hashlib
import os
import tempfile
from datetime import datetime
from pathlib import Path
import openpyxl

NAME_HEADERS = {'达人名称', '达人昵称', '昵称', '达人', '名称'}
PLACEHOLDERS = {'-', '--', '暂无', '未知', '待补充', 'N/A', 'null'}


def kind(value, formula=False):
    if formula or (isinstance(value, str) and value.startswith('=')):
        return '公式'
    if value is None or value == '':
        return '空白'
    if isinstance(value, str) and value.strip() in PLACEHOLDERS:
        return '占位符'
    return '已有值'


def fingerprint(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class ExcelFile:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.sha = fingerprint(self.path)
        self.legacy = self.path.suffix.lower() == '.xls'
        if self.legacy:
            import xlrd
            self.book = xlrd.open_workbook(str(self.path), formatting_info=True)
            self.sheets = self.book.sheet_names()
            from .xls_meta import formula_cells
            self.formulas = formula_cells(self.path, self.sheets)
        elif self.path.suffix.lower() == '.xlsx':
            self.book = openpyxl.load_workbook(self.path, data_only=False)
            self.sheets = self.book.sheetnames
            self.formulas = {s: {(c.row, c.column) for row in self.book[s] for c in row if c.data_type == 'f'} for s in self.sheets}
        else:
            raise ValueError('仅支持 .xls 和 .xlsx 文件')
        if fingerprint(self.path) != self.sha:
            raise ValueError('读取期间原文件发生变化，请关闭编辑后重新分析')

    def values(self, sheet):
        if self.legacy:
            ws = self.book.sheet_by_name(sheet)
            return [ws.row_values(r) for r in range(ws.nrows)]
        return [list(row) for row in self.book[sheet].values]

    def analyze(self, sheet):
        rows = self.values(sheet)
        if not rows:
            raise ValueError('工作表为空')
        # Strong nickname labels take precedence; otherwise suggest the densest early row.
        scored = [(sum(str(v).strip() in NAME_HEADERS for v in row) * 1000
                   + sum(v is not None and v != '' for v in row), i)
                  for i, row in enumerate(rows[:50])]
        header = max(scored, key=lambda x: (x[0], -x[1]))[1]
        start = header + 1
        while start < min(len(rows), header + 6):
            row = rows[start]
            # Instruction bands contain parenthesized examples and export instructions.
            instructions = sum(isinstance(v, str) and any(t in v for t in ('（下拉', '（姓名）', 'RPA导出', '（达人账号', '（微信号）')) for v in row)
            if instructions < 2:
                break
            start += 1
        return self.describe(sheet, header + 1, start + 1)

    def describe(self, sheet, header, start):
        rows = self.values(sheet)
        if not 1 <= header < start <= len(rows) + 1:
            raise ValueError('表头行和数据起始行无效')
        fields = []
        for c, label in enumerate(rows[header - 1]):
            counts = dict.fromkeys(['空白', '公式', '占位符', '已有值'], 0)
            for number, row in enumerate(rows[start - 1:], start):
                counts[kind(row[c] if c < len(row) else None, (number, c + 1) in self.formulas[sheet])] += 1
            fields.append({'column': c + 1, 'label': str(label or f'未命名列{c+1}'), **counts})
        name = next((f['column'] for f in fields if f['label'].strip() in NAME_HEADERS), 1)
        return {'sheet': sheet, 'header': header, 'start': start, 'name_column': name,
                'rows': max(0, len(rows) - start + 1), 'fields': fields,
                'source_sha256': self.sha, 'legacy': self.legacy}

    def is_blank(self, sheet, row, col, value):
        return kind(value, (row, col) in self.formulas[sheet]) == '空白'

    def export(self, changes, destination):
        destination = Path(destination).resolve()
        if destination == self.path:
            raise ValueError('禁止覆盖原始文件')
        if destination.exists():
            raise FileExistsError('输出文件已存在，请选择新文件名')
        if destination.suffix.lower() != self.path.suffix.lower():
            raise ValueError('结果文件必须与原文件格式一致')
        if fingerprint(self.path) != self.sha:
            raise ValueError('原文件已变化，请重新分析并创建任务')
        if self.legacy:
            from .windows_excel import export_xls
            return export_xls(self.path, destination, changes)
        book = openpyxl.load_workbook(self.path, data_only=False)
        applied = 0
        for sheet, row, col, value in changes:
            cell = book[sheet].cell(row, col)
            if kind(cell.value, cell.data_type == 'f') != '空白' or value is None or value == '':
                continue
            # Web text is always literal text, never an injected Excel formula.
            cell.value = value
            if isinstance(value, str):
                cell.data_type = 's'
            applied += 1
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(suffix='.xlsx', dir=destination.parent)
        os.close(fd)
        try:
            book.save(temp)
            # Exclusive creation protects an existing result from accidental overwrite.
            if os.name == 'nt':
                os.rename(temp, destination)  # Windows rename refuses an existing target.
            else:
                os.link(temp, destination)
        finally:
            Path(temp).unlink(missing_ok=True)
        return applied

    def default_output(self):
        return self.path.with_name(self.path.stem + '_补全_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f') + self.path.suffix)
