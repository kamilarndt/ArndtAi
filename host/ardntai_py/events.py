"""Strumień eventów hosta — kontrakt `docs/contracts/events.md` v3 (T8a).

Jedna linia JSON na event, wyłącznie na stdout w trybie `--json-events`:

```json
{"at": 1794534331, "kind": "tool_call", "data": {"step": 1, "tool": "fs.write", ...}}
```

`at` to uniksowy czas w sekundach, `kind` jeden z typów kontraktu, `data`
obiekt. Logi postępu (`SESSION`, `STEP`, `GATE …`) idą w tym trybie na stderr,
więc konsument (TUI, web) nie musi ich odsiewać.

Każdy event przechodzi przez `provider.redact_obj`, zanim trafi na wyjście:
klucz providera nie może pojawić się w strumieniu, nawet gdy model wstawi go
do `thought`, `args` albo `output`.

Ten sam strumień (te same `kind` i ta sama, już zredagowana treść) jest
zapisywany do trwałego transkryptu, gdy `bind_transcript` wskaże sink
(`SessionLog.event`, T12). Wyjątkiem są `task` i `summary`: transkrypt ma
własne `task_start`/`task_end` z pełniejszym kontekstem, więc nie dublujemy
terminatorów. Zapis do transkryptu działa także bez `--json-events`.

Nazwy pól są te same co w Rust (`app/src/agent.rs`): `step`, `tool`, `ok`,
`code`, `bytes`, `output`, `stage`, `detail`, `status`, `steps`,
`tool_calls`, `denied`, `drift`, `reason`, `effect_class`. Dodatkowe pole
`host_status` w `summary` niesie surowy status hosta (`FAILED`,
`FAILED_STORE`), a `status` jest znormalizowany do słownika kontraktu.
"""

from __future__ import annotations

import json
from typing import Callable

from . import provider as provider_mod
from . import store as store_mod

#: Status hosta → status kontraktu v3 (`summary.status`). Host używa
#: `FAILED`/`FAILED_STORE` na potrzeby własnych exit codes; kontrakt zna
#: `FAILED_ERROR`. Nie zmieniamy kodów wyjścia, tylko nazwę w evencie.
SUMMARY_STATUS = {
    "DONE": "DONE",
    "DONE_UNVERIFIED": "DONE",
    "UNKNOWN": "UNKNOWN",
    "FAILED_BUDGET": "FAILED_BUDGET",
    "FAILED_STALLED": "FAILED_STALLED",
    "NEEDS_HUMAN": "NEEDS_HUMAN",
    "FAILED": "FAILED_ERROR",
    "FAILED_STORE": "FAILED_ERROR",
}

#: Komunikat dla modelu/konsumenta przy `tool_result_unknown` — ten sam co
#: `UNKNOWN_MESSAGE` w rdzeniu.
UNKNOWN_MESSAGE = "unknown — nie powtarzaj: efekt mógł zajść"


class EventStream:
    """Pisze eventy kontraktu; `write=None` znaczy tryb bez `--json-events`."""

    def __init__(
        self,
        write: Callable[[str], None] | None = None,
        *,
        secret: str | None = None,
    ) -> None:
        self._write = write
        self.secret = secret
        #: Liczniki per zadanie: `summary.tool_calls` liczy realne `tool_call`
        #: (nie wiersze `steps`), a `denied` — eventy `denied`.
        self._tool_calls = 0
        self._denied = 0
        #: Sink trwałego transkryptu (`SessionLog.event`) albo `None`.
        self._transcript = None

    def bind_transcript(self, sink: Callable[..., None] | None) -> None:
        """Zapisuj eventy także do transkryptu sesji (T12).

        `sink` wołany jest jako `sink(kind, **data)` z treścią już po
        redakcji — dokładnie tą, która idzie do strumienia.
        """
        self._transcript = sink

    def unbind_transcript(self) -> None:
        """Odłącz transkrypt (kolejne zadanie w `--stdin-tasks` ma własny)."""
        self._transcript = None

    @property
    def enabled(self) -> bool:
        return self._write is not None

    def start_task(self) -> None:
        """Zeruje liczniki przed kolejnym zadaniem (tryb `--stdin-tasks`)."""
        self._tool_calls = 0
        self._denied = 0

    def emit(self, kind: str, **data) -> None:
        if kind == "tool_call":
            self._tool_calls += 1
        elif kind == "denied":
            self._denied += 1
        payload = provider_mod.redact_obj(data, self.secret)
        # Transkrypt to zapis tego samego eventu, nie drugi strumień:
        # zapisujemy zredagowaną treść także wtedy, gdy stdout jest wyłączony.
        # `task`/`summary` mają w transkrypcie własne `task_start`/`task_end`.
        if self._transcript is not None and kind not in ("task", "summary"):
            self._transcript(kind, **payload)
        if self._write is None:
            return
        line = json.dumps(
            {"at": store_mod.now_ts(), "kind": kind, "data": payload},
            ensure_ascii=False,
        )
        self._write(line)

    def summary(self, outcome) -> None:
        """`summary` zawsze na końcu zadania (`kind=summary`)."""
        self.emit(
            "summary",
            status=SUMMARY_STATUS.get(outcome.status, "FAILED_ERROR"),
            host_status=outcome.status,
            steps=len(outcome.steps),
            tool_calls=self._tool_calls,
            denied=self._denied,
            drift=0,
            reason=outcome.reason,
        )

    def failure(self, message: str, status: str = "FAILED", *, emit_error: bool = True) -> None:
        """`error` + `summary` dla błędu, który nie doszedł do pętli.

        `emit_error=False` znaczy, że warstwa pętli już wyemitowała `error`
        (i zapisała go w transkrypcie przed `task_end`); wtedy zostaje tylko
        `summary`, żeby 401 nie dało dwóch `error` (T12).
        """
        if emit_error:
            self.emit("error", message=message)
        self.emit(
            "summary",
            status=SUMMARY_STATUS.get(status, "FAILED_ERROR"),
            host_status=status,
            steps=0,
            tool_calls=0,
            denied=0,
            drift=0,
            reason=message,
        )
