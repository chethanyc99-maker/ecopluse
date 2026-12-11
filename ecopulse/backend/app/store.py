import sqlite3
from pathlib import Path
from datetime import datetime, timezone

DB_PATH = Path(__file__).resolve().parent.parent / "ecopulse.db"

def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with connect() as db:
        db.execute("""
        CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL,
            description TEXT NOT NULL,
            latitude REAL NOT NULL,
            longitude REAL NOT NULL,
            severity TEXT NOT NULL,
            created_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'RECEIVED'
        )
        """)
        db.commit()

def create_report(payload: dict):
    created_at = datetime.now(timezone.utc).isoformat()
    with connect() as db:
        cur = db.execute(
            """INSERT INTO reports(category,description,latitude,longitude,severity,created_at)
               VALUES(?,?,?,?,?,?)""",
            (payload["category"], payload["description"], payload["latitude"],
             payload["longitude"], payload["severity"], created_at)
        )
        db.commit()
        row = db.execute("SELECT * FROM reports WHERE id=?", (cur.lastrowid,)).fetchone()
        return dict(row)

def list_reports():
    with connect() as db:
        return [dict(r) for r in db.execute("SELECT * FROM reports ORDER BY id DESC LIMIT 100")]
