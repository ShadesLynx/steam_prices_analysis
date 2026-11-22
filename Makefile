SHELL := /bin/bash

.PHONY: help venv install test config up down ps logs data data-refresh clean-data

help:
	@echo "make venv          - create local Python environment"
	@echo "make install       - install Python dependencies"
	@echo "make test          - run static checks"
	@echo "make config        - copy .env.example to .env"
	@echo "make up            - start PostgreSQL and Metabase"
	@echo "make ps/down/logs  - manage Docker services"
	@echo "make data          - download and export the HF catalogue"
	@echo "make data-refresh  - force-redownload the HF catalogue"
	@echo "make clean-data    - delete local downloaded data"

venv:
	python3 -m venv .venv

install: venv
	.venv/bin/pip install --upgrade pip
	.venv/bin/pip install -r requirements.txt

config:
	@test -f .env || cp .env.example .env
	@echo "Edit .env and replace change-me before production use"

test:
	python3 -m compileall -q collect
	docker compose config --quiet
	@echo "Static checks passed"

up:
	docker compose up -d postgres metabase

down:
	docker compose down

ps:
	docker compose ps

logs:
	docker compose logs -f postgres metabase

data:
	.venv/bin/python collect/download_hf_catalogue.py

data-refresh:
	.venv/bin/python collect/download_hf_catalogue.py --refresh

clean-data:
	@python3 - <<'PY'
	import pathlib
	import shutil
	for path in (pathlib.Path('data'),):
	    if path.exists():
	        shutil.rmtree(path)
	print('Removed local data/ directory')
	PY
