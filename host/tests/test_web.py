"""Testy host-side allowlisty `web.fetch` (T27, #32)."""

import unittest

from ardntai_py import loop as loop_mod
from ardntai_py import web as web_mod

from util import WorkspaceCase


class WebConfigTest(WorkspaceCase):
    def _write(self, text: str) -> None:
        agent = self.ws / ".agent"
        agent.mkdir(exist_ok=True)
        (agent / "web.json").write_text(text, encoding="utf-8")

    def test_missing_file_is_closed_network_not_error(self) -> None:
        self.assertEqual(web_mod.load_allowlist(self.ws), [])

    def test_valid_config_loads_and_normalizes(self) -> None:
        self._write('{"allow":["Example.COM.", "*.Foo.pl"]}')
        self.assertEqual(web_mod.load_allowlist(self.ws), ["example.com", "*.foo.pl"])

    def test_bad_json_is_web_config_error(self) -> None:
        self._write("nie-json{{{")
        with self.assertRaises(web_mod.WebConfigError):
            web_mod.load_allowlist(self.ws)

    def test_bad_shape_is_web_config_error(self) -> None:
        for bad in (
            '{"allow": "nie-tablica"}',
            '{"deny": ["example.com"]}',
            '{"allow": [123]}',
            '{"allow": [""]}',
            '{"allow": ["*"]}',
            "[]",
        ):
            self._write(bad)
            with self.assertRaises(web_mod.WebConfigError, msg=bad):
                web_mod.load_allowlist(self.ws)

    def test_host_matching_parity_with_rust(self) -> None:
        allow = ["example.com", "*.foo.pl"]
        self.assertTrue(web_mod.host_allowed("example.com", allow))
        self.assertFalse(web_mod.host_allowed("sub.example.com", allow))
        self.assertTrue(web_mod.host_allowed("a.foo.pl", allow))
        self.assertTrue(web_mod.host_allowed("a.b.foo.pl", allow))
        self.assertFalse(web_mod.host_allowed("foo.pl", allow))
        self.assertFalse(web_mod.host_allowed("notfoo.pl", allow))
        self.assertTrue(web_mod.host_allowed("EXAMPLE.com.", allow))

    def test_ensure_config_skips_plans_without_fetch(self) -> None:
        # Zly konfig + plan bez web.fetch = brak bledu (inne narzedzia nie
        # potrzebuja sieci).
        self._write("nie-json")
        plan = [loop_mod.Action("fs.read", {"path": "a.txt"})]
        web_mod.ensure_config_for_plan(self.ws, plan)

    def test_ensure_config_rejects_bad_json_for_fetch_plan(self) -> None:
        self._write('{"allow": 1}')
        plan = [loop_mod.Action("web.fetch", {"url": "http://example.com/"})]
        with self.assertRaises(web_mod.WebConfigError):
            web_mod.ensure_config_for_plan(self.ws, plan)

    def test_ensure_config_accepts_missing_file(self) -> None:
        # Brak pliku = legalna "siec zamknieta"; perimetr odmowi krokiem DENIED.
        plan = [loop_mod.Action("web.fetch", {"url": "http://example.com/"})]
        web_mod.ensure_config_for_plan(self.ws, plan)


if __name__ == "__main__":
    unittest.main()
