PYTHON ?= python3
NODE ?= node
.PHONY: help serve https mcp desktop test test-py test-js test-e2e selftest examples dist data icons check-icons a11y clean-cache

help:
	@echo "Formularly — targets"
	@echo "  make serve      Run the web app + API at http://127.0.0.1:8000"
	@echo "  make https      Run HTTPS + MCP HTTP (for Office add-ins) on :8443"
	@echo "  make mcp        Run the MCP server on stdio"
	@echo "  make desktop    Launch app-mode window (PWA/desktop)"
	@echo "  make test       Run JS + Python parity tests"
	@echo "  make a11y       Run the accessibility and theme contrast audits"
	@echo "  make examples   Rebuild examples/*.docx, *.pptx, *.eqe"
	@echo "  make dist       Rebuild the add-in packages in dist/"
	@echo "  make data       Rebuild app/data/* from the reference fonts/corpora"
	@echo "  make icons      Regenerate assets/generated/ and the project icon copies"
	@echo "  make check-icons  Validate the generated icons and their wiring"

serve:
	cargo run --release -p formularly-cli -- serve --host 127.0.0.1 --port 8000

https:
	cargo run --release -p formularly-cli -- serve --https --host 127.0.0.1 --port 8443 --mcp-port 8765

mcp:
	cargo run --release -p formularly-cli -- mcp --stdio

desktop:
	cargo run --release -p formularly-desktop

test: test-py test-js selftest

test-py:
	$(PYTHON) -m unittest discover -s tests -p 'test_*.py' -q

test-js:
	$(NODE) --test tests/js/*.test.mjs

test-e2e:
	$(PYTHON) tests/e2e/test_browser.py

selftest:
	cargo run --release -p formularly-cli -- selftest

a11y:
	$(PYTHON) scripts/theme_audit.py
	$(PYTHON) scripts/a11y_audit.py

examples:
	$(NODE) scripts/build_examples.mjs --out examples

dist:
	$(NODE) scripts/build_dist.mjs

data:
	$(PYTHON) scripts/build_data.py

icons:
	$(PYTHON) scripts/build_icons.py --sync .

check-icons:
	$(PYTHON) scripts/check_icons.py

clean-cache:
	rm -rf __pycache__ equation_editor/__pycache__ tests/__pycache__
