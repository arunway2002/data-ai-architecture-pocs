-- Canonical invoice tables. Run by the app at every start, so every statement must be repeatable.

CREATE TABLE IF NOT EXISTS canonical_invoice (
    invoice_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    file_name TEXT NOT NULL,
    file_sha256 CHAR(64) NOT NULL UNIQUE,
    source TEXT NOT NULL CHECK (source IN ('UPLOAD', 'FOLDER')),
    page_count INTEGER NOT NULL DEFAULT 0,
    country_code CHAR(2),
    invoice_number TEXT,
    invoice_date DATE,
    due_date DATE,
    po_number TEXT,
    vendor_name TEXT,
    vendor_tax_id TEXT,
    currency CHAR(3),
    net_amount NUMERIC(15, 2),
    tax_rate NUMERIC(7, 4),          -- NULL when the invoice has several rates
    tax_amount NUMERIC(15, 2),
    total_amount NUMERIC(15, 2),
    overall_confidence NUMERIC(4, 3) NOT NULL DEFAULT 0,
    sap_vendor_id TEXT,              -- LFA1-LIFNR, once matched
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS canonical_invoice_number ON canonical_invoice (upper(invoice_number));
CREATE INDEX IF NOT EXISTS canonical_invoice_date ON canonical_invoice (invoice_date);

CREATE TABLE IF NOT EXISTS invoice_line (
    line_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id BIGINT NOT NULL REFERENCES canonical_invoice ON DELETE CASCADE,
    line_no INTEGER NOT NULL,
    po_item TEXT,                    -- EKPO-EBELP
    description TEXT,
    quantity NUMERIC(15, 3),
    unit TEXT,
    unit_price NUMERIC(15, 4),
    net_amount NUMERIC(15, 2),
    claimed_tax_rate NUMERIC(7, 4),
    expected_tax_rate NUMERIC(7, 4), -- from SAP, filled by the validation
    tax_code TEXT,                   -- EKPO-MWSKZ
    jurisdiction_code TEXT,          -- EKPO-TXJCD
    UNIQUE (invoice_id, line_no)
);

CREATE TABLE IF NOT EXISTS invoice_confidence (
    confidence_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id BIGINT NOT NULL REFERENCES canonical_invoice ON DELETE CASCADE,
    line_id BIGINT REFERENCES invoice_line ON DELETE CASCADE,  -- NULL for header fields
    field_name TEXT NOT NULL,
    extracted_value TEXT,
    raw_text TEXT,
    page_no INTEGER,
    method TEXT NOT NULL,            -- LABEL, ALIAS_LABEL, POSITION, PATTERN, DERIVED, TABLE, MANUAL, NOT_FOUND
    evidence_score NUMERIC(4, 3) NOT NULL,
    format_score NUMERIC(4, 3) NOT NULL,
    check_score NUMERIC(4, 3) NOT NULL,
    confidence_score NUMERIC(4, 3) NOT NULL CHECK (confidence_score BETWEEN 0 AND 1),
    reason TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE NULLS NOT DISTINCT (invoice_id, line_id, field_name)
);

-- Every validation run is kept. The newest one counts (view v_invoice_status).
CREATE TABLE IF NOT EXISTS tax_validation_result (
    result_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id BIGINT NOT NULL REFERENCES canonical_invoice ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN ('PASSED', 'TAX_MISMATCH', 'FAILED', 'NEEDS_REVIEW')),
    claimed_tax_amount NUMERIC(15, 2),
    expected_tax_amount NUMERIC(15, 2),  -- NULL when SAP has no rule or order for it
    tax_variance NUMERIC(15, 2) GENERATED ALWAYS AS (claimed_tax_amount - expected_tax_amount) STORED,
    summary TEXT NOT NULL,
    validated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS tax_validation_result_invoice ON tax_validation_result (invoice_id, result_id DESC);

CREATE TABLE IF NOT EXISTS tax_validation_issue (
    issue_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    result_id BIGINT NOT NULL REFERENCES tax_validation_result ON DELETE CASCADE,
    code TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('ERROR', 'WARNING')),
    line_no INTEGER,
    expected TEXT,
    actual TEXT,
    message TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tax_validation_issue_result ON tax_validation_issue (result_id);

CREATE OR REPLACE VIEW v_invoice_status AS
SELECT i.*, r.result_id, r.status, r.claimed_tax_amount, r.expected_tax_amount, r.tax_variance, r.summary, r.validated_at,
       coalesce(x.codes, '{}') AS issue_codes
FROM canonical_invoice i
LEFT JOIN LATERAL (SELECT * FROM tax_validation_result t WHERE t.invoice_id = i.invoice_id ORDER BY t.result_id DESC LIMIT 1) r ON TRUE
LEFT JOIN LATERAL (SELECT array_agg(DISTINCT code ORDER BY code) AS codes FROM tax_validation_issue s WHERE s.result_id = r.result_id) x ON TRUE;
