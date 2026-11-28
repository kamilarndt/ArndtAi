"""Opcjonalny live smoke providera — jedno żądanie, tylko z `ARNDTAI_LIVE=1`.

Bez flagi test jest pomijany. Bez klucza też (nie chcemy, żeby CI bez sekretu
czerwienialo). Nie dotyka perimetru ani stanu; sprawdza tylko, że prawdziwy
endpoint odpowiada i daje niepustą odpowiedź.
"""

from __future__ import annotations

import os
import unittest

from ardntai_py.provider import (
    ProviderConfig,
    ProviderConfigError,
    chat,
)

LIVE = os.environ.get("ARNDTAI_LIVE", "").strip() == "1"


@unittest.skipUnless(LIVE, "ustaw ARNDTAI_LIVE=1, zeby wykonac live smoke")
class LiveProviderTest(unittest.TestCase):
    def setUp(self):
        try:
            self.config = ProviderConfig.from_env()
        except ProviderConfigError as exc:
            self.skipTest("brak klucza providera: {}".format(exc))

    def test_one_chat_request_returns_text(self):
        decision = chat(
            [
                {
                    "role": "user",
                    "content": "Reply with exactly: OK",
                }
            ],
            {},
            config=self.config,
        )
        self.assertTrue(decision.finish)
        self.assertTrue((decision.content or decision.thought).strip())


if __name__ == "__main__":
    unittest.main()
