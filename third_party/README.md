# third_party — vendored grok-build (G71)

Klocki markdown/TUI z mirroru **grok-build** (SpaceXAI, Apache-2.0),
skopiowane 2026-12-10, bez modyfikacji kodu renderingu.

- Źródło: `/home/karndt/projects/_refs/grok-build/crates/codegen/`
  (`xai-grok-markdown-core`, `xai-grok-markdown`, `xai-ratatui-inline`,
  `xai-ratatui-textarea`)
- `SOURCE_REV` mirroru: `559751fdcec02d413e4c57c8832ab275e4f44980`
  (stan plików mirroru: 2026-11-14)
- Licencja: Apache-2.0 — pełny tekst w `LICENSE.grok-build`
  (kopia root `LICENSE` mirroru). Paczka `xai-*` zachowuje oryginalne
  nazwy, żeby diff z upstream był czytelny.

## Co wzięte, co pominięte

Wzięte (liście, ~45 plików src + assets/build.rs):

| katalog | pakiet | rola |
|---|---|---|
| `markdown-core/` | `xai-grok-markdown-core` | headless analiza markdown (pulldown-cmark + strum) |
| `markdown/` | `xai-grok-markdown` | streaming renderer na ratatui |
| `ratatui-inline/` | `xai-ratatui-inline` | fork viewportu Terminal (inline) |
| `ratatui-textarea/` | `xai-ratatui-textarea` | edytor textarea na ratatui |

Pominięte przy kopiowaniu: `target/`, `.git/`, `fuzz/`, `benches/`,
`bin/` (binarki pomocnicze playground niepotrzebne w app).
W manifestach mechanicznie: jawne wersje zamiast `workspace = true`,
własny `[workspace]`, usunięte `[[bin]]`/`[[bench]]` (katalogów nie ma)
i `[lints] workspace` (nie ma workspace'u mirroru). `src/` identyczne
z mirroru (`diff -r` czysty) — weryfikacja w G71.

Celowo NIE wzięte z workspace'a mirroru:

- `xai-grok-pager-render` — ciągnie `ratatui` z extra features,
  `ratatui-core`, `xai-tty-utils` z **asynchronicznym runtime tokio**;
  za ciężkie jak na obecną potrzebę (tylko renderer markdown).
- `xai-grok-shared` — hub z wewnętrznymi zależnościami `xai-*` i path-dep
  poza publicznym `crates/`; vendoring pociągnąłby pół workspace'a.
- `xai-grok-config` i reszta workspace'a — proxy-typy, crypto, config-merge;
  poza zakresem (TUI potrzebuje tylko renderingu).
- Decyzja S800: VENDOR-CZĘŚĆ (4 klocki, liście). Pager/config — poza zakresem.

## Podpięcie

`app/Cargo.toml`: path-dependencies na 4 klocki, `default-features = false`
wszędzie; `xai-grok-markdown` BEZ feature `playground`.
`rust-version`: 1.80 → **1.94** (= pin mirroru, `rust-toolchain.toml`
1.94.0). Dlaczego nie 1.85: kod klocków to edition 2024 (twarde minimum
1.85), ale jedyne zweryfikowane drzewo (syntect 5.3 + default-onig,
two-face 0.4, onig_sys kompilowany z C) pochodzi z pinu 1.94.0 mirroru;
niższych wersji lokalnie nie zweryfikowano, więc zadeklarowano pin.

## Atrybucja i NOTICE

- `LICENSE.grok-build` — Apache-2.0 mirroru.
- `NOTICE.ratatui-inline` / `NOTICE.ratatui-textarea` — kopie `NOTICE`
  z obu forków ratatui (pochodzenie kodu, upstream, copyright).
- `THIRD-PARTY-NOTICES.vendored` — 91 wpisów per-package wyciętych
  automatycznie z root `THIRD-PARTY-NOTICES` mirroru dla nowych pakietów
  z `app/Cargo.lock` (ścieżka pełnego tekstu w nagłówku pliku).
  Brak wpisów dla samych 4 klocków `xai-*` (first-party xAI, pokryte
  `LICENSE.grok-build`).

## Dowód integracji

`app/tests/vendor_markdown_smoke.rs` — jeden test: nagłówek, kod z językiem,
tabela i link przez `render_markdown_ratatui_full`. Bez podpinania pod TUI.
