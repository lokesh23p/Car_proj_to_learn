-- AutoDiag Apache AGE schema initialisation.
-- Run via: python -m backend.scripts.init_knowledge_graph
-- Idempotent — safe to run multiple times.

LOAD 'age';
SET search_path = ag_catalog, '$user', public;

CREATE EXTENSION IF NOT EXISTS age;

-- Create the three graphs if they do not already exist.
-- Using existence check instead of catching SQLSTATE to avoid masking real errors.
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM ag_catalog.ag_graph WHERE name = 'autodiag_semantic'
  ) THEN
    PERFORM ag_catalog.create_graph('autodiag_semantic');
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM ag_catalog.ag_graph WHERE name = 'autodiag_episodic'
  ) THEN
    PERFORM ag_catalog.create_graph('autodiag_episodic');
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM ag_catalog.ag_graph WHERE name = 'autodiag_procedural'
  ) THEN
    PERFORM ag_catalog.create_graph('autodiag_procedural');
  END IF;
END
$$;

-- NOTE: Label-level indexes (e.g. idx_dtc_code) are created by
-- init_knowledge_graph.py AFTER the seeders run, because AGE label tables
-- (autodiag_semantic."DTC") do not exist until the first node is upserted.
