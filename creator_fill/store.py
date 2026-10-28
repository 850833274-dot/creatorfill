import csv
import json
import sqlite3
from datetime import datetime, timezone


def now():
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path, recover=False):
        self.db = sqlite3.connect(path)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, config TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS records(job TEXT, row INTEGER, status TEXT, detail TEXT, updated TEXT,
          PRIMARY KEY(job,row));
        CREATE TABLE IF NOT EXISTS fields(job TEXT,row INTEGER,sheet TEXT,col INTEGER,value TEXT,
          source TEXT,collected TEXT,status TEXT, PRIMARY KEY(job,row,sheet,col));
        CREATE TABLE IF NOT EXISTS logs(time TEXT,job TEXT,message TEXT);
        ''')
        if 'metadata' not in {r[1] for r in self.db.execute('PRAGMA table_info(fields)')}:
            self.db.execute("ALTER TABLE fields ADD COLUMN metadata TEXT DEFAULT '{}'")
        if recover:
            self.db.execute("UPDATE records SET status='待处理',detail='上次运行中断，等待恢复' WHERE status='处理中'")
        self.db.commit()

    def job(self, key, config):
        self.db.execute('INSERT OR IGNORE INTO jobs VALUES(?,?)', (key, json.dumps(config, ensure_ascii=False)))
        self.db.commit()

    def status(self, job, row):
        hit = self.db.execute('SELECT status FROM records WHERE job=? AND row=?', (job, row)).fetchone()
        return hit[0] if hit else '待处理'

    def mark(self, job, row, status, detail=''):
        self.db.execute('INSERT OR REPLACE INTO records VALUES(?,?,?,?,?)', (job, row, status, detail, now()))
        self.db.commit()

    def save_fields(self, job, row, sheet, values, source, metadata=None, status='已采集'):
        with self.db:
            for col, value in values.items():
                sql = 'INSERT OR REPLACE' if status == '已采集' else 'INSERT OR IGNORE'
                self.db.execute(sql + ' INTO fields VALUES(?,?,?,?,?,?,?,?,?)',
                                (job, row, sheet, col, json.dumps(value, ensure_ascii=False), source, now(), status,
                                 json.dumps((metadata or {}).get(col, {}), ensure_ascii=False)))

    def changes(self, job):
        return [(s, r, c, json.loads(v)) for s, r, c, v in self.db.execute(
            "SELECT sheet,row,col,value FROM fields WHERE job=? AND status='已采集'", (job,))]

    def log(self, job, message):
        self.db.execute('INSERT INTO logs VALUES(?,?,?)', (now(), job, message))
        self.db.commit()

    def stats(self, job):
        return dict(self.db.execute('SELECT status,count(*) FROM records WHERE job=? GROUP BY status', (job,)))

    def audit(self, job, path):
        with open(path, 'w', encoding='utf-8-sig', newline='') as file:
            writer = csv.writer(file)
            writer.writerow(['工作表', '行号', '列号', '值', '来源', '采集时间UTC', '状态', '原始值与口径/匹配证据'])
            for sheet, row, col, value, source, date, status, metadata in self.db.execute(
                    'SELECT sheet,row,col,value,source,collected,status,metadata FROM fields WHERE job=?', (job,)):
                value = json.loads(value)
                if isinstance(value, str) and value.startswith(('=', '+', '-', '@')):
                    value = "'" + value
                writer.writerow([sheet, row, col, value, source, date, status, metadata])

    def export_errors(self, job, path):
        with open(path, 'w', encoding='utf-8-sig', newline='') as file:
            writer = csv.writer(file)
            writer.writerow(['Excel行号', '状态', '说明', '时间'])
            for row in self.db.execute("SELECT row,status,detail,updated FROM records WHERE job=? AND status NOT IN ('完成','无待补充字段')", (job,)):
                writer.writerow(["'" + v if isinstance(v, str) and v.startswith(('=', '+', '-', '@')) else v for v in row])

    def close(self):
        self.db.close()
