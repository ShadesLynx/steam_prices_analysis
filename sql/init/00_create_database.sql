CREATE SCHEMA IF NOT EXISTS stg;
CREATE SCHEMA IF NOT EXISTS dwh;
CREATE SCHEMA IF NOT EXISTS ops;

CREATE TABLE IF NOT EXISTS ops.dataset_manifest (
  manifest_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  dataset_id text NOT NULL,
  revision text,
  licence text,
  downloaded_at timestamptz NOT NULL DEFAULT now(),
  split_name text,
  row_count bigint,
  sha256 text,
  local_path text,
  details jsonb
);
