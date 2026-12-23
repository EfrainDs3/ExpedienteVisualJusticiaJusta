BEGIN;

\getenv app_password APP_DB_PASSWORD
CREATE ROLE expediente LOGIN PASSWORD :'app_password';
REVOKE CONNECT ON DATABASE expediente FROM PUBLIC;
GRANT CONNECT ON DATABASE expediente TO expediente;
GRANT USAGE ON SCHEMA public TO expediente;

CREATE TABLE users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username text NOT NULL UNIQUE CHECK (username ~ '^[a-z0-9][a-z0-9._-]{2,49}$'),
    password_hash text NOT NULL,
    session_version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE cases (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_by bigint NOT NULL REFERENCES users(id),
    reference varchar(80) NOT NULL,
    title varchar(250) NOT NULL,
    summary text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (created_by, reference)
);

CREATE TABLE case_members (
    case_id bigint REFERENCES cases(id) ON DELETE CASCADE,
    user_id bigint REFERENCES users(id) ON DELETE CASCADE,
    role text NOT NULL CHECK (role IN ('owner', 'editor')),
    PRIMARY KEY (case_id, user_id)
);
CREATE INDEX case_members_user ON case_members(user_id, case_id);

CREATE TABLE documents (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    case_id bigint NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    filename varchar(255) NOT NULL,
    page_count integer NOT NULL CHECK (page_count > 0),
    size_bytes integer NOT NULL CHECK (size_bytes BETWEEN 1 AND 20971520),
    uploaded_by bigint NOT NULL REFERENCES users(id),
    uploaded_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (case_id, id)
);

CREATE TABLE document_contents (
    document_id bigint PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    content bytea NOT NULL CHECK (octet_length(content) BETWEEN 1 AND 20971520)
);

CREATE TABLE activities (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    case_id bigint NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    created_by bigint NOT NULL REFERENCES users(id),
    stage text NOT NULL CHECK (stage IN ('preliminar', 'preparatoria', 'intermedia', 'juicio')),
    event_date date NOT NULL,
    title varchar(300) NOT NULL,
    kind varchar(100) NOT NULL,
    entity varchar(250) NOT NULL DEFAULT '',
    folio varchar(120) NOT NULL DEFAULT '',
    summary text NOT NULL DEFAULT '',
    excerpt text NOT NULL DEFAULT '',
    document_id bigint,
    page_from integer,
    page_to integer,
    FOREIGN KEY (case_id, document_id) REFERENCES documents(case_id, id),
    CHECK (
        (page_from IS NULL AND page_to IS NULL)
        OR (document_id IS NOT NULL AND page_from IS NOT NULL AND page_from >= 1
            AND (page_to IS NULL OR page_to >= page_from))
    )
);
CREATE INDEX activities_timeline ON activities(case_id, event_date, id);

CREATE TABLE login_attempts (
    source text PRIMARY KEY,
    attempts integer NOT NULL,
    expires_at timestamptz NOT NULL
);

GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO expediente;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO expediente;
GRANT DELETE ON login_attempts, case_members, cases TO expediente;

COMMIT;
