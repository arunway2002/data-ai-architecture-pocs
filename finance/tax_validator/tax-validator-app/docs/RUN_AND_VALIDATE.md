# Run and validate

## 1. Start

Docker Desktop must be running. Ollama with `llama3.2:latest` is needed only for `POST /validate-invoice`.

```bash
cd ~/Desktop/tax_validator/tax-validator-app
docker compose up -d --build
docker compose ps
```

Both containers should be `Up`, and Postgres should be `healthy`. Your existing database rows are kept.

## 2. Validate everything with two commands

Unit tests for the rule checks (expect `Ran 9 tests` and `OK`):

```bash
docker compose exec tax-validator-app python -m unittest discover -s tests -v
```

End-to-end check of the running API (expect 11 `PASS` lines and `All checks passed.`). It adds rows to the audit log:

```bash
python3 tests/smoke_test.py
```

## 3. Try the endpoints yourself

You can also use Swagger UI at http://localhost:8000/docs.

Valid invoice, expect `"is_valid":true`:

```bash
curl -s -X POST http://localhost:8000/validate-invoice/rules -H "Content-Type: application/json" -d @sample_invoices/valid_invoice.json
```

Invalid invoice, expect `"is_valid":false` and an expected rate of 19:

```bash
curl -s -X POST http://localhost:8000/validate-invoice/rules -H "Content-Type: application/json" -d @sample_invoices/invalid_invoice.json
```

Batch, expect `"total":4,"valid":2,"invalid":2`:

```bash
curl -s -X POST http://localhost:8000/validate-invoices/batch -H "Content-Type: application/json" -d @sample_invoices/batch_invoices.json
```

Rules and audit log:

```bash
curl -s "http://localhost:8000/tax-rules?country_code=DE"
curl -s "http://localhost:8000/audit-logs?is_valid=false&limit=5"
curl -s http://localhost:8000/audit-logs/summary
```

MCP tools:

```bash
bash mcp_testing.sh
```

AI endpoint. It can take a minute or more, and its verdict can be wrong (see Known limits in [ARCHITECTURE.md](ARCHITECTURE.md)):

```bash
curl -s -X POST http://localhost:8000/validate-invoice -H "Content-Type: application/json" -d @sample_invoices/valid_invoice.json
```

## 4. Stop

```bash
docker compose down
```

Adding `-v` to that command also deletes the database.

## Troubleshooting

- **`/audit-logs` returns 500 with "connection refused":** `DB_PORT` in `docker-compose.yml` must be `5432`. Port 5433 is only for connecting from your Mac.
- **Port 8000 or 5433 is in use:** stop the other program, or change the left-hand port number in `docker-compose.yml`.
- **The AI endpoint returns 500:** check that Ollama is running with `curl -s http://localhost:11434/api/tags`.
