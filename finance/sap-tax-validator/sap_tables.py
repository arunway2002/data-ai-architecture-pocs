"""The SAP ECC / S/4HANA tables used by this POC: columns, types, keys and meaning.

This is the single definition behind the PostgreSQL tables (schema "sap"), the CSV loader,
the SAP data page in the UI and the data dictionary in the Excel workbook.
Column names are the SAP field names in lower case. A leading * marks a key field.
"""
from typing import Dict, List, NamedTuple


class Column(NamedTuple):
    name: str
    type: str  # text, date or numeric(p,s)
    key: bool
    description: str


class SapTable(NamedTuple):
    name: str
    title: str
    purpose: str
    columns: List[Column]

    @property
    def keys(self) -> List[str]:
        return [c.name for c in self.columns if c.key]


def _table(name: str, title: str, purpose: str, columns: str) -> SapTable:
    parsed = [Column("mandt", "text", True, "Client")]
    for line in columns.strip().splitlines():
        field, sql_type, description = (part.strip() for part in line.split("|"))
        parsed.append(Column(field.lstrip("*").lower(), sql_type, field.startswith("*"), description))
    return SapTable(name, title, purpose, parsed)


SAP_TABLES: Dict[str, SapTable] = {t.name: t for t in [
    _table("T001", "Company codes", "Buying company, its country and currency", """
        *BUKRS | text | Company code
        BUTXT | text | Company name
        ORT01 | text | City
        LAND1 | text | Country
        WAERS | text | Local currency
        STCEG | text | VAT registration number"""),
    _table("T005", "Countries", "Links a country to its tax procedure", """
        *LAND1 | text | Country
        LANDK | text | Vehicle country key
        WAERS | text | Country currency
        KALSM | text | Tax procedure (TAXD, TAXUSJ)
        XEGLD | text | X = European Union member"""),
    _table("T001W", "Plants", "Delivery location; gives the US tax jurisdiction", """
        *WERKS | text | Plant
        NAME1 | text | Plant name
        LAND1 | text | Country
        REGIO | text | Region or state
        BUKRS | text | Company code (helper column; in SAP this link is in T001K)
        TXJCD | text | Tax jurisdiction code"""),
    _table("LFA1", "Vendor master (general)", "Vendor name, tax numbers and posting block", """
        *LIFNR | text | Vendor account number
        NAME1 | text | Vendor name
        LAND1 | text | Country
        PSTLZ | text | Postal code
        ORT01 | text | City
        REGIO | text | Region or state
        STRAS | text | Street
        STCEG | text | VAT registration number (Germany)
        STCD1 | text | Tax number 1 (US: EIN)
        SPERR | text | X = central posting block"""),
    _table("LFB1", "Vendor master (company code)", "Vendor data for each company code", """
        *LIFNR | text | Vendor account number
        *BUKRS | text | Company code
        AKONT | text | Reconciliation account
        ZTERM | text | Payment terms"""),
    _table("T007A", "Tax codes", "Valid tax codes for each tax procedure", """
        *KALSM | text | Tax procedure
        *MWSKZ | text | Tax code
        MWART | text | Tax type (V = input tax, A = output tax)"""),
    _table("T007S", "Tax code texts", "Tax code descriptions", """
        *SPRAS | text | Language
        *KALSM | text | Tax procedure
        *MWSKZ | text | Tax code
        TEXT1 | text | Description"""),
    _table("TTXJT", "Tax jurisdiction texts", "Names of the US jurisdictions", """
        *SPRAS | text | Language
        *KALSM | text | Tax procedure
        *TXJCD | text | Tax jurisdiction code
        TEXT1 | text | Description"""),
    _table("A003", "Tax classification (condition access)", "German tax code to condition record", """
        *KAPPL | text | Application (TX = taxes)
        *KSCHL | text | Condition type (MWVS = input tax)
        *ALAND | text | Country
        *MWSKZ | text | Tax code
        KNUMH | text | Condition record number"""),
    _table("A053", "Taxes using jurisdiction code (condition access)", "US tax code and jurisdiction to condition record", """
        *KAPPL | text | Application (TX = taxes)
        *KSCHL | text | Condition type (JP1I state, JP2I county, JP3I city, JP4I special)
        *ALAND | text | Country
        *MWSKZ | text | Tax code
        *TXJCD | text | Tax jurisdiction code
        *DATBI | date | Valid to
        DATAB | date | Valid from
        KNUMH | text | Condition record number"""),
    _table("KONP", "Condition items", "The tax rates. A percentage is stored times ten: 190.00 = 19%", """
        *KNUMH | text | Condition record number
        *KOPOS | text | Condition item
        KAPPL | text | Application
        KSCHL | text | Condition type
        KRECH | text | Calculation type (A = percentage)
        KBETR | numeric(13,2) | Rate (percentage times ten)
        KONWA | text | Rate unit
        MWSKZ | text | Tax code
        LOEVM_KO | text | X = deleted"""),
    _table("EKKO", "Purchase order headers", "Vendor, company and currency of the order", """
        *EBELN | text | Purchase order
        BUKRS | text | Company code
        BSTYP | text | Document category (F = purchase order)
        BSART | text | Document type
        LIFNR | text | Vendor account number
        EKORG | text | Purchasing organization
        WAERS | text | Currency
        BEDAT | date | Order date"""),
    _table("EKPO", "Purchase order items", "Tax code, jurisdiction, quantity and price of each item", """
        *EBELN | text | Purchase order
        *EBELP | text | Item
        TXZ01 | text | Short text
        WERKS | text | Plant
        MENGE | numeric(13,3) | Quantity
        MEINS | text | Unit
        NETPR | numeric(13,2) | Net price
        PEINH | numeric(5,0) | Price unit
        NETWR | numeric(15,2) | Net value
        MWSKZ | text | Tax code
        TXJCD | text | Tax jurisdiction code"""),
    _table("RBKP", "Posted supplier invoices (header)", "Used to find invoices that were already posted", """
        *BELNR | text | Invoice document
        *GJAHR | text | Fiscal year
        BUKRS | text | Company code
        LIFNR | text | Vendor account number
        XBLNR | text | Vendor invoice number (reference)
        BLDAT | date | Invoice date
        BUDAT | date | Posting date
        WAERS | text | Currency
        RMWWR | numeric(15,2) | Gross amount
        WMWST1 | numeric(15,2) | Tax amount
        STBLG | text | Reversal document (empty = active)"""),
]}

_CONTROL_AND_VIEWS = """
CREATE TABLE IF NOT EXISTS sap.load_run (
    run_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    source TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sap.load_file (
    run_id BIGINT NOT NULL REFERENCES sap.load_run ON DELETE CASCADE,
    file_name TEXT NOT NULL,
    table_name TEXT,
    file_sha256 CHAR(64) NOT NULL,
    rows_read INTEGER NOT NULL,
    rows_loaded INTEGER NOT NULL,
    rows_rejected INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('LOADED', 'LOADED_WITH_REJECTS', 'FAILED')),
    message TEXT,
    PRIMARY KEY (run_id, file_name)
);
CREATE TABLE IF NOT EXISTS sap.load_reject (
    reject_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id BIGINT NOT NULL,
    file_name TEXT NOT NULL,
    line_no INTEGER NOT NULL,
    reason TEXT NOT NULL,
    raw_row JSONB NOT NULL,
    FOREIGN KEY (run_id, file_name) REFERENCES sap.load_file ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS rbkp_reference ON sap.rbkp (lifnr, upper(xblnr));

-- One row per rate component. The total rate is the sum of the components valid on a date.
CREATE OR REPLACE VIEW sap.v_tax_rate_component AS
SELECT a.mandt, a.aland AS country_code, a.mwskz AS tax_code, '' AS jurisdiction_code, a.kschl AS condition_type,
       k.kbetr / 10 AS rate_percent, DATE '1900-01-01' AS valid_from, DATE '9999-12-31' AS valid_to
FROM sap.a003 a
JOIN sap.konp k ON k.mandt = a.mandt AND k.knumh = a.knumh AND k.kappl = a.kappl AND k.kschl = a.kschl
WHERE a.kappl = 'TX' AND k.krech = 'A' AND coalesce(k.loevm_ko, '') = ''
UNION ALL
SELECT a.mandt, a.aland, a.mwskz, a.txjcd, a.kschl, k.kbetr / 10, a.datab, a.datbi
FROM sap.a053 a
JOIN sap.konp k ON k.mandt = a.mandt AND k.knumh = a.knumh AND k.kappl = a.kappl AND k.kschl = a.kschl
WHERE a.kappl = 'TX' AND k.krech = 'A' AND coalesce(k.loevm_ko, '') = '';
"""


def ddl() -> str:
    parts = ["CREATE SCHEMA IF NOT EXISTS sap;"]
    for table in SAP_TABLES.values():
        columns = ",\n".join(f"    {c.name} {c.type.upper()}{' NOT NULL' if c.key else ''}" for c in table.columns)
        parts.append(f"CREATE TABLE IF NOT EXISTS sap.{table.name.lower()} (\n{columns},\n    PRIMARY KEY ({', '.join(table.keys)})\n);")
    return "\n".join(parts) + _CONTROL_AND_VIEWS
