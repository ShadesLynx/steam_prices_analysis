SHELL := /bin/bash

.PHONY: help venv install test config up down ps logs data data-refresh extract etl dashboard benchmark clean-data

help:
	@echo "make venv          - create local Python environment"
	@echo "make install       - install Python dependencies"
	@echo "make test          - run static checks"
	@echo "make config        - copy .env.example to .env"
	@echo "make up            - start PostgreSQL and Metabase"
	@echo "make ps/down/logs  - manage Docker services"
	@echo "make data          - download and export the HF catalogue"
	@echo "make data-refresh  - force-redownload the HF catalogue"
	@echo "make extract       - catalogue CSV + ITAD history (needs ITAD_API_KEY) + Wikidata engines"
	@echo "make etl HOP_HOME=... - run the Hop workflow"
	@echo "make dashboard     - build the Metabase dashboard"
	@echo "make benchmark     - MOLAP benchmark"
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

extract: data
	.venv/bin/python collect/export_flat_csv.py
	.venv/bin/python collect/itad_collect.py --sample 1000
	.venv/bin/python collect/wikidata_engines.py

etl:
	$(HOP_HOME)/hop-run.sh -j steam_dw -e local -r local -f $(CURDIR)/hop/wf_main.hwf

dashboard:
	.venv/bin/python dashboard/metabase_setup.py

benchmark:
	.venv/bin/python sql/molap/03_benchmark.py

clean-data:
	@python3 - <<'PY'
	import pathlib
	import shutil
	for path in (pathlib.Path('data'),):
	    if path.exists():
	        shutil.rmtree(path)
	print('Removed local data/ directory')
	PY
