#!/usr/bin/env python3
"""Download the FronkonGames HF catalogue once and create stable local exports.

The dataset is deliberately excluded from Git by .gitignore.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import sys

DATASET_ID = "FronkonGames/steam-games-dataset"
LICENSE_ID = "MIT"


def sha256_file(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def export_rows(dataset, split_name: str, data_dir: pathlib.Path) -> dict:
    split = dataset[split_name]

    parquet_path = data_dir / f"steam_games_{split_name}.parquet"
    csv_path = data_dir / f"steam_games_{split_name}.csv"

    dataframe = split.to_pandas()
    dataframe.to_parquet(parquet_path, index=False, engine="pyarrow")
    dataframe.to_csv(csv_path, index=False)

    profile = {
        "split": split_name,
        "rows": len(split),
        "columns": list(split.column_names),
        "column_count": len(split.column_names),
        "parquet_bytes": parquet_path.stat().st_size,
        "parquet_sha256": sha256_file(parquet_path),
        "csv_bytes": csv_path.stat().st_size,
        "csv_sha256": sha256_file(csv_path),
    }
    return profile


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Download the FronkonGames Steam catalogue")
    parser.add_argument("--revision", default="main", help="HF revision, tag or commit SHA")
    parser.add_argument("--refresh", action="store_true", help="Do not reuse HF cache")
    parser.add_argument("--split", action="append", help="Optional split name (repeatable)")
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    try:
        from datasets import load_dataset
        from huggingface_hub import HfApi
    except ImportError as exc:
        print("Missing dependencies. Run: pip install -r requirements.txt", file=sys.stderr)
        print(exc, file=sys.stderr)
        return 2

    project_root = pathlib.Path(__file__).resolve().parents[1]
    raw_dir = project_root / "data" / "raw" / "huggingface"
    cache_dir = project_root / "data" / "cache" / "huggingface"
    manifest_dir = project_root / "data" / "manifests"
    raw_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir.mkdir(parents=True, exist_ok=True)

    print(f"Loading {DATASET_ID} revision={args.revision}")
    hf_api = HfApi()
    revision_info = hf_api.dataset_info(repo_id=DATASET_ID, revision=args.revision)
    resolved_revision = getattr(revision_info, "sha", args.revision)
    last_modified = getattr(revision_info, "last_modified", None)

    download_mode = {"cache_dir": str(cache_dir)}
    if args.refresh:
        download_mode["download_mode"] = "force_redownload"

    dataset = load_dataset(DATASET_ID, revision=args.revision, **download_mode)

    split_names = args.split or list(dataset.keys())
    unknown = [name for name in split_names if name not in dataset]
    if unknown:
        print(f"Unknown split(s): {unknown}; available={list(dataset.keys())}", file=sys.stderr)
        return 2

    profiles = []
    for split_name in split_names:
        profile = export_rows(dataset, split_name, raw_dir)
        profiles.append(profile)
        print(f"Exported {profile['rows']} rows / {profile['column_count']} columns: {split_name}")

    manifest = {
        "dataset_id": DATASET_ID,
        "requested_revision": args.revision,
        "resolved_revision": resolved_revision,
        "source_last_modified_utc": last_modified.isoformat() if last_modified else None,
        "license": LICENSE_ID,
        "downloaded_at_utc": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
        "splits": profiles,
    }

    manifest_path = manifest_dir / "huggingface_catalogue_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote manifest: {manifest_path}")

    profile_path = manifest_dir / "huggingface_catalogue_profile.json"
    profile_path.write_text(json.dumps({"available_splits": list(dataset.keys()), **manifest}, indent=2), encoding="utf-8")

    print("The dataset itself is local and excluded by .gitignore.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
