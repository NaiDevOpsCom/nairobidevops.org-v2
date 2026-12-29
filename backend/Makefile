PY ?= .venv/bin/python
PIP ?= .venv/bin/pip
# One --ignore-vuln per id in pip-audit-ignore.txt; comments and blank lines skipped.
AUDIT_IGNORES := $(addprefix --ignore-vuln ,$(shell grep -Eo '^[A-Za-z0-9-]+' pip-audit-ignore.txt))

.PHONY: venv install run migrate check-setup test coverage test-tools lint typecheck \
	check check-migrations check-deps check-security check-deploy gate compile check-sources

venv:
	python3.12 -m venv .venv

install: venv
	$(PIP) install --require-hashes --only-binary=:all: -r requirements-dev.txt

run:
	$(PY) manage.py runserver 127.0.0.1:8000

migrate:
	$(PY) manage.py migrate

check-setup:
	$(PY) manage.py check_setup

# --- Quality gate ---------------------------------------------------------------
# CI (.github/workflows/backend-ci.yml) runs the non-security targets one step
# at a time, so a check cannot pass here and fail there. The security targets
# (`check-deps` and `check-security`) are similarly enforced by the dedicated
# jobs in .github/workflows/security.yml. Add a new check as a target, then add
# it to `gate` and to the relevant workflow.

lint:
	.venv/bin/ruff check .
	.venv/bin/ruff format --check .

typecheck:
	.venv/bin/mypy .

# No model change without a migration, and no column drop or rename
# (expand-then-contract).
check-migrations:
	$(PY) manage.py makemigrations --check --dry-run
	$(PY) scripts/check_migrations.py

# Needs MySQL 8: FULLTEXT, upserts and strict mode cannot be tested on SQLite.
test:
	.venv/bin/pytest -q

# The same run as `test`, also writing coverage.xml for Sonar. CI uses this one.
coverage:
	.venv/bin/pytest -q --cov --cov-report=term --cov-report=xml:coverage.xml

# pip-audit fails on every known vulnerability except the ids listed in
# pip-audit-ignore.txt (policy: docs/quality-gates.md).
check-deps:
	.venv/bin/pip check
	.venv/bin/pip-audit -r requirements.txt $(AUDIT_IGNORES)

# Bandit: Python source security analysis. Fails on any finding; silence a
# false positive with a `# nosec` comment and a reason on the same line.
# Scanner config lives in .security/bandit.yaml (policy: .security/SECURITY-POLICY.md).
check-security:
	.venv/bin/bandit -c ../.security/bandit.yaml -r apps config scripts

check:
	$(PY) manage.py check

# Validate every source YAML file without writing to the database (L07A).
# Malformed configs fail this check before any fetch happens.
check-sources:
	$(PY) manage.py sync_sources --check

# Production settings must load and pass Django's deploy checks. The script
# (scripts/check_deploy.py) allows only the warnings staged in deliberately, and
# generates a throwaway secret key when none is configured.
check-deploy:
	$(PY) scripts/check_deploy.py

# Local gate (Task Plan "Local gate"), backend half
gate: lint typecheck check-migrations test check-sources check-deps check check-deploy check-security

# Tests for tools/github-issues, which also validate the plan files. Not part of
# `gate` because it is not backend code; CI runs it as its own step.
test-tools:
	cd .. && backend/.venv/bin/pytest -q tools/github-issues

# Regenerate hashed lockfiles after editing the .in files
compile:
	.venv/bin/pip-compile --generate-hashes --allow-unsafe -o requirements.txt requirements.in
	.venv/bin/pip-compile --generate-hashes --allow-unsafe -o requirements-dev.txt requirements-dev.in
