BEGIN;

CREATE TABLE IF NOT EXISTS admin_user (
    id              BIGSERIAL PRIMARY KEY,
    username        VARCHAR(64) NOT NULL UNIQUE,
    password_hash   VARCHAR(255) NOT NULL,
    display_name    VARCHAR(64),
    role            VARCHAR(16) NOT NULL DEFAULT 'viewer'
                    CHECK (role IN ('admin', 'operator', 'viewer')),
    enabled         BOOLEAN NOT NULL DEFAULT TRUE,
    last_login_at   TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS admin_audit_log (
    id              BIGSERIAL PRIMARY KEY,
    admin_id        BIGINT NOT NULL REFERENCES admin_user(id),
    action          VARCHAR(64) NOT NULL,
    target_type     VARCHAR(32),
    target_id       VARCHAR(128),
    detail          JSONB NOT NULL DEFAULT '{}'::jsonb,
    ip              INET,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS conversation_session (
    id              BIGSERIAL PRIMARY KEY,
    session_id      VARCHAR(64) NOT NULL UNIQUE,
    user_id         VARCHAR(64),
    scenic_area     VARCHAR(64),
    input_modes     TEXT[] NOT NULL DEFAULT '{}',
    started_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ended_at        TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS conversation_turn (
    id              BIGSERIAL PRIMARY KEY,
    session_id      VARCHAR(64) NOT NULL,
    turn_id         VARCHAR(64) NOT NULL,
    user_id         VARCHAR(64),
    input_mode      VARCHAR(16),
    user_text       TEXT,
    answer_text     TEXT,
    retrieved_refs  JSONB NOT NULL DEFAULT '[]'::jsonb,
    text_sentiment  VARCHAR(16),
    voice_sentiment VARCHAR(16),
    final_emotion   VARCHAR(16),
    emotion_score   NUMERIC(3,2),
    llm_model       VARCHAR(64),
    tts_voice       VARCHAR(64),
    first_audio_ms  INTEGER,
    total_ms        INTEGER,
    interrupted     BOOLEAN NOT NULL DEFAULT FALSE,
    interrupt_reason VARCHAR(32),
    error_code      VARCHAR(32),
    fallback_path   VARCHAR(32),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (session_id, turn_id)
);

CREATE TABLE IF NOT EXISTS feedback (
    id              BIGSERIAL PRIMARY KEY,
    session_id      VARCHAR(64) NOT NULL,
    turn_id         VARCHAR(64),
    rating          SMALLINT CHECK (rating BETWEEN 1 AND 5),
    comment         TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS route_recommendation (
    id              BIGSERIAL PRIMARY KEY,
    session_id      VARCHAR(64),
    user_id         VARCHAR(64),
    scenic_area     VARCHAR(64),
    route_json      JSONB NOT NULL,
    total_duration  NUMERIC(5,2),
    estimated_cost  JSONB NOT NULL DEFAULT '{}'::jsonb,
    speech_highlights JSONB NOT NULL DEFAULT '[]'::jsonb,
    interests       TEXT[] NOT NULL DEFAULT '{}',
    adopted         BOOLEAN NOT NULL DEFAULT FALSE,
    completed       BOOLEAN NOT NULL DEFAULT FALSE,
    rating          SMALLINT CHECK (rating BETWEEN 1 AND 5),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS avatar_profile (
    id              BIGSERIAL PRIMARY KEY,
    name            VARCHAR(50) NOT NULL,
    skin_id         VARCHAR(64) NOT NULL,
    model_url       VARCHAR(500) NOT NULL,
    preview_url     VARCHAR(500),
    voice_id        VARCHAR(50) NOT NULL,
    voice_speed     NUMERIC(3,2) NOT NULL DEFAULT 1.00,
    speech_style    VARCHAR(24) NOT NULL DEFAULT 'story',
    ui_theme        VARCHAR(32) NOT NULL DEFAULT 'zen_cyan',
    license_note    VARCHAR(255),
    status          VARCHAR(16) NOT NULL DEFAULT 'draft',
    is_default      BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS kb_binding (
    id              BIGSERIAL PRIMARY KEY,
    scenic_area     VARCHAR(64) NOT NULL,
    provider        VARCHAR(32) NOT NULL,
    dataset_id      VARCHAR(128) NOT NULL,
    dataset_name    VARCHAR(200),
    enabled         BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (scenic_area, provider, dataset_id)
);

CREATE TABLE IF NOT EXISTS kb_document_ref (
    id              BIGSERIAL PRIMARY KEY,
    binding_id      BIGINT NOT NULL REFERENCES kb_binding(id),
    provider_doc_id VARCHAR(128) NOT NULL,
    filename        VARCHAR(255) NOT NULL,
    doc_type        VARCHAR(32),
    status          VARCHAR(16) NOT NULL DEFAULT 'uploaded',
    chunk_count     INTEGER NOT NULL DEFAULT 0,
    error_message   TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS faq (
    id              BIGSERIAL PRIMARY KEY,
    scenic_area     VARCHAR(64) NOT NULL,
    question        TEXT NOT NULL,
    answer          TEXT NOT NULL,
    category        VARCHAR(64),
    aliases         TEXT[] NOT NULL DEFAULT '{}',
    priority        SMALLINT NOT NULL DEFAULT 0,
    enabled         BOOLEAN NOT NULL DEFAULT TRUE,
    hit_count       BIGINT NOT NULL DEFAULT 0,
    embedding_status VARCHAR(16) NOT NULL DEFAULT 'pending'
                    CHECK (embedding_status IN (
                        'pending', 'processing', 'ready', 'failed'
                    )),
    updated_by      BIGINT REFERENCES admin_user(id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (scenic_area, question)
);

CREATE TABLE IF NOT EXISTS report_snapshot (
    id              BIGSERIAL PRIMARY KEY,
    period_start    DATE NOT NULL,
    period_end      DATE NOT NULL,
    scenic_area     VARCHAR(64) NOT NULL,
    sample_size     INTEGER NOT NULL,
    metrics         JSONB NOT NULL,
    hot_topics      JSONB NOT NULL DEFAULT '[]'::jsonb,
    suggestions     JSONB NOT NULL DEFAULT '[]'::jsonb,
    generated_by    VARCHAR(64),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (period_start, period_end, scenic_area)
);

CREATE TABLE IF NOT EXISTS dashboard_metric_hourly (
    id              BIGSERIAL PRIMARY KEY,
    hour            TIMESTAMPTZ NOT NULL,
    scenic_area     VARCHAR(64) NOT NULL,
    service_count   INTEGER NOT NULL DEFAULT 0,
    turn_count      INTEGER NOT NULL DEFAULT 0,
    active_users    INTEGER NOT NULL DEFAULT 0,
    satisfaction    NUMERIC(3,2),
    interrupt_rate  NUMERIC(4,3),
    kb_hit_rate     NUMERIC(4,3),
    avg_first_audio_ms INTEGER,
    UNIQUE (hour, scenic_area)
);

CREATE INDEX IF NOT EXISTS conversation_turn_created_idx
    ON conversation_turn (created_at);
CREATE INDEX IF NOT EXISTS conversation_turn_emotion_idx
    ON conversation_turn (final_emotion, created_at);
CREATE INDEX IF NOT EXISTS route_recommendation_created_idx
    ON route_recommendation (created_at);
CREATE INDEX IF NOT EXISTS admin_audit_log_created_idx
    ON admin_audit_log (created_at);
CREATE INDEX IF NOT EXISTS kb_document_ref_binding_idx
    ON kb_document_ref (binding_id, status);
CREATE INDEX IF NOT EXISTS faq_scenic_area_idx
    ON faq (scenic_area, enabled, priority DESC);

COMMIT;
