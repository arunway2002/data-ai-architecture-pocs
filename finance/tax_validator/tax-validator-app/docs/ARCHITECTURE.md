# Tax Validator architecture (version 2.0.0)

The editable diagrams are in [sap-invoice-poc.drawio](sap-invoice-poc.drawio), which has four pages. The PNG files are exports of those pages.

## System

![Architecture](poc-architecture.png)

| Component | File or container | Role |
|---|---|---|
| Web page | `ui/`, container `tax_validator_ui` | React, served by nginx on port 3000. Forwards `/api` and `/mcp` to the app |
| REST API | `main.py`, `invoice_api.py` | Endpoints; the full list is at http://localhost:8000/docs |
| SAP load | `sap_tables.py`, `sap_loader.py` | Table definitions, and the CSV load into the schema `sap` |
| PDF extraction | `pdf_extractor.py` | Reads header fields and lines from text PDFs, German and US formats |
| Validation | `invoice_validator.py` | Confidence scores and tax rules. No database, network or LLM |
| Pipeline | `invoice_service.py` | Stores, scores and validates invoices; queries for the reports |
| MCP tools | `mcp_server.py` | Six tools at `/mcp/` |
| JSON validation | `agent_graph.py`, `validation_service.py`, `tax_rules.py` | The original endpoints for one invoice as JSON |
| PostgreSQL 16 | `tax_validator_postgres` | Schema `sap` for SAP data, schema `public` for invoices and results |

## From PDF to result

![Validation process](validation-process.png)

## Invoice tables

![Invoice ERD](invoice-erd.png)

## SAP tables

![SAP data model](sap-data-model.png)

## Original tables

`tax_rates` and `invoice_audit_log` belong to the JSON endpoints and did not change.

![Original tables](database.png)

## Design decisions

- **Rules decide, the LLM explains.** `POST /validate-invoice` used to let llama3.2 choose the verdict, and it was often wrong. Now LangGraph calls the MCP tools and the rules in a fixed order, and the model only writes `ai_explanation`.
- **The app creates missing tables at every start.** This also upgrades an existing database, because the scripts in `docker-entrypoint-initdb.d` run only once.
- **The confidence score is a heuristic.** It adds points for how a value was found, its format and a cross-check. It is not a statistical probability.
- **Every validation run is kept**, so the history of an invoice stays visible after a correction or new SAP data.
- **SAP tables have no foreign keys**, because extracts can be partial. The load reports missing links as warnings.
- **Credentials come only from `.env`**, which git ignores.

## Known limits

- No OCR: scanned PDFs go to review.
- Cross-border invoices, reverse charge and credit notes are not covered.
- Rows deleted in SAP stay in PostgreSQL, because the load only adds and updates.
- There is no login. Run it only on a trusted machine and network.
- `requirements.txt` does not pin most versions, so a rebuild without Docker's cache can install newer libraries.

`tax-validator-architecture.drawio`, `system-architecture.png` and `validation-flows.png` show version 1.1.0.
