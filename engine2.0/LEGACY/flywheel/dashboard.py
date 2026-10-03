"""dashboard.py — SQLite滚动性能面板 [v8.3.5: 超额准确率 + 信号归因]"""
import os, sqlite3, json
from pathlib import Path
from datetime import datetime

from harness.logging_setup import get_logger

log = get_logger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS predictions (
    run_id TEXT PRIMARY KEY,
    ts_code TEXT NOT NULL,
    name TEXT,
    forecast_date TEXT NOT NULL,
    verify_date TEXT,
    horizon INTEGER DEFAULT 10,
    price_at_forecast REAL,
    price_at_verify REAL,
    predicted_up_10d INTEGER,
    actual_up INTEGER,
    direction_correct INTEGER,
    chg_pct REAL,
    stars INTEGER,
    total_score REAL,
    struct TEXT,
    cap INTEGER,
    veto_triggered INTEGER,
    tp1_hit INTEGER,
    tp2_hit INTEGER,
    stop_hit INTEGER,
    D1_10d REAL,
    D1_5d REAL,
    D1_1d REAL,
    wr INTEGER,
    cgs REAL,
    D7_label TEXT,
    logged_at TEXT
);

CREATE TABLE IF NOT EXISTS metrics (
    calc_date TEXT NOT NULL,
    metric_name TEXT NOT NULL,
    metric_value REAL,
    window_days INTEGER DEFAULT 30,
    detail TEXT,
    PRIMARY KEY (calc_date, metric_name, window_days)
);

CREATE INDEX IF NOT EXISTS idx_pred_date ON predictions(forecast_date);
CREATE INDEX IF NOT EXISTS idx_pred_ts ON predictions(ts_code);
CREATE INDEX IF NOT EXISTS idx_pred_correct ON predictions(direction_correct);
CREATE INDEX IF NOT EXISTS idx_pred_stars ON predictions(stars);
CREATE INDEX IF NOT EXISTS idx_pred_horizon ON predictions(horizon);
"""


class Dashboard:
    def __init__(self, db_path: str = None):
        if db_path is None:
            db_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'dashboard.db')
        self._db = db_path
        Path(os.path.dirname(db_path)).mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self._db) as conn:
            conn.executescript(SCHEMA)
        # Migration: add horizon column if missing
        try:
            with sqlite3.connect(self._db) as conn:
                conn.execute("ALTER TABLE predictions ADD COLUMN horizon INTEGER DEFAULT 10")
        except sqlite3.OperationalError:
            pass  # column already exists
        try:
            with sqlite3.connect(self._db) as conn:
                conn.execute("ALTER TABLE predictions ADD COLUMN chg_pct REAL")
        except sqlite3.OperationalError:
            pass

    def ingest_verified(self, verified: list):
        with sqlite3.connect(self._db) as conn:
            for v in verified:
                conn.execute("""
                INSERT OR REPLACE INTO predictions
                (run_id, ts_code, name, forecast_date, verify_date, horizon,
                 price_at_forecast, price_at_verify,
                 predicted_up_10d, actual_up, direction_correct, chg_pct,
                 stars, total_score, struct, cap, veto_triggered,
                 tp1_hit, tp2_hit, stop_hit,
                 D1_10d, D1_5d, D1_1d, wr, cgs, D7_label, logged_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (
                    v.get('run_id', ''), v.get('ts_code', ''), v.get('name', ''),
                    v.get('forecast_date', ''), v.get('verify_date', ''),
                    v.get('horizon', 10),
                    v.get('price_at_forecast'), v.get('price_at_verify'),
                    int(v.get('predicted_up_10d', False)), int(v.get('actual_up', False)),
                    int(v.get('direction_correct', False)), v.get('chg_pct', v.get('chg_pct_10d', 0)),
                    v.get('stars'), v.get('total_score'), v.get('struct', ''),
                    v.get('cap'), int(v.get('veto_triggered', False)),
                    int(v.get('tp1_hit', False)), int(v.get('tp2_hit', False)),
                    int(v.get('stop_hit', False)),
                    v.get('D1_10d'), v.get('D1_5d'), v.get('D1_1d'),
                    v.get('wr'), v.get('cgs'), 
                    v.get('D7_label', ''), v.get('logged_at', ''),
                ))

    def rolling_metrics(self, window_days: int = 30, horizon: int = None) -> dict:
        with sqlite3.connect(self._db) as conn:
            conn.row_factory = sqlite3.Row
            h_filter = f"WHERE horizon = {horizon}" if horizon else ""
            cursor = conn.execute(f"""
                SELECT
                    COUNT(*) as total,
                    ROUND(AVG(direction_correct)*100, 1) as accuracy,
                    ROUND(AVG(chg_pct), 2) as avg_return,
                    COUNT(CASE WHEN veto_triggered=1 THEN 1 END) as veto_count,
                    ROUND(AVG(CASE WHEN veto_triggered=1 THEN chg_pct END), 2) as veto_avg_return,
                    ROUND(AVG(CASE WHEN veto_triggered=0 THEN chg_pct END), 2) as clean_avg_return
                FROM (SELECT * FROM predictions {h_filter} ORDER BY forecast_date DESC LIMIT ?)
            """, (window_days * 50,))
            row = cursor.fetchone()
            if row and row['total'] > 0:
                return dict(row)
            return {'total': 0, 'accuracy': 0, 'avg_return': 0}

    def stars_performance(self, window_days: int = 30, horizon: int = None) -> list:
        h_filter = f"WHERE horizon = {horizon}" if horizon else ""
        with sqlite3.connect(self._db) as conn:
            cursor = conn.execute(f"""
                SELECT stars, COUNT(*) as cnt,
                    ROUND(AVG(chg_pct), 2) as avg_return,
                    ROUND(AVG(direction_correct)*100, 1) as accuracy
                FROM (SELECT * FROM predictions {h_filter} ORDER BY forecast_date DESC LIMIT ?)
                GROUP BY stars ORDER BY stars
            """, (window_days * 50,))
            return [{'stars': r[0], 'count': r[1], 'avg_return': r[2], 'accuracy': r[3]}
                    for r in cursor.fetchall()]

    def struct_performance(self, window_days: int = 30, horizon: int = None) -> list:
        h_filter = f"WHERE horizon = {horizon}" if horizon else ""
        with sqlite3.connect(self._db) as conn:
            cursor = conn.execute(f"""
                SELECT struct, COUNT(*) as cnt,
                    ROUND(AVG(chg_pct), 2) as avg_return,
                    ROUND(AVG(direction_correct)*100, 1) as accuracy
                FROM (SELECT * FROM predictions {h_filter} ORDER BY forecast_date DESC LIMIT ?)
                GROUP BY struct ORDER BY cnt DESC
            """, (window_days * 50,))
            return [{'struct': r[0], 'count': r[1], 'avg_return': r[2], 'accuracy': r[3]}
                    for r in cursor.fetchall()]

    def excess_accuracy(self, window_days: int = 30, horizon: int = 10) -> dict:
        """超额准确率: chip_deep vs 市场基准"""
        from flywheel.verify import Verifier
        v = Verifier()
        summary = v.summary(horizon=horizon)
        return {
            'chip_deep': summary.get('direction_accuracy', 0),
            'market_baseline': summary.get('market_baseline', 50),
            'excess': summary.get('excess_accuracy', 0),
            'total': summary.get('total', 0),
            'attribution': summary.get('attribution', {}),
        }


    def _horizon_row(self, label, horizon, window_days, excess=True):
        m = self.rolling_metrics(window_days, horizon=horizon)
        n = m.get('total', 0); acc = m.get('accuracy', 0); ret = m.get('avg_return', 0)
        if n == 0:
            return f"  {label:<6s} (T+{horizon})  (无数据)"
        if excess and horizon >= 5:
            ex = self.excess_accuracy(window_days, horizon=horizon)
            return f"  {label:<6s} (T+{horizon})  acc={acc}%  baseline={ex.get('market_baseline',50)}%  excess={ex.get('excess',0):+.1f}%  ret={ret:+.2f}%  n={n}"
        return f"  {label:<6s} (T+{horizon})  acc={acc}%  ret={ret:+.2f}%  n={n}"

    def print_report(self, window_days: int = 30):
        print()
        print('=' * 60)
        print(f'  chip-deep Rolling Dashboard -- {window_days}d window')
        print('=' * 60)
        t1_row = self._horizon_row('T+1 Ultra ', 1, window_days, excess=False)
        print(t1_row)
        m1 = self.rolling_metrics(window_days, horizon=1)
        if m1.get('total', 0) > 10 and m1.get('accuracy', 0) < 55:
            print('  NOTE: T+1 accuracy near random — use for direction reference only')
        print(self._horizon_row('T+5 Short ', 5, window_days, excess=True))
        print(self._horizon_row('T+10 Swing', 10, window_days, excess=True))
        ex = self.excess_accuracy(window_days, horizon=10)
        attr = ex.get('attribution', {})
        if attr:
            print()
            print('  --- Signal Attribution (T+10) ---')
            for k, v in sorted(attr.items(), key=lambda x: -x[1].get('n', 0)):
                if 'accuracy' in v:
                    flag = '+OK' if v['accuracy'] > 60 else ('WARN' if v['accuracy'] > 50 else '-BAD')
                    print(f'  {k:<25s} n={v["n"]:>4d}  acc={v["accuracy"]}%  [{flag}]')
                else:
                    print(f'  {k:<25s} n={v["n"]:>4d}  avg={v["avg_chg"]:+.2f}%')
        stars = self.stars_performance(window_days, horizon=10)
        if stars:
            print()
            print('  --- Stars (T+10) ---')
            for s in stars:
                bar = chr(0x2588) * max(1, int(abs(s['avg_return']) * 10)) if s['avg_return'] != 0 else '_'
                print(f'  {chr(0x2B50)*s["stars"]:<6s} {s["count"]:>4d}stk  avg={s["avg_return"]:+.2f}%  acc={s["accuracy"]}%  {bar}')
        structs = self.struct_performance(window_days, horizon=10)
        if structs:
            print()
            print('  --- Structure (T+10) ---')
            for s in structs[:6]:
                flag = 'OK' if s['avg_return'] > 0 else 'BAD'
                print(f'  {s["struct"]:<12s} {s["count"]:>4d}stk  avg={s["avg_return"]:+.2f}%  acc={s["accuracy"]}%  [{flag}]')
        print()
    def export_json(self, filepath: str = None):
        with sqlite3.connect(self._db) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM predictions ORDER BY forecast_date").fetchall()
            data = [dict(r) for r in rows]
        if filepath:
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2, default=str)
        return data
