"""Read BIFF8 FORMULA cell addresses without interpreting or evaluating formulas."""
import struct
from xlrd.compdoc import CompDoc


def formula_cells(path, sheet_names):
    data = CompDoc(path.read_bytes()).get_named_stream('Workbook')
    if data is None:
        raise ValueError('不支持此 XLS 流；请用 Excel 另存为 XLSX 后重试')
    positions = []
    pos = 0
    while pos + 4 <= len(data):
        tag, size = struct.unpack_from('<HH', data, pos)
        body = data[pos + 4:pos + 4 + size]
        if tag == 0x85 and len(body) >= 6 and body[5] == 0:
            positions.append(struct.unpack_from('<I', body)[0])
        pos += 4 + size
        if tag == 0x0A:
            break
    if len(positions) != len(sheet_names):
        raise ValueError('无法可靠识别 XLS 工作表公式位置，请转为 XLSX')
    result = {}
    for sheet, pos in zip(sheet_names, positions):
        found = set()
        while pos + 4 <= len(data):
            tag, size = struct.unpack_from('<HH', data, pos)
            if tag == 0x0006 and size >= 6:
                row, col = struct.unpack_from('<HH', data, pos + 4)
                found.add((row + 1, col + 1))
            pos += 4 + size
            if tag == 0x0A:
                break
        result[sheet] = found
    return result
