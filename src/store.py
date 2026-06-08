"""SQLite store для seen-vacancies. Чтоб не присылать одну и ту же дважды."""
import sqlite3
from pathlib import Path


SCHEMA = """
CREATE TABLE IF NOT EXISTS seen_vacancies (
    id TEXT PRIMARY KEY,
    company TEXT,
    role TEXT,
    score INTEGER,
    recommendation TEXT,
    notified INTEGER DEFAULT 0,
    seen_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_seen_at ON seen_vacancies(seen_at);
"""


def get_conn(db_path: str) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)
    return conn


def already_seen(conn: sqlite3.Connection, vacancy_id: str) -> bool:
    cur = conn.execute("SELECT 1 FROM seen_vacancies WHERE id = ?", (vacancy_id,))
    return cur.fetchone() is not None


def mark_seen(
    conn: sqlite3.Connection,
    vacancy_id: str,
    company: str,
    role: str,
    score: int,
    recommendation: str,
    notified: bool,
) -> None:
    conn.execute(
        """INSERT OR REPLACE INTO seen_vacancies
           (id, company, role, score, recommendation, notified)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (vacancy_id, company, role, score, recommendation, int(notified)),
    )
    conn.commit()
