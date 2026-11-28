.PHONY: verify test demo ci lint verify-full

# Dowody do GATES.md: uruchamia komendy, odswieza checks/evidence.json + craft.json
# i sprawdza, czy dokumenty nie wrocily do starych liczb.
verify:
	python3 scripts/verify.py
	cd scripts && python3 -m unittest test_check_docs.py
	python3 scripts/check_docs.py
	python3 scripts/verify.py --assert
	@echo "VERIFY OK"

# fmt + clippy. Lokalny toolchain 1.99.1 nie ma tych komponentow — wtedy LINT
# jest jawnie pomijany, zeby `make verify` (pre-commit) dzialal bez nich.
lint:
	@set -e; missing=0; \
	if cargo fmt --version >/dev/null 2>&1; then \
		cd app && cargo fmt --check; \
		cd ..; \
	else \
		echo "LINT SKIPPED: brak rustfmt w toolchainie $$(rustc --version 2>/dev/null | cut -d' ' -f2)"; \
		missing=1; \
	fi; \
	if cargo clippy --version >/dev/null 2>&1; then \
		cd app && cargo clippy --all-targets -- -D warnings; \
	else \
		echo "LINT SKIPPED: brak clippy w toolchainie $$(rustc --version 2>/dev/null | cut -d' ' -f2)"; \
		missing=1; \
	fi; \
	if [ $$missing -eq 1 ]; then \
		echo "  Zainstaluj: rustup component add rustfmt clippy"; \
	fi

# Pelna bramka: verify + lint. CI instaluje komponenty i wola wlasnie to.
verify-full: verify lint
	@echo "VERIFY-FULL OK"

# To samo, co hosted CI (GitHub Actions nie ma minut: billing) — bramka lokalna.
ci: verify-full

test:
	cd app && cargo test

demo:
	cd app && cargo run --quiet -- demo
