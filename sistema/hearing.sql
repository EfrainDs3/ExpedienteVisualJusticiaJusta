BEGIN;

ALTER TABLE cases ADD COLUMN IF NOT EXISTS court varchar(200) NOT NULL DEFAULT '';
ALTER TABLE cases ADD COLUMN IF NOT EXISTS judge varchar(150) NOT NULL DEFAULT '';
ALTER TABLE cases ADD COLUMN IF NOT EXISTS formalization_date date;
ALTER TABLE cases ADD COLUMN IF NOT EXISTS hearing_at timestamp;
ALTER TABLE cases ADD COLUMN IF NOT EXISTS hearing_manual boolean NOT NULL DEFAULT false;
ALTER TABLE cases ADD COLUMN IF NOT EXISTS court_manual boolean NOT NULL DEFAULT false;
ALTER TABLE cases ADD COLUMN IF NOT EXISTS judge_manual boolean NOT NULL DEFAULT false;
ALTER TABLE cases ADD COLUMN IF NOT EXISTS formalization_manual boolean NOT NULL DEFAULT false;
ALTER TABLE cases ADD COLUMN IF NOT EXISTS hearing_location varchar(200) NOT NULL DEFAULT '';
ALTER TABLE cases ADD COLUMN IF NOT EXISTS hearing_scope text NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS hearing_blocks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    case_id bigint NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    section text NOT NULL CHECK (section IN ('apertura', 'prueba', 'cierre')),
    position integer NOT NULL DEFAULT 10 CHECK (position BETWEEN 1 AND 999),
    title varchar(200) NOT NULL,
    cue varchar(500) NOT NULL DEFAULT '',
    script text NOT NULL,
    document_id bigint,
    page_from integer,
    FOREIGN KEY (case_id, document_id) REFERENCES documents(case_id, id),
    CHECK (page_from IS NULL OR (document_id IS NOT NULL AND page_from >= 1))
);
CREATE INDEX IF NOT EXISTS hearing_blocks_case ON hearing_blocks(case_id, section, position, id);

GRANT SELECT, INSERT, UPDATE ON hearing_blocks TO expediente;
GRANT USAGE ON SEQUENCE hearing_blocks_id_seq TO expediente;

COMMIT;
