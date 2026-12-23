BEGIN;

ALTER TABLE documents ADD COLUMN IF NOT EXISTS drive_url text;
ALTER TABLE documents ALTER COLUMN page_count DROP NOT NULL;
ALTER TABLE documents ALTER COLUMN size_bytes DROP NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'documents'::regclass AND conname = 'documents_source_kind') THEN
        ALTER TABLE documents ADD CONSTRAINT documents_source_kind CHECK (
            (drive_url IS NULL AND page_count IS NOT NULL AND size_bytes IS NOT NULL)
            OR (drive_url IS NOT NULL AND page_count IS NULL AND size_bytes IS NULL)
        );
    END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS documents_drive_link_per_case
    ON documents(case_id, split_part(drive_url, '?', 1)) WHERE drive_url IS NOT NULL;

COMMIT;
