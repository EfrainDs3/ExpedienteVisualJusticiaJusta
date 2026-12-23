BEGIN;

ALTER TABLE documents ADD COLUMN IF NOT EXISTS activity_analysis_at timestamptz;
ALTER TABLE activities ADD COLUMN IF NOT EXISTS pdf_key varchar(130);
ALTER TABLE activities ADD COLUMN IF NOT EXISTS manually_edited boolean NOT NULL DEFAULT false;
ALTER TABLE activities ADD COLUMN IF NOT EXISTS pdf_excluded boolean NOT NULL DEFAULT false;
ALTER TABLE activities ADD COLUMN IF NOT EXISTS pdf_state text CHECK (pdf_state IN ('draft', 'confirmed', 'discarded'));
CREATE UNIQUE INDEX IF NOT EXISTS activities_pdf_key ON activities(case_id, pdf_key);

COMMIT;
