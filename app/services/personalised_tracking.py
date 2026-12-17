"""Independent optional outcome tracking; never writes action or macro records."""
from datetime import timedelta
from threading import Lock
from app.database import get_connection

METRICS = {
    "sleep_score": {"label": "Wearable sleep score", "unit": "/100", "min": 0, "max": 100, "step": 1},
    "sleep_minutes": {"label": "Sleep duration", "unit": "minutes", "min": 0, "max": 1440, "step": 1},
    "sleep_quality": {"label": "How rested you feel", "unit": "/5", "min": 1, "max": 5, "step": 1},
}
_ready = False
_lock = Lock()

def eligible(client):
    return (client.get("program") or "").strip().lower() == "transformation"

def ensure_schema():
    global _ready
    with _lock:
        if _ready:
            return
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(94623170)")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS client_personal_metrics (
                    client_id INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                    metric TEXT NOT NULL,
                    enabled BOOLEAN NOT NULL DEFAULT FALSE,
                    PRIMARY KEY(client_id, metric)
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS client_personal_metric_logs (
                    client_id INTEGER NOT NULL,
                    metric TEXT NOT NULL,
                    tracked_on DATE NOT NULL,
                    value INTEGER NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY(client_id, metric, tracked_on),
                    FOREIGN KEY(client_id, metric) REFERENCES client_personal_metrics(client_id, metric) ON DELETE CASCADE
                )
            """)
        _ready = True

def enabled_metrics(client_id):
    ensure_schema()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT metric FROM client_personal_metrics WHERE client_id=%s AND enabled", (client_id,))
        return {r["metric"] for r in cur.fetchall()} & METRICS.keys()

def configure(client_id, selected):
    if not set(selected) <= METRICS.keys():
        raise ValueError("Unknown metric")
    ensure_schema()
    with get_connection() as conn, conn.cursor() as cur:
        for key in METRICS:
            cur.execute("""
                INSERT INTO client_personal_metrics(client_id,metric,enabled) VALUES (%s,%s,%s)
                ON CONFLICT(client_id,metric) DO UPDATE SET enabled=EXCLUDED.enabled
            """, (client_id,key,key in selected))

def parse_value(key, raw):
    if key not in METRICS:
        raise ValueError("Unknown metric")
    if not str(raw).strip():
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError("Enter a whole number")
    spec = METRICS[key]
    if not spec["min"] <= value <= spec["max"]:
        raise ValueError("Value outside valid range")
    return value

def save_values(client_id, day, values):
    parsed = {key: parse_value(key, raw) for key,raw in values.items()}
    ensure_schema()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT metric FROM client_personal_metrics WHERE client_id=%s AND enabled FOR UPDATE", (client_id,))
        allowed = {r["metric"] for r in cur.fetchall()}
        if not parsed.keys() <= allowed:
            raise ValueError("Metric is not enabled")
        for key,value in parsed.items():
            if value is None:
                cur.execute("DELETE FROM client_personal_metric_logs WHERE client_id=%s AND metric=%s AND tracked_on=%s", (client_id,key,day))
            else:
                cur.execute("""
                    INSERT INTO client_personal_metric_logs(client_id,metric,tracked_on,value) VALUES (%s,%s,%s,%s)
                    ON CONFLICT(client_id,metric,tracked_on) DO UPDATE SET value=EXCLUDED.value, updated_at=NOW()
                """, (client_id,key,day,value))

def history(client_id, today, days=None):
    ensure_schema()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT metric,tracked_on,value FROM client_personal_metric_logs
            WHERE client_id=%s AND tracked_on<=%s AND (%s::date IS NULL OR tracked_on >= %s::date)
            ORDER BY tracked_on
        """, (client_id,today,today-timedelta(days=days-1) if days else None,today-timedelta(days=days-1) if days else None))
        return cur.fetchall()

def metric_summary(rows, key, start, end):
    values = [r["value"] for r in rows if r["metric"]==key and start<=r["tracked_on"]<=end]
    return {"count":len(values), "average":round(sum(values)/len(values),1) if values else None}
