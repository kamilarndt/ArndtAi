# Szablony startowe (T19, #24)

Start projektu jednym szablonem zamiast składania profil + pamięć + skille
ręcznie (film 52JX83rGPLc, empty factory).

| szablon | profil (pamięć) | do czego |
|---|---|---|
| `pilot-badacz` | `research` (`pro`, FTS) | research: czytanie źródeł, notatki, zero zapisu |
| `pilot-pisarz` | `writer` (`lite` + zalążek vaulta) | pisanie i redakcja tekstu w workspace |
| `pilot-ops` | `ops` (`pro`, tick + review) | ops: stan, powiadomienia, pamięć, kolejka review |

Użycie:

```sh
python3 host/run.py --init pilot-badacz -w /tmp/ws   # kopia do workspace
python3 host/run.py --init --list                    # dostępne szablony
python3 host/run.py -w /tmp/ws --profile research --show-context "notatki"
```

Zasady kopiowania (`--init`):

- kopiuje całe drzewo szablonu do workspace, tworząc katalogi;
- istniejący plik = `SKIP` z wpisem, bez nadpisywania (exit 0);
- nieznany szablon (także `..`/ścieżka) = exit 2, zero kopiowania;
- szablony nie mają sekretów ani aktywnych polityk: `policies/` zawiera
  tylko `README.md` (default-deny po inicjalizacji, jak T13a) — reguły
  aktywujesz, kopiując przykład z `host/examples/policies/` do
  `<ws>/policies/*.json`.
