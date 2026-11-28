.PHONY: verify test demo ci lint verify-full

# Dowody do GATES.md: uruchamia komendy, odswieza checks/evidence.json + craft.json
# i sprawdza, czy dokumenty nie wrocily do starych liczb.
verify:
	python3 scripts/verify.py
	cd scripts && python3 -m unittest test_check_docs.py
	python3 scripts/check_docs.py
	cd host && python3 -m unittest discover -s tests
	python3 scripts/verify.py --assert
	@echo "VERIFY OK"

test-host:
	cd host && python3 -m unittest discover -s tests

# fmt + clippy. Brak komponentu = blad (exit 1), bo nie da sie potwierdzic
# bramki; dlatego lint NIE jest w `verify` (pre-commit musi dzialac lokalnie
# bez komponentow). Po T9b fmt i clippy sa zielone, wiec `verify-full` przechodzi.
lint:
	@set -e; missing=0; \
	if cargo fmt --version >/dev/null 2>&1; then \
		cd app && cargo fmt --check; \
		cd ..; \
	else \
		echo "LINT FAIL: brak rustfmt w toolchainie $$(rustc --version 2>/dev/null | cut -d' ' -f2)"; \
		missing=1; \
	fi; \
	if cargo clippy --version >/dev/null 2>&1; then \
		cd app && cargo clippy --all-targets -- -D warnings; \
	else \
		echo "LINT FAIL: brak clippy w toolchainie $$(rustc --version 2>/dev/null | cut -d' ' -f2)"; \
		missing=1; \
	fi; \
	if [ $$missing -ne 0 ]; then \
		echo "  To bramka jakosci, nie zielony wynik: rustup component add rustfmt clippy"; \
		exit 1; \
	fi

# Bramka: verify + lint. CI instaluje komponenty i wola wlasnie to;
# lokalnie dziala, gdy rustfmt/clippy sa obecne (po T9b sa).
verify-full: verify lint
	@echo "VERIFY-FULL OK"

# To samo, co hosted CI (GitHub Actions nie ma minut: billing) — bramka lokalna.
ci: verify-full

test:
	cd app && cargo test

demo:
	cd app && cargo run --quiet -- demo
