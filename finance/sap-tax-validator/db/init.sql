-- =====================================================================
-- PostgreSQL Table Script: Tax Validator Reference & Audit Tables
-- File: db/init.sql
-- =====================================================================

CREATE TABLE IF NOT EXISTS tax_rates (
    rule_id SERIAL PRIMARY KEY,
    country_code VARCHAR(10) NOT NULL,
    tax_type VARCHAR(20) NOT NULL,           -- e.g., VAT, GST, SALES_TAX
    category VARCHAR(50) NOT NULL,           -- e.g., IT_SERVICES, SOFTWARE, STANDARD
    expected_rate NUMERIC(5, 2) NOT NULL,    -- Percentage rate, e.g., 19.00
    is_active BOOLEAN DEFAULT TRUE,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (country_code, tax_type, category)
);

CREATE TABLE IF NOT EXISTS invoice_audit_log (
    audit_id SERIAL PRIMARY KEY,
    invoice_id VARCHAR(50) NOT NULL,
    vendor_name VARCHAR(150) NOT NULL,
    country_code VARCHAR(10) NOT NULL,
    net_amount NUMERIC(12, 2) NOT NULL,
    claimed_tax_rate NUMERIC(5, 2) NOT NULL,
    expected_tax_rate NUMERIC(5, 2),
    claimed_tax_amount NUMERIC(12, 2) NOT NULL,
    expected_tax_amount NUMERIC(12, 2),
    is_valid BOOLEAN NOT NULL,
    validation_reason TEXT NOT NULL,
    validated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Seed Reference Tax Rules
INSERT INTO tax_rates (country_code, tax_type, category, expected_rate) VALUES
    ('DE', 'VAT', 'IT_SERVICES', 19.00),
    ('DE', 'VAT', 'BOOKS_REDUCED', 7.00),
    ('IN', 'GST', 'IT_SERVICES', 18.00),
    ('IN', 'GST', 'ESSENTIAL_GOODS', 5.00),
    ('US', 'SALES_TAX', 'SOFTWARE', 8.25)
ON CONFLICT (country_code, tax_type, category) DO NOTHING;
