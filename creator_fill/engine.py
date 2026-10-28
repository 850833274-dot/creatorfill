import hashlib
import json
import threading
import time
from .excel import kind
from .matching import match
from .browser import HumanRequired, StructureChanged
from .adapter import ReviewRequired


def job_key(sha, config):
    identity = {k: v for k, v in config.items() if k not in ('interval', 'retries', 'only_rows')}
    return hashlib.sha256((sha + json.dumps(identity, sort_keys=True, ensure_ascii=False)).encode()).hexdigest()


def identifier(value):
    if value is None or value == '':
        return ''
    if isinstance(value, float):
        if not value.is_integer() or abs(value) >= 10**15:
            raise ValueError('数字ID可能已损失精度，请人工核对并改为文本格式')
        return str(int(value))
    return str(value).strip()


class Engine:
    def __init__(self, excel, config, store, adapter, emit=lambda message: None):
        self.excel, self.config, self.store, self.adapter, self.emit = excel, config, store, adapter, emit
        self.key = job_key(excel.sha, config)
        store.job(self.key, config)
        self.emit = lambda message: (store.log(self.key, message), emit(message))
        if hasattr(adapter, 'emit'):
            adapter.emit = self.emit
        self.stop_event = threading.Event()
        self.resume_event = threading.Event()
        self.resume_event.set()
        if hasattr(adapter, 'checkpoint'):
            adapter.checkpoint = self.checkpoint

    def pause(self):
        self.resume_event.clear()

    def resume(self):
        self.resume_event.set()

    def stop(self):
        self.stop_event.set()
        self.resume_event.set()

    def checkpoint(self, seconds=0):
        end = time.monotonic() + seconds
        while not self.stop_event.is_set():
            if self.resume_event.wait(.1) and time.monotonic() >= end:
                return not self.stop_event.is_set()
        return False

    def run(self, retry_failed=False):
        if not self.adapter.verified:
            raise StructureChanged('实际页面尚未验证，禁止启动批量采集')
        cfg = self.config
        mappings = {int(k): v for k, v in cfg['mapping'].items() if v}
        if not mappings or any(v not in self.adapter.fields for v in mappings.values()):
            raise ValueError('请确认已验证的字段映射')
        headers = self.excel.values(cfg['sheet'])[cfg['header']-1]
        if any(c < 1 or c > len(headers) or '公式' in str(headers[c-1]) for c in mappings):
            raise ValueError('禁止回填公式保护列或无效列')
        for number, row in enumerate(self.excel.values(cfg['sheet']), 1):
            if number < cfg['start']:
                continue
            if cfg.get('only_rows') and number not in cfg['only_rows']:
                continue
            if not self.checkpoint():
                break
            status = self.store.status(self.key, number)
            if status in ('完成', '无待补充字段'):
                continue
            if retry_failed and status not in ('失败', '未找到', '待人工确认', '数据缺失'):
                continue
            def cell(col):
                return row[col - 1] if col <= len(row) else None
            targets = {c: f for c, f in mappings.items() if self.excel.is_blank(cfg['sheet'], number, c, cell(c))}
            if not targets:
                self.store.mark(self.key, number, '无待补充字段')
                continue
            record = {'name': cell(cfg['name_column']) or ''}
            record['auxiliary'] = {key: cell(col) for key, col in cfg.get('auxiliary', {}).items() if cell(col) not in (None, '')}
            try:
                for key in ('creator_id', 'douyin_id'):
                    record[key] = identifier(cell(cfg[key])) if cfg.get(key) else ''
            except ValueError as error:
                self.store.mark(self.key, number, '待人工确认', str(error))
                continue
            if not any(record.get(k) for k in ('name', 'creator_id', 'douyin_id')):
                self.store.mark(self.key, number, '待人工确认', '缺少名称或唯一标识')
                continue
            self.store.mark(self.key, number, '处理中')
            self.emit(f'第 {number} 行：{record["name"]}')
            try:
                for attempt in range(min(3, max(1, cfg.get('retries', 2)))):
                    try:
                        candidates = self.adapter.search(record)
                        status, candidate = match(record, candidates)
                        if candidate and record.get('douyin_id') and candidate.name.strip() != str(record['name']).strip():
                            self.emit(f'抖音号唯一匹配：原昵称“{record["name"]}”→页面昵称“{candidate.name}”，按账号继续采集')
                        if candidate and hasattr(self.adapter, 'enrich'):
                            if not self.checkpoint():
                                raise InterruptedError('安全停止')
                            candidate = self.adapter.enrich(candidate, set(targets.values()), self.checkpoint)
                        break
                    except (HumanRequired, StructureChanged):
                        raise
                    except (TimeoutError, ConnectionError):
                        if attempt + 1 >= min(3, max(1, cfg.get('retries', 2))):
                            raise
                        self.emit(f'第 {number} 行第 {attempt + 1} 次查询未完成，准备重试')
                        if not self.checkpoint(cfg.get('interval', 5)):
                            return
                if candidate:
                    if not self.checkpoint():
                        self.store.mark(self.key, number, '待处理', '已安全停止，尚未采集详情')
                        return
                    if not candidate.source.startswith('https://'):
                        raise ValueError('采集结果缺少有效来源 URL')
                    values = {col: candidate.fields[field] for col, field in targets.items()
                              if candidate.fields.get(field) not in (None, '')}
                    missing = {col: None for col in targets if col not in values}
                    common = {k: v for k, v in candidate.evidence.items() if k != 'field_evidence'}
                    for col in targets:
                        evidence = candidate.evidence.get('field_evidence', {}).get(targets[col], {})
                        source = evidence.get('source_url', candidate.source)
                        if not source.startswith('https://'):
                            raise ValueError('字段缺少有效来源 URL')
                        metadata = {col: {'field': targets[col], **common, **evidence}}
                        self.store.save_fields(self.key, number, cfg['sheet'],
                            {col: values[col] if col in values else None}, source, metadata,
                            '已采集' if col in values else '页面缺失')
                    status = '完成' if len(values) == len(targets) else '数据缺失'
                detail = ''
                if not candidate and candidates:
                    if len(candidates) == 1 and candidates[0].name.strip() != str(record.get('name', '')).strip():
                        detail = f'表格昵称“{record.get("name", "")}”与页面昵称“{candidates[0].name}”不一致，未打开详情，请人工核对身份'
                    else:
                        detail = '检索结果无法通过唯一身份和辅助字段核验，未打开详情'
                self.store.mark(self.key, number, status, detail)
                self.emit(f'第 {number} 行：{status}' + ('；' + detail if detail else ''))
            except ReviewRequired as error:
                self.store.mark(self.key, number, '待人工确认', str(error))
                self.emit(f'第 {number} 行待确认：{error}')
            except InterruptedError:
                self.store.mark(self.key, number, '待处理', '安全停止，当前行等待下次核验')
                return
            except (HumanRequired, StructureChanged) as error:
                self.store.mark(self.key, number, '待人工处理', str(error))
                self.emit(str(error))
                self.pause()
                # This row must be tried again after manual handling, never silently skipped.
                if self.checkpoint():
                    return self.run(False)
                return
            except Exception as error:
                self.store.mark(self.key, number, '失败', str(error))
                self.emit(f'第 {number} 行失败：{error}')
            if not self.checkpoint(max(1, cfg.get('interval', 5))):
                break
