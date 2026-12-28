# Tax Validator architecture (version 1.1.0)

The editable diagrams are in [tax-validator-architecture.drawio](tax-validator-architecture.drawio), which has three pages. The PNG files are exports of those pages.

## System

![System architecture](system-architecture.png)

| Component | File or container | Role |
|---|---|---|
| FastAPI | `main.py` | HTTP routes, and mounts the MCP server at `/mcp/` |
| LangGraph agent | `agent_graph.py` | AI validation with llama3.2 through Ollama |
| Validation service (new) | `validation_service.py` | Rule lookup, duplicate check, audit rows and audit queries |
| Rule checks (new) | `tax_rules.py` | Exact decimal arithmetic, with no database or network |
| MCP tools | `mcp_server.py` | `get_tax_rule` and `record_validation_audit` |
| PostgreSQL 16 | `tax_validator_postgres` | `tax_rates` and `invoice_audit_log` |

## API

| Method and path | Uses the LLM | Status | Purpose |
|---|---|---|---|
| `GET /health` | No | Existing | Liveness |
| `POST /validate-invoice` | Yes | Existing | AI validation |
| `POST /validate-invoice/rules` | No | New | Rule-based validation of one invoice |
| `POST /validate-invoices/batch` | No | New | The same checks for 1 to 100 invoices |
| `GET /tax-rules` | No | New | Active rules; filter by `country_code`, `tax_type` |
| `GET /audit-logs` | No | Extended | Newest 20 by default; filter by `invoice_id`, `is_valid`, `limit` (1 to 200) |
| `GET /audit-logs/summary` | No | New | Counts and tax variance per country |

## Validation flows

![Validation flows](validation-flows.png)

An invoice fails the rules path if any of these is true:

- No active tax rule exists for its country, tax type and category.
- Its tax rate differs from the rule.
- Its tax amount is more than 0.02 away from net × rate, rounded half up to the cent.
- Its total is more than 0.02 away from net + tax.

An invoice number already in the audit log for the same vendor gives a warning, not a failure.

## Database

![Database tables](database.png)

The schema did not change, so an existing database volume keeps working. Rows written by the rules path have a `validation_reason` that starts with `[rules]`.

## Design decisions

- **Separate rules path.** Tax arithmetic has one right answer, so the new endpoints compute it instead of asking a model.
- **No new MCP tools.** The agent loads every tool on the server, and more choices would make a small model less reliable.
- **Rules are read-only over HTTP.** The API has no login, so tax rates can only be changed in SQL.

- **Credentials come only from `.env`.** Docker Compose passes them to both containers and refuses to start if one is missing. Git ignores `.env`; `.env.example` lists the variables.

## Known limits

- **The AI endpoint can give wrong verdicts.** With llama3.2, the valid sample invoice was reported as invalid. The model did not call `get_tax_rule`, made up an expected rate of 7%, and no audit row was saved. Use the rules endpoints when the verdict matters.
- The API has no authentication, so run it only on a trusted machine or network.
- Credit notes (negative amounts) are rejected by the rules endpoints.
- `requirements.txt` does not pin most versions, so a rebuild without Docker's cache can install newer libraries.
