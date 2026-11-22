# Steam Price & Discount Data Warehouse

Infrastructure and data-acquisition repository for a PostgreSQL star schema that correlates Steam game catalogue metadata, US/USD price history, sale events and game engines.

## Implemented now

- PostgreSQL, Metabase and Apache Hop Docker Compose services
- Initial `stg`, `dwh` and `ops` PostgreSQL schemas
- Hugging Face catalogue download script
- Stable Parquet and CSV exports
- Dataset manifest and SHA-256 hashes
- Git ignore rules for local datasets, caches and secrets
- Static validation Make targets

## Dataset policy

The FronkonGames catalogue is **not committed to Git**. It is downloaded with:

```python
from datasets import load_dataset

ds = load_dataset("FronkonGames/steam-games-dataset")
```

Local exports are written only under:

```text
data/raw/huggingface/
data/cache/huggingface/
data/manifests/
```

The `data/` directory, `.env`, CSV files and Parquet files are excluded by `.gitignore`.

## Python setup

```bash
cd /home/mo7sen007/DSI/Tp_datawarehouse/mini_projet/steam_prices_analysis
cp .env.example .env
make venv
make install
make test
```

Edit `.env` and replace `change-me` only for Docker database credentials. Do not add the real ITAD API key yet; it belongs in environment variables and must never be committed.

## Download the catalogue

```bash
make data
```

To select the exact default branch revision or a commit/tag:

```bash
.venv/bin/python collect/download_hf_catalogue.py --revision main
```

To force a cache redownload:

```bash
make data-refresh
```

Useful outputs:

- `data/raw/huggingface/steam_games_<split>.parquet`
- `data/raw/huggingface/steam_games_<split>.csv`
- `data/manifests/huggingface_catalogue_manifest.json`
- `data/manifests/huggingface_catalogue_profile.json`

The manifest records the requested and resolved revision, split row counts, column names and export hashes.

## Docker setup

Docker socket access is a one-time environment setup. It requires the user’s password:

```bash
sudo usermod -aG docker "$USER"
newgrp docker
```

If Docker or Compose is absent on Arch:

```bash
sudo pacman -S docker docker-compose
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
newgrp docker
```

Verify access:

```bash
docker ps
docker run --rm hello-world
```

Then start PostgreSQL and Metabase:

```bash
make up
make ps
```

Services:

- PostgreSQL: `127.0.0.1:5433`
- Metabase: `http://127.0.0.1:3000`
- Database: `steam_dw`
- Database user: `dw`

## Docker commands

```bash
make logs
make ps
make down
```

To destroy all database and Metabase data (destructive):

```bash
docker compose down -v
```

## Local PostgreSQL fallback

The Docker database can also be checked from the host after startup:

```bash
PGPASSWORD='change-me' psql -h 127.0.0.1 -p 5433 -U dw -d steam_dw \
  -c '\dn'
```

## Licence and source record

- Catalogue: FronkonGames/steam-games-dataset
- Licence: MIT according to the current Hugging Face/Kaggle source card; record the exact downloaded revision and verify it in the report.
- Keep the source URL and download timestamp in `data/manifests/`.
- ITAD data is not collected by this infrastructure script and may not be committed.

## Next implementation stages

1. Profile split names and columns, then build paid-game selection.
2. Run the 50-game ITAD pilot and prove >=2.5M target rows.
3. Add staging and star-schema DDL.
4. Add Hop pipelines and workflow.
5. Add Wikidata engine mapping and sale-event CSV.
6. Add Metabase models/dashboard and MOLAP benchmark.
