# T2 — dowody walking skeletu hosta (Python + trust core MCP)

Data przebiegu: 2026-11-28. Branch: `t2-python-skeleton`. Ticket: #4.
Zakres: `host/` (Python, stdlib). `app/` (Rust) bez zmian — `make verify`
starego rdzenia: **5/5 PASS** (`build`, `own-tests`, `demo`, `security`,
`durability`, exit 0).

## 1. Pomiar granicy MCP

### Pomiar granicy MCP (2026-11-28 00:30 — Linux x86_64)

| pomiar | n | średnia | p50 | p99 | max | budżet | werdykt |
|---|---:|---:|---:|---:|---:|---:|---|
| start hosta (spawn + initialize + tools/list) | 20 | 3.51 ms | 3.43 ms | 4.42 ms | 4.42 ms | < 300 ms (max) | PASS |
| wywołanie przez stdio (`tools/call fs.read`) | 100 | 2.829 ms | 2.554 ms | 4.505 ms | 4.549 ms | < 20 ms (p99) | PASS |
| zapis stanu (`proposed` + `complete`) | 100 | 0.760 ms | 0.729 ms | 1.145 ms | 1.283 ms | — | — |

Środowisko: Python 3.14.4, Linux-7.0.0-44-generic-x86_64-with-glibc2.43, kontrakt `0.1`, 6 narzędzi w `tools/list`, binarka `/home/karndt/projects/ArndtAi-t2/app/target/debug/ardntai`.

Krok pętli to zapis stanu + round-trip + zapis wyniku. Przy tych pomiarach gwarancja at-most-once (dwa zapisy SQLite) kosztuje około 1 ms, a sama granica MCP około 3 ms — żadna z nich nie dominuje.

Reprodukcja:

```sh
cd app && cargo build
cd .. && python3 host/bench.py
```

## 2. Testy (`python3 -m unittest discover -s host/tests -v`)

`Ran 25 tests ... OK` (25 testów, 0 pominiętych, ~0.6 s):

| plik | testy | co dowodzą |
|---|---:|---|
| `test_e2e.py` | 3 | `write` + `read` → `DONE`, plik `alfa`, wiersze `done` z `output.content`, transkrypt JSONL, budżet bez drugiego efektu, plan nie tworzy stanu |
| `test_crash.py` | 2 | SIGKILL (rc `-9`) po efekcie → restart `UNKNOWN` (rc 3), brak duplikatu `append`; kolejne zadanie raportuje `UNKNOWN` osieroconej sesji i nie powtarza kroku |
| `test_gates.py` | 10 | `SCHEMA_ERROR` bez wywołania perimetru; `DENIED` poza allowlistą; budżet; **wiersz `proposed` istnieje w chwili `tools/call`**; błąd zapisu `proposed` → zero efektu; replay `done` bez efektu; `proposed` po crashu → `abandoned`/`UNKNOWN`; baza read-only → `FAILED_STORE` bez pliku; gramatyka planu |
| `test_mcp.py` | 10 | handshake i `contractVersion`, 6 narzędzi z `inputSchema`, `NOT_FOUND` jako wynik (nie wyjątek), write+read przez stdio, walidator schematu, idempotentny shutdown |

Kluczowy dowód kolejności (bramka stanu) jest w
`test_proposed_row_exists_before_the_core_is_called`: atrapa klienta czyta
`steps` **w trakcie** `tools/call` i widzi `status='proposed'`.

## 3. Dowód SIGKILL → `unknown`, zero duplikatu

```sh
rm -rf /tmp/ws && mkdir /tmp/ws
ARNDTAI_TEST_CRASH_AFTER_EFFECT=1 python3 host/run.py -w /tmp/ws "append a.txt :: alfa"
# rc 137 (SIGKILL); /tmp/ws/a.txt == "alfa"; step 1 hosta: proposed, krok #core: done
python3 host/run.py -w /tmp/ws --resume
# UNKNOWN session=s-… step=1 tool=fs.append — krok przerwany przed wynikiem, nie powtarzam
# rc 3; /tmp/ws/a.txt nadal dokładnie "alfa"; step 1: abandoned; zadanie: unknown
```

Pełny zapis: `test_crash.py` (2 testy). `--resume` nie wykonuje planu, tylko
domyka przerwaną sesję — to jest cała polityka at-most-once.

## 4. Układ stanu po jednym zadaniu

```
sessions(s-id, "write a.txt :: alfa; read a.txt")
tasks(s-id, s-id, …, done)
steps(s-id, 1, fs.write, done, {"ok":true,"bytes":4,"output":{"bytes_written":4}})
steps(s-id, 2, fs.read,  done, {"ok":true,"bytes":4,"output":{"content":"alfa","size":4}})
steps(s-id#core, …)   # osobna bramka perimetru — patrz README „Znana dewiacja”
```

## 5. Czego ten przebieg NIE weryfikuje

- Realnego providera (modelu) — plan jest deterministyczny, zgodnie z T2.
- Pamięci, profili, persony i TUI — T5/T6/T7/T8.
- Zachowania po `SIGKILL` **perimetru** (a nie hosta); testy zabijają hosta.
- Wielu równoległych hostów na jednej bazie (WAL to znosi, ale nie ma testu).
- Kontraktu 0.2 na żywo: binarka na tym branchu (po merge T4) raportuje
  `0.1`; host akceptuje każdy `0.x` (zgodność po major), a `0.2` przejdzie
  ten sam handshake — sprawdzone testem jednostkowym, nie live.
