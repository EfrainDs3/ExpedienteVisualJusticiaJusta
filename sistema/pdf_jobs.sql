BEGIN;
CREATE TABLE IF NOT EXISTS pdf_jobs (
    id uuid PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    session_version integer NOT NULL,
    case_id bigint,
    operation text NOT NULL,
    parameters jsonb,
    payload bytea,
    result jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);
CREATE INDEX IF NOT EXISTS pdf_jobs_pending ON pdf_jobs(created_at) WHERE finished_at IS NULL;
GRANT SELECT, INSERT, UPDATE, DELETE ON pdf_jobs TO expediente;
COMMIT;
