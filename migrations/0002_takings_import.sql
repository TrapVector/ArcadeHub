-- M1 task 6: the takings import (docs/schema.md v1.1).
-- Bookings have no ex-VAT amount but do have fees (spec R3.4); till sales have lines.

ALTER TABLE fact_takings ALTER COLUMN amount_net_gbp DROP NOT NULL;
ALTER TABLE fact_takings ADD COLUMN fees_gbp numeric(12, 2);

-- An import replaces a source's rows by sold_at range (spec R5.8).
CREATE INDEX fact_takings_source_sold_at ON fact_takings (source, sold_at);

CREATE TABLE fact_takings_item (
    unit_id text NOT NULL,
    source text NOT NULL,
    transaction_id text NOT NULL,
    line_no integer NOT NULL CHECK (line_no >= 1),
    product_id text,
    item_name text,
    category text,
    quantity integer,
    vat_rate numeric(5, 2),
    amount_net_gbp numeric(12, 2),
    vat_gbp numeric(12, 2),
    amount_gross_gbp numeric(12, 2),
    extra_json jsonb NOT NULL DEFAULT '{}',
    sync_run_id bigint NOT NULL REFERENCES sync_log,
    raw_payload_id bigint NOT NULL REFERENCES raw_payload,
    PRIMARY KEY (source, transaction_id, line_no),
    -- A sale's lines go when the sale goes.
    FOREIGN KEY (source, transaction_id) REFERENCES fact_takings ON DELETE CASCADE
);

-- Views only gain columns at the end, so CREATE OR REPLACE keeps v1's columns as they were.
CREATE OR REPLACE VIEW v_takings AS
SELECT
    t.unit_id, t.source, s.platform, t.transaction_id, t.kind, t.sold_at, t.business_date,
    t.session_at, t.session_date, t.original_business_date, t.item_name, t.quantity,
    t.amount_net_gbp, t.amount_gross_gbp, t.fees_gbp
FROM fact_takings t
JOIN dim_source s USING (source);

CREATE VIEW v_takings_items AS
SELECT
    i.unit_id, i.source, s.platform, i.transaction_id, i.line_no, t.kind, t.sold_at,
    t.business_date, i.product_id, i.item_name, i.category, i.quantity, i.vat_rate,
    i.amount_net_gbp, i.vat_gbp, i.amount_gross_gbp
FROM fact_takings_item i
JOIN fact_takings t USING (source, transaction_id)
JOIN dim_source s USING (source);

GRANT SELECT, INSERT, UPDATE, DELETE ON fact_takings_item TO arcadehub_ingest;
GRANT SELECT ON v_takings_items TO arcadehub_reader;
