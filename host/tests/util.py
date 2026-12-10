"""Wspólne narzędzia testów hosta (stdlib tylko)."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, contextmanager
from pathlib import Path

HOST = Path(__file__).resolve().parents[1]
REPO = HOST.parent
RUN = HOST / "run.py"
BIN = Path(
    os.environ.get("ARNDTAI_BIN") or (REPO / "app" / "target" / "debug" / "ardntai")
)

sys.path.insert(0, str(HOST))


def require_binary(case: unittest.TestCase) -> Path:
    if not BIN.is_file():
        raise unittest.SkipTest(
            "brak binarki perimetru {}; zbuduj `cd app && cargo build`".format(BIN)
        )
    return BIN


def host_env(**extra: str) -> dict:
    env = dict(os.environ)
    env.pop("ARNDTAI_TEST_CRASH_AFTER_EFFECT", None)
    env["ARNDTAI_BIN"] = str(BIN)
    env.update(extra)
    return env


def run_host(args: list[str], env: dict | None = None, timeout: int = 120):
    return subprocess.run(
        [sys.executable, str(RUN)] + args,
        capture_output=True,
        text=True,
        env=env or host_env(),
        timeout=timeout,
    )


def workspace(prefix: str = "ardntai-t2-") -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))


def cleanup(path: Path) -> None:
    """Usuwa drzewo także wtedy, gdy test zostawił read-only katalog."""

    def onerror(func, target, _exc):
        os.chmod(target, stat.S_IRWXU)
        func(target)

    shutil.rmtree(path, onerror=onerror)


class WorkspaceCase(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = workspace()
        self.addCleanup(cleanup, self.ws)

    @contextmanager
    def db(self):
        """Połączenie z gwarancją zamknięcia (`closing`, nie `with conn`).

        `with sqlite3.Connection` robi tylko commit/rollback — NIE zamyka
        (stąd `ResourceWarning: unclosed database` w `make verify`, T31).
        """
        import sqlite3

        with closing(sqlite3.connect(str(self.ws / ".agent" / "state.db"))) as conn:
            yield conn

    def steps(self, session_id: str | None = None) -> list[tuple]:
        with self.db() as conn:
            if session_id is None:
                return conn.execute(
                    "SELECT session_id, step_id, tool, status, result_json FROM steps"
                    " ORDER BY session_id, step_id"
                ).fetchall()
            return conn.execute(
                "SELECT session_id, step_id, tool, status, result_json FROM steps"
                " WHERE session_id=? ORDER BY step_id",
                (session_id,),
            ).fetchall()

    def steps_in(self, workspace, session_id: str | None = None) -> list[tuple]:
        """Jak `steps`, ale dla wskazanego workspace (testy z podkatalogami)."""
        import sqlite3

        path = Path(workspace) / ".agent" / "state.db"
        with closing(sqlite3.connect(str(path))) as conn:
            if session_id is None:
                return conn.execute(
                    "SELECT session_id, step_id, tool, status, result_json FROM steps"
                    " ORDER BY session_id, step_id"
                ).fetchall()
            return conn.execute(
                "SELECT session_id, step_id, tool, status, result_json FROM steps"
                " WHERE session_id=? ORDER BY step_id",
                (session_id,),
            ).fetchall()

    def task_status(self, task_id: str) -> str | None:
        with self.db() as conn:
            row = conn.execute(
                "SELECT status FROM tasks WHERE id=?", (task_id,)
            ).fetchone()
        return row[0] if row else None
