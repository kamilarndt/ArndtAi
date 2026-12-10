# MCP Contract — M0

**Wersja:** 0.6 (2026-12-10)  
**Transport:** stdio (JSON-RPC)  
**Właściciel cyklu życia:** rdzeń (spawn, healthcheck, shutdown)

## Zmiany

- **0.6 (2026-12-10):** dodano narzędzie `web.fetch` (T27, #32) — kontrolowany
  odczyt `http://` przez allowlistę `.agent/web.json`, klasa `read`. SSRF po
  DNS/przed connect, zero redirectów, cap + timeout. Kontrakt wymaga T25/0.5
  jako bazy (zmergowane w main przed tym rebase; patrz G69).
- **0.5 (2026-12-10):** dodano narzędzie `shell.exec` (Faza 1, T25, #30):
  sandboxed wykonanie read-only (`ls`, `git status/diff/log`) BEZ powłoki
  (`Command` bezpośrednio na argv[0], brak interpretacji `;|&$`), `cwd`
  w workspace (te same bramki co `resolve_dir`), env wyczyszczone (tylko
  `PATH`, zero sekretów), stdout/stderr z cap 64 KB każdy (`truncated`),
  timeout domyślnie 10 s / max 60 s (kill + `TIMEOUT`, klasa
  `irreversible` — nigdy retry). Klient 0.5 akceptuje perimetr 0.4 (ten sam
  major, minor serwera ≤ klienta — jak T1); starszy serwer po prostu nie
  wystawia nowego narzędzia.
- **0.4 (2026-11-30):** dodano narzędzie `fs.list` (odczyt katalogu: wpisy
  `{name,type,size}`, sortowane po nazwie, limit 1000 wpisów z flagą
  `truncated`). Klasa efektu `read`; te same bramki sandboxa co `fs.read`
  (bez `..`, bez ścieżek absolutnych, symlink poza workspace odrzucony,
  `.agent` niedostępny). Klient 0.4 akceptuje perimetr 0.3 — starszy serwer
  po prostu nie wystawia nowego narzędzia.
- **0.3 (2026-11-28):** dodano kod błędu `UNKNOWN` (efekt mógł zajść — nie
  powtarzaj; używany po crashu dla klas `non_idempotent`/`irreversible`)
  oraz tryb serwera `--stateless` (perimetr nie czyta i nie pisze `steps`/
  `sessions`; jedynym writerem jest host). Reszta bez zmian: klient 0.x
  akceptuje serwer o minor ≤ swojego, więc perimetr 0.2 nadal działa.
- **0.2 (2026-11-13):** dodano `fs.append`; doprecyzowano, że detektor dryfu
  dotyczy tylko narzędzi ze side-effectem (`fs.write`, `fs.append`,
  `notify.send`), a `fs.read` nie jest powtarzalnym dryfem.
- 0.1 (2026-11-12): pierwsza wersja — `fs.read`, `fs.write`, `notify.send`.

## Narzędzia M0

| Narzędzie | Opis | Side-effect |
|-----------|------|-------------|
| `fs.read` | Odczyt pliku z dozwolonego workspace | nie |
| `fs.list` | Lista wpisów katalogu w dozwolonym workspace | nie |
| `fs.write` | Zapis pliku w dozwolonym workspace | tak |
| `fs.append` | Dopisanie na końcu pliku w dozwolonym workspace | tak |
| `notify.send` | Wysłanie powiadomienia | tak |
| `skill.load` | Wczytanie treści skilla z listy w promptcie | nie |
| `memory.ingest` | Kopia pliku workspace do second brainu (`.agent-memory/vault`) + wpis w `index.md` | tak |
| `shell.exec` | Sandboxowane polecenia read-only bez powłoki (`ls`, `git status/diff/log`) | tak (irreversible — timeout kill, zero retry) |
| `web.fetch` (0.6) | Pobranie URL przez allowlistę domen | nie |

## Wspólne zasady

- Każde wywołanie zawiera `task_id`, `session_id`, `step_id`.
- Timeout domyślny: 30 s (konfigurowalny per narzędzie).
- Perimeter waliduje argumenty i ścieżki przed wykonaniem.
- Błędy zwracane jako ustrukturyzowane JSON (nie tylko tekst).

## Error codes

| Kod | Znaczenie | Retry |
|-----|-----------|-------|
| `DENIED` | Odrzucone przez politykę / allowlist / sandbox | nie |
| `NOT_FOUND` | Plik nie istnieje | nie |
| `IO_ERROR` | Błąd I/O | tak (ograniczone) |
| `TIMEOUT` | Przekroczony czas | nie |
| `SCHEMA_ERROR` | Niepoprawne argumenty | nie |
| `UNKNOWN` (0.3) | Efekt mógł zajść, wyniku nie ma (np. krok po crashu) | **nie — nie powtarzaj** |

`UNKNOWN` jest jedynym kodem, który mówi „nie wiadomo”, a nie „nie udało
się”. Klient nie może po nim powtórzyć tego samego efektu pod nowym
`step_id`; dla klasy `read` perimetr nie używa `UNKNOWN` (błąd to zwykły
`failed`). Historyczny kod `SKIPPED` z perimetru 0.2 ma to samo znaczenie
dla klienta 0.3.

## Tryb `--stateless` (0.3)

`ardntai mcp --stateless` uruchamia ten sam perimetr bez własnego stanu:
koperta i schematy są nadal walidowane, narzędzia wykonują się normalnie,
ale serwer nie tworzy ani nie czyta `.agent/state.db` (`sessions`/`steps`).
Deduplikacja `step_id` i `proposed → done/unknown` należą do jedynego
writera — hosta. Domyślnie flaga jest wyłączona (stary rdzeń bez zmian).

## fs.read

**Input:**
```json
{
  "path": "string (relative to workspace)"
}
```

**Output:**
```json
{
  "content": "string",
  "size": "number"
}
```

## fs.list

**Input:**
```json
{
  "path": "string (relative to workspace, default \".\")"
}
```

`path` jest opcjonalny (domyślnie `.`, czyli korzeń workspace'u).

**Output:**
```json
{
  "entries": [
    { "name": "a.txt", "type": "file | dir | symlink", "size": 123 }
  ],
  "count": 1,
  "truncated": false
}
```

- Wpisy sortowane rosnąco po `name`; `size` to rozmiar z `lstat` (symlink
  raportowany jako `symlink`, bez podążania za celem).
- Limit 1000 wpisów: `count` to liczba zwróconych, `truncated` mówi, że
  katalog ma więcej. Przekroczenie limitu nie jest błędem.
- Brak katalogu albo ścieżka wskazująca plik to `IO_ERROR`; wyjście poza
  workspace, `..`, ścieżka absolutna i `.agent` to `DENIED`.

## fs.write

**Input:**
```json
{
  "path": "string (relative to workspace)",
  "content": "string"
}
```

**Sandbox (obowiązkowy):**
- Tylko ścieżki wewnątrz skonfigurowanego `workspace_root`.
- Odrzucenie `..`, absolutnych ścieżek i symlinków wychodzących poza workspace.
- Limit rozmiaru treści (konfigurowalny, domyślnie 1 MB).
- Zapis atomowy (temp + rename).

**Output:**
```json
{
  "bytes_written": "number"
}
```

## fs.append

**Input:**
```json
{
  "path": "string (relative to workspace)",
  "content": "string"
}
```

Semantyka: dopisuje `content` na końcu pliku; tworzy plik, jeśli go nie ma.
Nigdy nie obcina istniejącej treści.

**Sandbox:** identyczny jak `fs.write` (wnętrze `workspace_root`, bez `..`,
bez ścieżek absolutnych, bez symlinków wychodzących na zewnątrz, limit 1 MB).

**Output:**
```json
{
  "bytes_written": "number"
}
```

`bytes_written` to liczba **dopisanych** bajtów, nie rozmiar pliku.

## notify.send

**Input:**
```json
{
  "channel": "string",
  "message": "string"
}
```

**Output:**
```json
{
  "status": "queued | sent"
}
```

W M0 `notify.send` jest zapisywane przez rdzeń do outbox i wykonywane po commit transakcji.

## shell.exec
**Input:**
```json
{
  "argv": ["git", "status", "--short"],
  "cwd": ".",
  "timeout_ms": 10000,
  "max_bytes": 65536
}
```

Wymagane tylko `argv` (tablica ≥ 1 napisu); `cwd` domyślnie `.`,
`timeout_ms` domyślnie 10000 (dopuszczalne 1–60000), `max_bytes`
domyślnie 65536 (dopuszczalne 1–1048576, cap każdego strumienia z osobna).

**Allowlista Fazy 1 (dokładny kształt argv, porównanie token po tokenie):**
`ls` z flagami tylko z `{-l,-a,-la,-al,-1,--all}` albo ścieżkami
względnymi w workspace; `git` z podkomendą ściśle `status`/`diff`/`log`
(`checkout` i reszta odrzucone) oraz flagami bez ucieczek z repozytorium
(`-C`, `-c`/`--config`, `--git-dir`, `--work-tree`, `--output`,
`--upload-pack`, `--receive-pack`, `--exec` odrzucone także jako
`--flaga=wartość`). Każdy token z metaznakiem powłoki (`;`, `|`, `&`, `$`,
backtick, `\n`, NUL) to `DENIED` przed spawnem — powłoki nie ma, więc
`["ls", ";", "rm", "-rf"]` jest martwym argumentem, ale odrzucamy go
jawnie. `..`, ścieżki absolutne i `.agent` (także w `cwd` i w argv) to
`DENIED`. Nieznany program (spoza `ls`/`git`) to `DENIED`.

**Symlinki w argv (T25-review):** sama składnia nie wystarcza —
`ls link` (`link` → `/etc`) ma czyste tokeny, a czyta poza workspace.
Dlatego każdy token-ścieżka przechodzi pre-spawn resolve względem `dir`
(cwd po `resolve_dir`): ten sam spacer co `resolve` w `fs.read` —
symlink wyprowadzający poza workspace albo w `.agent` to `DENIED`, zero
odczytu. Symlink wewnątrz → wewnątrz jest ALLOW (spójnie z `fs.read`).
Nieistniejący ogon jest legalny (rewizje gita, pathspec).

**Sandbox (obowiązkowy):**
- Bez powłoki: `Command` bezpośrednio na `argv[0]`, `current_dir` w workspace.
- `env` wyczyszczone (tylko `PATH=/usr/bin:/bin`) — zero sekretów w dziecku.
- `stdin` zamknięte; stdout/stderr ściągane równolegle (skończony bufor rur).
- Pod Landlock + bwrap jak reszta perimetru — brak nowych praw, shell nie
  omija istniejącego perimetru.
- Po `timeout_ms` proces jest zabijany (`kill`), wynik to `TIMEOUT`.

**Output:**
```json
{
  "stdout": "string",
  "stderr": "string",
  "exit_code": "number",
  "truncated": "boolean"
}
```

**Kody:** `DENIED` (polityka/allowlista/sandbox), `SCHEMA_ERROR` (zły
kształt argv, pusty argv, timeout/max_bytes poza zakresem), `IO_ERROR`
(spawn nieudany — m.in. brak binarki; nigdy panika), `TIMEOUT` (kill po
limicie). Klasa efektu `irreversible` (at-most-once, nigdy retry).
## web.fetch (0.6)

Kontrolowany odczyt sieci. Klasa efektu `read`, `is_mutating=false`.
**Input:**
```json
{
  "url": "string (http://, host na allowliscie)",
  "max_bytes": "integer? (domyslnie 262144, max 1048576)",
  "timeout_ms": "integer? (domyslnie 15000, max 30000)"
}
```

**Output:**
```json
{
  "status": "kod HTTP",
  "url": "znormalizowany URL",
  "content": "tresc (do max_bytes)",
  "bytes": "liczba bajtow",
  "truncated": "true gdy ucieto do max_bytes"
}
```

Polityka (fail-closed, egzekwowana w perimetrze, `app/src/webfetch.rs`):
- allowlista `<ws>/.agent/web.json` (`{"allow":[...]}`): brak pliku = DENIED
  wszystkiego, zły JSON/kształt = SCHEMA_ERROR;
- dopasowanie: dokładny host albo `*.sufiks` (bez regexów, bez gołej `*`);
- tylko `http://` (perimetr nie negocjuje TLS); `https://` i `userinfo@` = DENIED;
- SSRF: po DNS, przed connect — zakresy prywatne/link-local/metadata
  (`10/8`, `172.16/12`, `192.168/16`, `127/8`, `::1`, `169.254.169.254`,
  `fd00::/8` i pokrewne) to DENIED; literalne IP na allowliście to świadoma
  zgoda operatora, poza `169.254.169.254` (metadata DENIED zawsze);
- redirecty: max 0 — `3xx` z `Location` to DENIED, zero podążania;
- cap: streaming do `max_bytes` (`truncated: true` przy ucięciu);
  timeout łączny `timeout_ms` (`TIMEOUT`); v1 nie dekoduje `chunked`.

Podział judge/perimetr: nieznana domena to `real` u judge, `DENIED` perimetru.

## Lifecycle

1. Rdzeń spawnuje proces perimeter.
2. `initialize` + handshake wersji kontraktu.
3. `tools/list`.
4. `tools/call` (z timeoutem).
5. `shutdown` przy zakończeniu.
