PY ?= .venv/bin/python
PIP ?= .venv/bin/pip

.PHONY: venv install run migrate check-setup test test-tools lint typecheck \
	check check-migrations check-deps check-deploy gate compile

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
# CI (.github/workflows/backend-ci.yml) runs these same targets one step at a
# time, so a check cannot pass here and fail there. Add a new check as a target,
# then add it to `gate` and to the workflow.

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

check-deps:
	.venv/bin/pip check
	.venv/bin/pip-audit -r requirements.txt

check:
	$(PY) manage.py check

# Production settings must load and pass Django's deploy checks. The script
# (scripts/check_deploy.py) allows only the warnings staged in deliberately, and
# generates a throwaway secret key when none is configured.
check-deploy:
	$(PY) scripts/check_deploy.py

# Local gate (Task Plan "Local gate"), backend half
gate: lint typecheck check-migrations test check-deps check check-deploy

# Tests for tools/github-issues, which also validate the plan files. Not part of
# `gate` because it is not backend code; CI runs it as its own step.
test-tools:
	cd .. && backend/.venv/bin/pytest -q tools/github-issues

# Regenerate hashed lockfiles after editing the .in files
compile:
	.venv/bin/pip-compile --generate-hashes --allow-unsafe -o requirements.txt requirements.in
	.venv/bin/pip-compile --generate-hashes --allow-unsafe -o requirements-dev.txt requirements-dev.in
