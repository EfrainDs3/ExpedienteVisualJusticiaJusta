BEGIN;

ALTER TABLE documents ADD COLUMN IF NOT EXISTS stage_analysis jsonb;
ALTER TABLE cases ADD COLUMN IF NOT EXISTS stages_confirmed_by bigint REFERENCES users(id);
ALTER TABLE cases ADD COLUMN IF NOT EXISTS stages_confirmed_at timestamptz;

COMMIT;
