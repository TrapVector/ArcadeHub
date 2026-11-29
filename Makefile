# Every target runs through uv, so it uses the locked environment.
.PHONY: fmt lint types test e2e secrets check

REPORTS := reports

fmt:
	uv run ruff check --fix .
	uv run ruff format .

lint:
	uv run ruff check .
	uv run ruff format --check .

types:
	uv run mypy

test:
	uv run pytest -m "not e2e" --junitxml=$(REPORTS)/pytest.xml

e2e:
	uv run pytest -m e2e --junitxml=$(REPORTS)/e2e.xml

# Scans the git history; the working tree is scanned by CI once committed.
secrets:
	gitleaks git --redact --no-banner .

check: lint types test e2e secrets
