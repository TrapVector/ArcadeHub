-- M1 task 6b: Beyonk's bookings export (docs/schema.md v1.2,
-- docs/beyonk-bookings-export-format.md), and the till's booking fields in the views (O19).

INSERT INTO dim_source (source, platform, kind, description) VALUES
    ('beyonk_bookings', 'bookings', 'import',
     'Bookings with their session dates, cancellations, tickets and add-ons, '
     'from Beyonk''s bookings export.');
UPDATE dim_source
SET description = 'Booking payments and refunds, from Beyonk''s transactions export.'
WHERE source = 'beyonk';

-- A booking payment's reference links it to its booking; a till sale's comes from SumUp.
ALTER TABLE fact_takings ADD COLUMN booking_reference text;
ALTER TABLE fact_takings ADD COLUMN booking_provider text;

-- Rows imported before this migration, as the imports now fill them (core/imports.py,
-- booking_reference_in): the bracketed code that ends a Beyonk description, and SumUp's
-- own columns, kept in extra_json.
UPDATE fact_takings
SET booking_reference = nullif(
    btrim(substring(item_name FROM '\(([^()]+)\)\s*$'), E' \t\n\r\f\v'), ''
)
WHERE source = 'beyonk';
UPDATE fact_takings
SET booking_reference = extra_json ->> 'Booking Reference',
    booking_provider = extra_json ->> 'Booking Provider'
WHERE source = 'sumup';

CREATE INDEX fact_takings_booking_reference ON fact_takings (booking_reference);

CREATE TABLE fact_booking (
    unit_id text NOT NULL,
    source text NOT NULL REFERENCES dim_source,
    booking_reference text NOT NULL,
    sold_at timestamptz NOT NULL,
    business_date date NOT NULL,
    session_at timestamptz,
    session_end_at timestamptz,
    session_date date NOT NULL,
    cancelled boolean NOT NULL,
    channel text NOT NULL,
    paid_at_till boolean NOT NULL GENERATED ALWAYS AS (channel = 'external') STORED,
    experience_id text,
    experience_name text,
    ticket_count integer,
    attendee_count integer,
    recorded_attendees integer,
    has_voucher boolean NOT NULL,
    payment_gbp numeric(12, 2),
    refunds_gbp numeric(12, 2),
    balance_gbp numeric(12, 2),
    customer_booking_fee_gbp numeric(12, 2),
    beyonk_fee_gbp numeric(12, 2),
    processing_fee_gbp numeric(12, 2),
    net_revenue_gbp numeric(12, 2),
    heard_about text,
    extra_json jsonb NOT NULL DEFAULT '{}',
    sync_run_id bigint NOT NULL REFERENCES sync_log,
    raw_payload_id bigint NOT NULL REFERENCES raw_payload,
    PRIMARY KEY (source, booking_reference),
    FOREIGN KEY (unit_id, business_date) REFERENCES dim_calendar,
    FOREIGN KEY (unit_id, session_date) REFERENCES dim_calendar
);

-- An import replaces bookings by sold_at range (spec R5.8).
CREATE INDEX fact_booking_source_sold_at ON fact_booking (source, sold_at);

CREATE TABLE fact_booking_item (
    unit_id text NOT NULL,
    source text NOT NULL,
    booking_reference text NOT NULL,
    line_no integer NOT NULL CHECK (line_no >= 1),
    kind text NOT NULL CHECK (kind IN ('ticket', 'addon')),
    item_name text NOT NULL,
    quantity integer NOT NULL,
    sync_run_id bigint NOT NULL REFERENCES sync_log,
    raw_payload_id bigint NOT NULL REFERENCES raw_payload,
    PRIMARY KEY (source, booking_reference, line_no),
    -- A booking's lines go when the booking goes.
    FOREIGN KEY (source, booking_reference) REFERENCES fact_booking ON DELETE CASCADE
);

-- Views only gain columns at the end, so CREATE OR REPLACE keeps earlier columns as they were.
-- A Beyonk charge or refund takes its session from its booking, whichever was imported first.
CREATE OR REPLACE VIEW v_takings AS
SELECT
    t.unit_id, t.source, s.platform, t.transaction_id, t.kind, t.sold_at, t.business_date,
    b.session_at, b.session_date, t.original_business_date, t.item_name, t.quantity,
    t.amount_net_gbp, t.amount_gross_gbp, t.fees_gbp,
    t.booking_provider, t.booking_reference,
    CASE WHEN t.source = 'sumup' THEN EXISTS (
        SELECT 1 FROM fact_takings_item i
        WHERE i.source = t.source AND i.transaction_id = t.transaction_id
          AND (i.extra_json ->> 'item_note_mentions_party')::boolean
    ) END AS mentions_party
FROM fact_takings t
JOIN dim_source s USING (source)
LEFT JOIN fact_booking b
    ON t.source = 'beyonk' AND b.source = 'beyonk_bookings'
    AND b.booking_reference = t.booking_reference;

-- Always empty: session dates live with the booking now.
ALTER TABLE fact_takings DROP COLUMN session_at, DROP COLUMN session_date;

CREATE OR REPLACE VIEW v_takings_items AS
SELECT
    i.unit_id, i.source, s.platform, i.transaction_id, i.line_no, t.kind, t.sold_at,
    t.business_date, i.product_id, i.item_name, i.category, i.quantity, i.vat_rate,
    i.amount_net_gbp, i.vat_gbp, i.amount_gross_gbp,
    (i.extra_json ->> 'item_note_mentions_party')::boolean AS item_note_mentions_party
FROM fact_takings_item i
JOIN fact_takings t USING (source, transaction_id)
JOIN dim_source s USING (source);

CREATE VIEW v_bookings AS
SELECT
    b.unit_id, b.source, s.platform, b.booking_reference, b.sold_at, b.business_date,
    b.session_at, b.session_end_at, b.session_date, b.cancelled, b.channel, b.paid_at_till,
    b.experience_id, b.experience_name, b.ticket_count, b.attendee_count,
    b.recorded_attendees, b.has_voucher, b.payment_gbp, b.refunds_gbp, b.balance_gbp,
    b.customer_booking_fee_gbp, b.beyonk_fee_gbp, b.processing_fee_gbp, b.net_revenue_gbp,
    b.heard_about
FROM fact_booking b
JOIN dim_source s USING (source);

CREATE VIEW v_booking_items AS
SELECT
    i.unit_id, i.source, s.platform, i.booking_reference, i.line_no, i.kind, i.item_name,
    i.quantity, b.sold_at, b.business_date, b.session_date, b.cancelled
FROM fact_booking_item i
JOIN fact_booking b USING (source, booking_reference)
JOIN dim_source s USING (source);

GRANT SELECT, INSERT, UPDATE, DELETE ON fact_booking, fact_booking_item TO arcadehub_ingest;
GRANT SELECT ON v_bookings, v_booking_items TO arcadehub_reader;
