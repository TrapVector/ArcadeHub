-- 0001: the M1 schema (docs/schema.md). Tables, seed rows and the first v_* views.
-- Roles and grants are at the end of this file.

-- ---------------------------------------------------------------------------
-- Dimensions
-- ---------------------------------------------------------------------------

CREATE TABLE dim_unit (
    unit_id text PRIMARY KEY,
    name text NOT NULL,
    time_zone text NOT NULL
);

INSERT INTO dim_unit (unit_id, name, time_zone)
VALUES ('hemel', 'Continue Arcades Hemel', 'Europe/London');

CREATE TABLE dim_source (
    source text PRIMARY KEY,
    platform text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('api', 'import', 'webhook', 'reference')),
    description text NOT NULL
);

INSERT INTO dim_source (source, platform, kind, description) VALUES
    ('bank_holidays', 'gov_uk', 'reference', 'England and Wales bank holidays, from GOV.UK.'),
    ('meta_page', 'facebook', 'api', 'Facebook Page account insights, daily.'),
    ('instagram', 'instagram', 'api', 'Instagram account insights, daily.'),
    ('meta_content', 'meta', 'api', 'Facebook and Instagram posts and reels, with their metrics.'),
    ('instagram_stories', 'instagram', 'webhook',
        'Instagram stories: final figures from Meta''s webhook, with a 4-hourly poll as backup.'),
    ('meta_ads', 'meta', 'api', 'Meta ads (Facebook and Instagram): daily spend, delivery and conversions.'),
    ('beyonk', 'bookings', 'import', 'Bookings and their takings, from Beyonk exports.'),
    ('sumup', 'till', 'import', 'Till takings, from SumUp exports.');

CREATE TABLE dim_account (
    unit_id text NOT NULL REFERENCES dim_unit,
    source text NOT NULL REFERENCES dim_source,
    account_id text NOT NULL,
    name text,
    time_zone text,
    currency text,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (source, account_id)
);

CREATE TABLE dim_calendar (
    unit_id text NOT NULL REFERENCES dim_unit,
    date date NOT NULL,
    dow smallint NOT NULL CHECK (dow BETWEEN 1 AND 7),
    dow_name text NOT NULL CHECK (dow_name IN ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')),
    week_start date NOT NULL,
    month_start date NOT NULL,
    is_bank_holiday boolean NOT NULL,
    bank_holiday_name text,
    PRIMARY KEY (unit_id, date),
    CHECK (is_bank_holiday = (bank_holiday_name IS NOT NULL))
);

-- ---------------------------------------------------------------------------
-- Runs and raw payloads
-- ---------------------------------------------------------------------------

CREATE TABLE sync_log (
    sync_run_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    unit_id text NOT NULL REFERENCES dim_unit,
    source text NOT NULL REFERENCES dim_source,
    run_kind text NOT NULL
        CHECK (run_kind IN ('incremental', 'backfill', 'rebuild', 'import', 'webhook', 'poll')),
    started_at timestamptz NOT NULL,
    finished_at timestamptz,
    date_from date,
    date_to date,
    status text NOT NULL CHECK (status IN ('running', 'success', 'failed')),
    rows_inserted integer,
    rows_updated integer,
    rows_deleted integer,
    error_type text,
    error_summary text,
    CHECK (date_from <= date_to)
);

CREATE TABLE raw_payload (
    raw_payload_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    unit_id text NOT NULL REFERENCES dim_unit,
    source text NOT NULL REFERENCES dim_source,
    sync_run_id bigint NOT NULL REFERENCES sync_log,
    received_at timestamptz NOT NULL,
    request text NOT NULL,
    payload jsonb NOT NULL,
    sha256 text NOT NULL
);

-- ---------------------------------------------------------------------------
-- Marketing
-- ---------------------------------------------------------------------------

CREATE TABLE dim_campaign (
    unit_id text NOT NULL REFERENCES dim_unit,
    source text NOT NULL,
    account_id text NOT NULL,
    campaign_id text NOT NULL,
    name text,
    status text,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (source, account_id, campaign_id),
    FOREIGN KEY (source, account_id) REFERENCES dim_account
);

CREATE TABLE dim_ad_group (
    unit_id text NOT NULL REFERENCES dim_unit,
    source text NOT NULL,
    account_id text NOT NULL,
    ad_group_id text NOT NULL,
    campaign_id text NOT NULL,
    name text,
    status text,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (source, account_id, ad_group_id),
    FOREIGN KEY (source, account_id, campaign_id) REFERENCES dim_campaign
);

CREATE TABLE dim_ad (
    unit_id text NOT NULL REFERENCES dim_unit,
    source text NOT NULL,
    account_id text NOT NULL,
    ad_id text NOT NULL,
    ad_group_id text NOT NULL,
    name text,
    status text,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (source, account_id, ad_id),
    FOREIGN KEY (source, account_id, ad_group_id) REFERENCES dim_ad_group
);

CREATE TABLE fact_marketing_daily (
    unit_id text NOT NULL,
    source text NOT NULL,
    account_id text NOT NULL,
    date date NOT NULL,
    campaign_id text NOT NULL,
    ad_group_id text,
    ad_id text,
    spend_gbp numeric(18, 6),
    impressions bigint,
    clicks bigint,
    link_clicks bigint,
    conversions numeric(18, 4),
    conversion_value_gbp numeric(18, 6),
    metrics_json jsonb NOT NULL DEFAULT '{}',
    below_threshold text[] NOT NULL DEFAULT '{}',
    sync_run_id bigint NOT NULL REFERENCES sync_log,
    raw_payload_id bigint NOT NULL REFERENCES raw_payload,
    UNIQUE NULLS NOT DISTINCT (unit_id, source, account_id, date, campaign_id, ad_group_id, ad_id),
    FOREIGN KEY (source, account_id) REFERENCES dim_account,
    FOREIGN KEY (unit_id, date) REFERENCES dim_calendar
);

CREATE TABLE fact_reach_period (
    unit_id text NOT NULL,
    source text NOT NULL,
    account_id text NOT NULL,
    level text NOT NULL CHECK (level IN ('account', 'campaign', 'ad_group', 'ad')),
    object_id text NOT NULL,
    period_start date NOT NULL,
    period_end date NOT NULL,
    reach bigint,
    frequency numeric(10, 4),
    below_threshold text[] NOT NULL DEFAULT '{}',
    sync_run_id bigint NOT NULL REFERENCES sync_log,
    raw_payload_id bigint NOT NULL REFERENCES raw_payload,
    PRIMARY KEY (unit_id, source, account_id, level, object_id, period_start, period_end),
    CHECK (period_start <= period_end),
    FOREIGN KEY (source, account_id) REFERENCES dim_account,
    FOREIGN KEY (unit_id, period_start) REFERENCES dim_calendar,
    FOREIGN KEY (unit_id, period_end) REFERENCES dim_calendar
);

-- ---------------------------------------------------------------------------
-- Organic and content
-- ---------------------------------------------------------------------------

CREATE TABLE fact_organic_daily (
    unit_id text NOT NULL,
    source text NOT NULL,
    account_id text NOT NULL,
    date date NOT NULL,
    views bigint,
    interactions bigint,
    profile_visits bigint,
    link_clicks bigint,
    followers bigint,
    follows bigint,
    metrics_json jsonb NOT NULL DEFAULT '{}',
    below_threshold text[] NOT NULL DEFAULT '{}',
    sync_run_id bigint NOT NULL REFERENCES sync_log,
    raw_payload_id bigint NOT NULL REFERENCES raw_payload,
    PRIMARY KEY (unit_id, source, account_id, date),
    FOREIGN KEY (source, account_id) REFERENCES dim_account,
    FOREIGN KEY (unit_id, date) REFERENCES dim_calendar
);

CREATE TABLE dim_content (
    unit_id text NOT NULL,
    source text NOT NULL,
    account_id text NOT NULL,
    content_id text NOT NULL,
    platform text NOT NULL CHECK (platform IN ('facebook', 'instagram')),
    content_type text NOT NULL CHECK (content_type IN ('post', 'reel', 'story', 'album')),
    published_at timestamptz NOT NULL,
    published_date date NOT NULL,
    permalink text,
    caption text,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (source, content_id),
    FOREIGN KEY (source, account_id) REFERENCES dim_account,
    FOREIGN KEY (unit_id, published_date) REFERENCES dim_calendar
);

CREATE TABLE fact_content (
    unit_id text NOT NULL REFERENCES dim_unit,
    source text NOT NULL,
    content_id text NOT NULL,
    captured_at timestamptz NOT NULL,
    views bigint,
    reach bigint,
    likes bigint,
    comments bigint,
    shares bigint,
    saves bigint,
    profile_visits bigint,
    follows bigint,
    metrics_json jsonb NOT NULL DEFAULT '{}',
    below_threshold text[] NOT NULL DEFAULT '{}',
    sync_run_id bigint NOT NULL REFERENCES sync_log,
    raw_payload_id bigint NOT NULL REFERENCES raw_payload,
    PRIMARY KEY (source, content_id),
    FOREIGN KEY (source, content_id) REFERENCES dim_content
);

CREATE TABLE fact_content_snapshot (
    unit_id text NOT NULL,
    source text NOT NULL,
    content_id text NOT NULL,
    capture_method text NOT NULL CHECK (capture_method IN ('daily', 'webhook', 'poll')),
    captured_at timestamptz NOT NULL,
    snapshot_date date NOT NULL,
    is_final boolean NOT NULL,
    views bigint,
    reach bigint,
    likes bigint,
    comments bigint,
    shares bigint,
    saves bigint,
    profile_visits bigint,
    follows bigint,
    metrics_json jsonb NOT NULL DEFAULT '{}',
    below_threshold text[] NOT NULL DEFAULT '{}',
    sync_run_id bigint NOT NULL REFERENCES sync_log,
    raw_payload_id bigint NOT NULL REFERENCES raw_payload,
    PRIMARY KEY (source, content_id, capture_method, captured_at),
    CHECK (is_final = (capture_method = 'webhook')),
    FOREIGN KEY (source, content_id) REFERENCES dim_content,
    FOREIGN KEY (unit_id, snapshot_date) REFERENCES dim_calendar
);

CREATE UNIQUE INDEX fact_content_snapshot_one_daily
    ON fact_content_snapshot (source, content_id, snapshot_date)
    WHERE capture_method = 'daily';

CREATE UNIQUE INDEX fact_content_snapshot_one_webhook
    ON fact_content_snapshot (source, content_id)
    WHERE capture_method = 'webhook';

-- ---------------------------------------------------------------------------
-- Takings
-- ---------------------------------------------------------------------------

CREATE TABLE fact_takings (
    unit_id text NOT NULL,
    source text NOT NULL REFERENCES dim_source,
    transaction_id text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('sale', 'refund')),
    sold_at timestamptz NOT NULL,
    business_date date NOT NULL,
    session_at timestamptz,
    session_date date,
    original_business_date date,
    item_name text,
    quantity integer,
    amount_net_gbp numeric(12, 2) NOT NULL,
    amount_gross_gbp numeric(12, 2),
    extra_json jsonb NOT NULL DEFAULT '{}',
    sync_run_id bigint NOT NULL REFERENCES sync_log,
    raw_payload_id bigint NOT NULL REFERENCES raw_payload,
    PRIMARY KEY (source, transaction_id),
    CHECK ((session_at IS NULL) = (session_date IS NULL)),
    FOREIGN KEY (unit_id, business_date) REFERENCES dim_calendar,
    FOREIGN KEY (unit_id, session_date) REFERENCES dim_calendar,
    FOREIGN KEY (unit_id, original_business_date) REFERENCES dim_calendar
);

-- ---------------------------------------------------------------------------
-- Context (spec §4.8): append-only
-- ---------------------------------------------------------------------------

CREATE TABLE annotations (
    annotation_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    unit_id text NOT NULL REFERENCES dim_unit,
    date_from date NOT NULL,
    date_to date NOT NULL,
    note text NOT NULL CHECK (char_length(note) BETWEEN 1 AND 500),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (date_from <= date_to)
);

CREATE TABLE school_periods (
    entry_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    unit_id text NOT NULL REFERENCES dim_unit,
    date_from date NOT NULL,
    date_to date NOT NULL,
    period text NOT NULL CHECK (period IN ('term', 'half_term', 'holiday', 'inset')),
    source_note text NOT NULL CHECK (char_length(source_note) BETWEEN 1 AND 200),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (date_from <= date_to)
);

-- ---------------------------------------------------------------------------
-- Views: the only things Claude can read
-- ---------------------------------------------------------------------------

CREATE VIEW v_calendar AS
SELECT
    c.unit_id,
    c.date,
    c.dow,
    c.dow_name,
    c.week_start,
    c.month_start,
    c.is_bank_holiday,
    c.bank_holiday_name,
    COALESCE(
        (
            SELECT sp.period
            FROM school_periods sp
            WHERE sp.unit_id = c.unit_id AND c.date BETWEEN sp.date_from AND sp.date_to
            ORDER BY sp.entry_id DESC
            LIMIT 1
        ),
        'unknown'
    ) AS school_period
FROM dim_calendar c;

CREATE VIEW v_sources AS
SELECT source, platform, kind, description
FROM dim_source;

CREATE VIEW v_accounts AS
SELECT a.unit_id, a.source, s.platform, a.account_id, a.name, a.time_zone, a.currency
FROM dim_account a
JOIN dim_source s USING (source);

CREATE VIEW v_sync_runs AS
SELECT
    sync_run_id, unit_id, source, run_kind, started_at, finished_at, date_from, date_to,
    status, rows_inserted, rows_updated, rows_deleted, error_type, error_summary
FROM sync_log;

CREATE VIEW v_marketing_daily AS
SELECT
    f.unit_id,
    f.source,
    s.platform,
    f.account_id,
    f.date,
    f.campaign_id,
    c.name AS campaign_name,
    f.ad_group_id,
    g.name AS ad_group_name,
    f.ad_id,
    a.name AS ad_name,
    f.spend_gbp,
    f.impressions,
    f.clicks,
    f.link_clicks,
    f.conversions,
    f.conversion_value_gbp,
    f.metrics_json,
    f.below_threshold
FROM fact_marketing_daily f
JOIN dim_source s ON s.source = f.source
LEFT JOIN dim_campaign c
    ON (c.source, c.account_id, c.campaign_id) = (f.source, f.account_id, f.campaign_id)
LEFT JOIN dim_ad_group g
    ON (g.source, g.account_id, g.ad_group_id) = (f.source, f.account_id, f.ad_group_id)
LEFT JOIN dim_ad a
    ON (a.source, a.account_id, a.ad_id) = (f.source, f.account_id, f.ad_id);

CREATE VIEW v_reach_period AS
SELECT
    f.unit_id, f.source, s.platform, f.account_id, f.level, f.object_id,
    f.period_start, f.period_end, f.reach, f.frequency, f.below_threshold
FROM fact_reach_period f
JOIN dim_source s USING (source);

CREATE VIEW v_organic_daily AS
SELECT
    f.unit_id, f.source, s.platform, f.account_id, f.date, f.views, f.interactions,
    f.profile_visits, f.link_clicks, f.followers, f.follows, f.metrics_json, f.below_threshold
FROM fact_organic_daily f
JOIN dim_source s USING (source);

CREATE VIEW v_content AS
SELECT
    d.unit_id, d.source, d.platform, d.account_id, d.content_id, d.content_type,
    d.published_at, d.published_date, d.permalink, d.caption, f.captured_at,
    f.views, f.reach, f.likes, f.comments, f.shares, f.saves, f.profile_visits, f.follows,
    COALESCE(f.metrics_json, '{}') AS metrics_json,
    COALESCE(f.below_threshold, '{}') AS below_threshold
FROM dim_content d
LEFT JOIN fact_content f USING (source, content_id);

CREATE VIEW v_content_snapshots AS
SELECT
    f.unit_id, f.source, d.platform, f.content_id, d.content_type, f.capture_method,
    f.captured_at, f.snapshot_date, f.snapshot_date - d.published_date AS days_since_published,
    f.is_final, f.views, f.reach, f.likes, f.comments, f.shares, f.saves, f.profile_visits,
    f.follows, f.metrics_json, f.below_threshold
FROM fact_content_snapshot f
JOIN dim_content d USING (source, content_id);

CREATE VIEW v_takings AS
SELECT
    t.unit_id, t.source, s.platform, t.transaction_id, t.kind, t.sold_at, t.business_date,
    t.session_at, t.session_date, t.original_business_date, t.item_name, t.quantity,
    t.amount_net_gbp, t.amount_gross_gbp
FROM fact_takings t
JOIN dim_source s USING (source);

CREATE VIEW v_annotations AS
SELECT annotation_id, unit_id, date_from, date_to, note, created_at
FROM annotations;

CREATE VIEW v_school_periods AS
SELECT
    sp.entry_id,
    sp.unit_id,
    sp.date_from,
    sp.date_to,
    sp.period,
    sp.source_note,
    sp.created_at,
    NOT EXISTS (
        SELECT 1
        FROM generate_series(sp.date_from, sp.date_to, interval '1 day') AS d (day)
        WHERE NOT EXISTS (
            SELECT 1
            FROM school_periods later
            WHERE later.unit_id = sp.unit_id
                AND later.entry_id > sp.entry_id
                AND d.day::date BETWEEN later.date_from AND later.date_to
        )
    ) AS superseded
FROM school_periods sp;

-- ---------------------------------------------------------------------------
-- Roles (docs/schema.md, Roles). Group roles only: task 5 creates the login roles
-- in Neon and grants them membership. Roles are cluster-wide, so create them only
-- if they don't exist yet.
-- ---------------------------------------------------------------------------

DO $$
DECLARE
    r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['arcadehub_ingest', 'arcadehub_reader', 'arcadehub_context'] LOOP
        IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN', r);
        END IF;
    END LOOP;
END
$$;

-- Nobody but the owner creates objects, and PUBLIC gets nothing: no schema access and
-- no temporary tables (which would otherwise let the read role write somewhere).
REVOKE ALL ON SCHEMA public FROM PUBLIC;
DO $$
BEGIN
    EXECUTE format('REVOKE TEMPORARY ON DATABASE %I FROM PUBLIC', current_database());
END
$$;
GRANT USAGE ON SCHEMA public TO arcadehub_ingest, arcadehub_reader, arcadehub_context;

-- Ingest: the sync job and /import.
GRANT SELECT ON dim_unit, dim_source, annotations, school_periods TO arcadehub_ingest;
GRANT SELECT, INSERT, UPDATE, DELETE ON
    dim_account, dim_calendar, dim_campaign, dim_ad_group, dim_ad, dim_content,
    fact_marketing_daily, fact_reach_period, fact_organic_daily, fact_content, fact_takings
    TO arcadehub_ingest;
-- Runs are finished by an update, never deleted (R1.6).
GRANT SELECT, INSERT, UPDATE ON sync_log TO arcadehub_ingest;
-- Raw payloads are kept indefinitely (spec §6) and snapshots are never overwritten (R4.5).
GRANT SELECT, INSERT ON raw_payload, fact_content_snapshot TO arcadehub_ingest;

-- Reader: the MCP read tools. Views only (R7.2).
GRANT SELECT ON
    v_calendar, v_sources, v_accounts, v_sync_runs, v_marketing_daily, v_reach_period,
    v_organic_daily, v_content, v_content_snapshots, v_takings, v_annotations, v_school_periods
    TO arcadehub_reader;

-- Context: add_annotation and set_school_period (R8.1, R8.2). Insert only, plus the
-- new row's ID for INSERT ... RETURNING, plus the views to report what it supersedes.
GRANT INSERT ON annotations, school_periods TO arcadehub_context;
GRANT SELECT (annotation_id) ON annotations TO arcadehub_context;
GRANT SELECT (entry_id) ON school_periods TO arcadehub_context;
GRANT arcadehub_reader TO arcadehub_context;
