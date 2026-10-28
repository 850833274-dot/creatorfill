"""Read-only source analysis. Does not create or alter Excel workbooks."""
import argparse
import csv
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from creator_fill.excel import ExcelFile, kind
from creator_fill.fields import proposal
from creator_fill.adapter import BuyinAdapter


def analyze(path, output):
    excel = ExcelFile(path)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    reports = []
    for sheet in excel.sheets:
        if not excel.values(sheet):
            reports.append({'sheet': sheet, 'empty': True})
            continue
        info = excel.analyze(sheet)
        rows = excel.values(sheet)
        nc = info['name_column'] - 1
        active = [(n, r) for n, r in enumerate(rows, 1) if n >= info['start'] and len(r) > nc and r[nc] not in ('', None)]
        names = [str(r[nc]).strip() for _, r in active]
        info['record_count'] = len(active)
        info['blank_name_rows'] = info['rows'] - len(active)
        info['duplicate_name_records'] = len(names) - len(set(names))
        for f in info['fields']:
            f['record_counts'] = dict.fromkeys(['空白', '公式', '占位符', '已有值'], 0)
            for n, row in active:
                c = f['column']
                f['record_counts'][kind(row[c-1] if len(row) >= c else None, (n, c) in excel.formulas[sheet])] += 1
            p = proposal(f['label'])
            f['proposal'] = {'key': p[0], 'meaning': p[1], 'verified': p[0] in BuyinAdapter.fields} if p else None
            f['protected'] = '公式' in f['label']
        reports.append(info)
    (output / '字段分析.json').write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding='utf-8')
    mapping = {'source_sha256': excel.sha, 'verified': '见每个字段的verified状态', 'sheets': [
        {'sheet': r['sheet'], 'header': r['header'], 'start': r['start'], 'name_column': r['name_column'],
         'mapping': {str(f['column']): f['proposal'] for f in r['fields'] if f['proposal']}}
        for r in reports if not r.get('empty')]}
    (output / '建议字段映射.json').write_text(json.dumps(mapping, ensure_ascii=False, indent=2), encoding='utf-8')
    lines = ['# 原始 Excel 字段分析', '', f'源文件 SHA-256：`{excel.sha}`', '',
             '本报告只读分析原文件。已核对列表及详情页的八项字段映射；四项详情指标的路径、筛选口径见 docs/详情字段验证.md。单位及用户确认见使用说明。', '']
    with open(output / '字段完整度.csv', 'w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['工作表', '列号', '字段', '记录非空', '记录空白', '占位符', '公式', '建议口径', '后台已验证'])
        for r in reports:
            if r.get('empty'):
                lines += [f"{r['sheet']}：空工作表。", '']
                continue
            lines += [f"{r['sheet']}：表头第 {r['header']} 行，真实数据从第 {r['start']} 行开始；有昵称记录 {r['record_count']} 条，空昵称行 {r['blank_name_rows']} 行，重复昵称超出唯一昵称 {r['duplicate_name_records']} 条。", '',
                      '|列|字段|已有值|空白|占位符|公式|候选口径/保护|', '|---|---|---:|---:|---:|---:|---|']
            for f in r['fields']:
                if f['label'].startswith('未命名列'):
                    continue
                c = f['record_counts']
                p = f['proposal']['meaning'] if f['proposal'] else ('保护，禁止回填' if f['protected'] else '内部业务字段，默认不采集')
                label = f['label'].replace('\n', '')
                lines.append(f"|{f['column']}|{label}|{c['已有值']}|{c['空白']}|{c['占位符']}|{c['公式']}|{p}|")
                writer.writerow([r['sheet'], f['column'], label, c['已有值'], c['空白'], c['占位符'], c['公式'], p,
                                 '是' if f['proposal'] and f['proposal']['verified'] else '否'])
            lines += ['', '“已有值”与占位符、公式分开计数，三者默认均不覆盖。XLS 中已解析 BIFF8 FORMULA 地址，未解释或重算公式。', '']
    (output / '字段分析报告.md').write_text('\n'.join(lines), encoding='utf-8')
    print(json.dumps([{k: v for k, v in r.items() if k != 'fields'} for r in reports], ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('path')
    parser.add_argument('--output', default='reports')
    args = parser.parse_args()
    analyze(args.path, args.output)
