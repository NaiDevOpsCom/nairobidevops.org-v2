PY ?= .venv/bin/python
PIP ?= .venv/bin/pip

.PHONY: venv install run migrate check-setup test lint typecheck gate compile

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

test:
	.venv/bin/pytest -q

lint:
	.venv/bin/ruff check . && .venv/bin/ruff format --check .

typecheck:
	.venv/bin/mypy .

# Local gate subset available at scaffold stage (Task Plan "Local gate")
gate: lint typecheck test
	$(PY) manage.py check
	$(PY) scripts/check_deploy.py
	$(PY) manage.py makemigrations --check --dry-run
	$(PY) scripts/check_migrations.py
	.venv/bin/pip check
	.venv/bin/pip-audit -r requirements.txt

# Regenerate hashed lockfiles after editing the .in files
compile:
	.venv/bin/pip-compile --generate-hashes --allow-unsafe -o requirements.txt requirements.in
	.venv/bin/pip-compile --generate-hashes --allow-unsafe -o requirements-dev.txt requirements-dev.in
