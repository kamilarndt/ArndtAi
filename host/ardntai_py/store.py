"""Stan w SQLite (`.agent/state.db`), jak w Rust (`app/src/store.rs`).

Ten host jest **jedynym writerem** stanu sesji. Tabele `sessions`, `steps`
i `tasks` mają ten sam kształt co w Rust, więc baza jest czytelna dla starego
rdzenia i odwrotnie.

Perimetr MCP od T3b chodzi z `--stateless`: nie czyta i nie pisze `steps`,
więc host woła go z tym samym `session_id`, pod którym sam zapisuje. Jeden
krok to jeden wiersz `steps` i jedna sesja `task=<zadanie>` — bez sufiksów
ani fantomowych sesji `task='mcp'`.
"""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(
    id TEXT PRIMARY KEY,
    task TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS steps(
    session_id TEXT NOT NULL,
    step_id INTEGER NOT NULL,
    tool TEXT NOT NULL,
    args_json TEXT NOT NULL,
    status TEXT NOT NULL,
    result_json TEXT,
    created_at INTEGER NOT NULL,
    PRIMARY KEY(session_id, step_id)
);
CREATE TABLE IF NOT EXISTS tasks(
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    text TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS tasks_session ON tasks(session_id);
-- Scheduler (T15, #20): harmonogramy budzenia bez zewnetrznego crona.
-- Ten sam ksztalt co w `schedules.py::SCHEDULE_SCHEMA` (jedno zrodlo
-- jest tam; tu kopia, zeby `store.init()` zakladal wszystko naraz).
CREATE TABLE IF NOT EXISTS schedules(
    name TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    spec TEXT NOT NULL,
    task TEXT NOT NULL,
    profile TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS schedule_runs(
    at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS schedule_runs_at ON schedule_runs(at);
"""


@dataclass
class StepRow:
    step_id: int
    tool: str
    args_json: str
    status: str
    result_json: str | None


@dataclass
class TaskRow:
    id: str
    session_id: str
    text: str
    status: str
    created_at: int


def now_ts() -> int:
    return int(time.time())


#: Parametry połączenia — jedno źródło prawdy dla `connect()` i eventu `store`.
JOURNAL_MODE = "wal"
BUSY_TIMEOUT_MS = 5000


class Store:
    """Połączenie otwierane per operacja (jak `Store::conn` w Rust)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    @classmethod
    def for_workspace(cls, workspace: Path) -> "Store":
        return cls(Path(workspace) / ".agent" / "state.db")

    # -- połączenie --------------------------------------------------------

    def connect(self, *, write: bool = True) -> sqlite3.Connection:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StoreError("nie mozna utworzyc .agent: {}".format(exc)) from exc
        try:
            conn = sqlite3.connect(str(self.path), timeout=5.0, isolation_level=None)
        except sqlite3.Error as exc:
            raise StoreError("sqlite open: {}".format(exc)) from exc
        try:
            conn.execute("PRAGMA busy_timeout = {}".format(BUSY_TIMEOUT_MS))
            if write:
                try:
                    conn.execute("PRAGMA journal_mode = {}".format(JOURNAL_MODE.upper()))
                    conn.execute("PRAGMA synchronous = NORMAL")
                except sqlite3.Error:
                    # Baza read-only: trybu dziennika nie zmienimy, ale odczyt
                    # i tak ma działać. Zapis padnie później — na `proposed`,
                    # czyli tam, gdzie host ma zatrzymać efekt.
                    pass
        except sqlite3.Error as exc:
            conn.close()
            raise StoreError("sqlite pragma: {}".format(exc)) from exc
        return conn

    @contextmanager
    def _conn(self, *, write: bool = True) -> Iterator[sqlite3.Connection]:
        """Połączenie z gwarancją zamknięcia (sqlite3 nie robi tego sam)."""
        conn = self.connect(write=write)
        try:
            yield conn
        finally:
            conn.close()

    def init(self) -> None:
        try:
            with self._conn() as conn:
                conn.executescript(SCHEMA)
            return
        except sqlite3.Error as exc:
            error = exc
        # Baza read-only z gotowym schematem: DDL nie przejdzie, ale stan da
        # się czytać. Zapis padnie na `proposed` — tam host zatrzyma efekt.
        if self._tables_present():
            return
        raise StoreError("sqlite schema: {}".format(error)) from error

    def _tables_present(self) -> bool:
        try:
            with self._conn(write=False) as conn:
                rows = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                    " AND name IN ('sessions','steps','tasks')"
                ).fetchall()
        except sqlite3.Error:
            return False
        return len(rows) == 3

    # -- sesje i zadania ---------------------------------------------------

    def create_session(self, session_id: str, task: str) -> None:
        self._exec(
            "INSERT OR IGNORE INTO sessions(id, task, created_at) VALUES(?, ?, ?)",
            (session_id, task, now_ts()),
            "session",
        )

    def session_exists(self, session_id: str) -> bool:
        """Czy sesja jest już w bazie (kontynuacja tej samej sesji)."""
        try:
            with self._conn(write=False) as conn:
                row = conn.execute(
                    "SELECT 1 FROM sessions WHERE id=?", (session_id,)
                ).fetchone()
        except sqlite3.Error as exc:
            raise StoreError("sqlite session: {}".format(exc)) from exc
        return row is not None

    def task_count(self, session_id: str) -> int:
        """Liczba tur sesji — kolejny `tasks.id` nie może kolidować."""
        try:
            with self._conn(write=False) as conn:
                row = conn.execute(
                    "SELECT COUNT(*) FROM tasks WHERE session_id=?", (session_id,)
                ).fetchone()
        except sqlite3.Error as exc:
            raise StoreError("sqlite tasks: {}".format(exc)) from exc
        return int(row[0]) if row else 0

    def max_step_id(self, session_id: str) -> int:
        """Najwyższy `step_id` w sesji; kontynuacja numeruje dalej."""
        try:
            with self._conn(write=False) as conn:
                row = conn.execute(
                    "SELECT MAX(step_id) FROM steps WHERE session_id=?",
                    (session_id,),
                ).fetchone()
        except sqlite3.Error as exc:
            raise StoreError("sqlite steps: {}".format(exc)) from exc
        return int(row[0]) if row and row[0] is not None else 0

    def create_task(self, task_id: str, session_id: str, text: str, status: str) -> None:
        self._exec(
            "INSERT OR IGNORE INTO tasks(id, session_id, text, status, created_at)"
            " VALUES(?, ?, ?, ?, ?)",
            (task_id, session_id, text, status, now_ts()),
            "task",
        )

    def set_task_status(self, task_id: str, status: str) -> None:
        self._exec(
            "UPDATE tasks SET status=? WHERE id=?", (status, task_id), "task status"
        )

    def fetch_task(self, task_id: str) -> TaskRow | None:
        try:
            with self._conn(write=False) as conn:
                row = conn.execute(
                    "SELECT id, session_id, text, status, created_at FROM tasks WHERE id=?",
                    (task_id,),
                ).fetchone()
        except sqlite3.Error as exc:
            raise StoreError("sqlite task: {}".format(exc)) from exc
        return TaskRow(*row) if row else None

    def unfinished_tasks(self) -> list[TaskRow]:
        """Zadania, które nie doszły do stanu końcowego — kandydaci do `unknown`."""
        try:
            with self._conn(write=False) as conn:
                rows = conn.execute(
                    "SELECT id, session_id, text, status, created_at FROM tasks"
                    " WHERE status='running' ORDER BY created_at, id"
                ).fetchall()
        except sqlite3.Error as exc:
            raise StoreError("sqlite tasks: {}".format(exc)) from exc
        return [TaskRow(*row) for row in rows]

    # -- kroki -------------------------------------------------------------

    def proposed(self, session_id: str, step_id: int, tool: str, args_json: str) -> None:
        """Zapis `proposed` PRZED efektem. Błąd = efekt nie może się wykonać."""
        self._exec(
            "INSERT OR IGNORE INTO steps(session_id, step_id, tool, args_json, status,"
            " created_at) VALUES(?, ?, ?, ?, 'proposed', ?)",
            (session_id, step_id, tool, args_json, now_ts()),
            "proposed",
        )

    def fetch_step(self, session_id: str, step_id: int) -> StepRow | None:
        try:
            with self._conn(write=False) as conn:
                row = conn.execute(
                    "SELECT step_id, tool, args_json, status, result_json FROM steps"
                    " WHERE session_id=? AND step_id=?",
                    (session_id, step_id),
                ).fetchone()
        except sqlite3.Error as exc:
            raise StoreError("sqlite fetch: {}".format(exc)) from exc
        return StepRow(*row) if row else None

    def steps_for_session(self, session_id: str) -> list[StepRow]:
        try:
            with self._conn(write=False) as conn:
                rows = conn.execute(
                    "SELECT step_id, tool, args_json, status, result_json FROM steps"
                    " WHERE session_id=? ORDER BY step_id",
                    (session_id,),
                ).fetchall()
        except sqlite3.Error as exc:
            raise StoreError("sqlite steps: {}".format(exc)) from exc
        return [StepRow(*row) for row in rows]

    def complete(self, session_id: str, step_id: int, result_json: str) -> None:
        # Strażnik statusu: wynik wolno dopisać tylko do kroku, który jest
        # `proposed`. `abandoned` nie wraca do `done`, a zapisanego wyniku nie
        # da się nadpisać drugim — inaczej replay po crashu kłamałby.
        changed = self._exec(
            "UPDATE steps SET status='done', result_json=?"
            " WHERE session_id=? AND step_id=? AND status='proposed'",
            (result_json, session_id, step_id),
            "complete",
        )
        if changed == 0:
            raise StoreError(
                "sqlite complete: krok {} nie byl w stanie proposed".format(step_id)
            )

    def reopen(self, session_id: str, step_id: int) -> None:
        """`abandoned` → `proposed`: pozwala bezpiecznie powtórzyć krok.

        Woła się to tylko dla klas `read`/`idempotent` (`retry_after_crash`),
        nigdy dla `non_idempotent`/`irreversible`.
        """
        changed = self._exec(
            "UPDATE steps SET status='proposed', result_json=NULL"
            " WHERE session_id=? AND step_id=? AND status='abandoned'",
            (session_id, step_id),
            "reopen",
        )
        if changed == 0:
            raise StoreError(
                "sqlite reopen: krok {} nie byl w stanie abandoned".format(step_id)
            )

    def mark_abandoned(self, session_id: str, step_id: int, note_json: str) -> None:
        changed = self._exec(
            "UPDATE steps SET status='abandoned', result_json=?"
            " WHERE session_id=? AND step_id=? AND status='proposed'",
            (note_json, session_id, step_id),
            "abandoned",
        )
        if changed == 0:
            raise StoreError(
                "sqlite abandoned: krok {} nie byl w stanie proposed".format(step_id)
            )

    # -- pomoc -------------------------------------------------------------

    def _exec(self, sql: str, params: tuple, stage: str) -> int:
        try:
            with self._conn() as conn:
                cursor = conn.execute(sql, params)
                return cursor.rowcount
        except sqlite3.Error as exc:
            raise StoreError("sqlite {}: {}".format(stage, exc)) from exc


class StoreError(Exception):
    """Błąd stanu. Wołający musi zatrzymać efekt albo zaraportować `unknown`."""


def crash_note() -> str:
    return json.dumps({"skipped": "crash_before_result"})
