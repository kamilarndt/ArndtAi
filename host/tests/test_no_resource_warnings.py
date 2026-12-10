"""Higiena połączeń SQLite w testach (T31, #36).

Bramka dowodowa: podzbiór modułów ćwiczących każdy naprawiony wzorzec
(`WorkspaceCase.db`, `steps_in`, surowe `sqlite3.connect` w `test_config`
i `test_triggers`) jest odpalany w podprocesie z `-W always::ResourceWarning`;
jakikolwiek `unclosed database` na stderr to błąd testu.

Pełny `make verify` nie jest tu odpalany (bramka ma być szybka i bez
rekursji — ten moduł jest celowo POZA testowanym podzbiorem).
"""

import subprocess
import sys
import unittest
from pathlib import Path

HOST = Path(__file__).resolve().parents[1]

#: Moduły pokrywające każdy naprawiony wzorzec otwierania bazy.
SUBSET = (
    "test_config",  # surowe `sqlite3.connect` (stored_config + SELECT)
    "test_triggers",  # surowy `sqlite3.connect` (_sessions)
    "test_sessions",  # `with self.db()` (bezpośredni odczyt sesji/tur)
    "test_gates",  # `steps()`/`task_status()` przez `self.db()`
)


class NoResourceWarningsTest(unittest.TestCase):
    def test_subset_leaves_no_unclosed_database(self) -> None:
        for module in SUBSET:
            with self.subTest(module=module):
                result = subprocess.run(
                    [
                        sys.executable,
                        "-W",
                        "always::ResourceWarning",
                        "-m",
                        "unittest",
                        "discover",
                        "-s",
                        "tests",
                        "-p",
                        module + ".py",
                    ],
                    capture_output=True,
                    text=True,
                    cwd=str(HOST),
                    timeout=300,
                )
                self.assertEqual(
                    result.returncode,
                    0,
                    "podproces {} padł:\n{}".format(module, result.stderr[-2000:]),
                )
                self.assertNotIn(
                    "ResourceWarning",
                    result.stderr,
                    "niezamknięta baza w {}:\n{}".format(
                        module,
                        "\n".join(
                            line
                            for line in result.stderr.splitlines()
                            if "ResourceWarning" in line
                        )[:10],
                    ),
                )


if __name__ == "__main__":
    unittest.main()
