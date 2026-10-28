"""Native Excel preserves legacy formulas, drawings, hyperlinks and validation."""
import os
from pathlib import Path
import shutil
import tempfile


def export_xls(source, destination, changes):
    if os.name != 'nt':
        raise RuntimeError('XLS 原样回填需要 Windows 和已安装的 Microsoft Excel；当前可分析，导出请在 Windows 执行')
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    app = book = None
    applied = 0
    try:
        with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
            copy = Path(folder) / 'result.xls'
            shutil.copyfile(source, copy)
            app = win32com.client.DispatchEx('Excel.Application')
            app.Visible = False
            app.DisplayAlerts = False
            app.AutomationSecurity = 3
            app.AskToUpdateLinks = False
            book = app.Workbooks.Open(str(copy), UpdateLinks=0, ReadOnly=False)
            if book.ReadOnly:
                raise PermissionError('结果副本处于只读状态，请关闭占用文件后重试')
            for sheet, row, col, value in changes:
                cell = book.Worksheets(sheet).Cells(row, col)
                if cell.MergeCells and (cell.MergeArea.Row != row or cell.MergeArea.Column != col):
                    continue
                if cell.HasFormula or cell.Value2 not in (None, '') or value in (None, ''):
                    continue
                if isinstance(value, str):
                    cell.Value2 = "'" + value
                else:
                    cell.Value2 = value
                applied += 1
            book.Save()
            book.Close(SaveChanges=False)
            book = None
            os.rename(copy, destination)
        return applied
    finally:
        if book is not None:
            book.Close(SaveChanges=False)
        if app is not None:
            app.Quit()
        pythoncom.CoUninitialize()
