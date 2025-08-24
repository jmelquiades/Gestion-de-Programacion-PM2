"""
SDP_Logger.py
Logging en SQLite con rotación por días.
"""
import os
import sqlite3
from datetime import datetime, timedelta
from dotenv import load_dotenv

load_dotenv()

LOG_DB = os.getenv("SDP_LOG_DB", "./log/sdp_logs.db")
RETENTION_DAYS = int(os.getenv("SDP_LOG_RETENTION_DAYS", "30"))

def _init_db():
    os.makedirs(os.path.dirname(LOG_DB), exist_ok=True)
    conn = sqlite3.connect(LOG_DB)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            action TEXT,
            endpoint TEXT,
            payload TEXT,
            response TEXT
        )
    """)
    conn.commit()
    conn.close()

def _cleanup_old_logs():
    cutoff = datetime.utcnow() - timedelta(days=RETENTION_DAYS)
    conn = sqlite3.connect(LOG_DB)
    cur = conn.cursor()
    cur.execute("DELETE FROM logs WHERE timestamp < ?", (cutoff.isoformat(),))
    conn.commit()
    conn.close()

def log_action(action: str, endpoint: str, payload: str, response: str):
    _init_db()
    _cleanup_old_logs()
    conn = sqlite3.connect(LOG_DB)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO logs (timestamp, action, endpoint, payload, response) VALUES (?, ?, ?, ?, ?)",
        (datetime.utcnow().isoformat(), action, endpoint, payload, response)
    )
    conn.commit()
    conn.close()
