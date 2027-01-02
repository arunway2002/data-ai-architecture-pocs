# Run and validate

For the SAP data, the invoice PDFs and the web page, follow [SAP_Tax_Validator_Test_Guide.docx](SAP_Tax_Validator_Test_Guide.docx). Record your results in [SAP_Tax_Validator_Test_Workbook.xlsx](SAP_Tax_Validator_Test_Workbook.xlsx).

## 1. Start

Docker Desktop must be running. Ollama with `llama3.2:latest` is needed only for the explanation in `POST /validate-invoice`.

The database name, user and password come only from `.env`, which git ignores. If the file is missing, for example after a fresh clone, create it:

```bash
cp -n .env.example .env
```

Open `.env` and write your own values for `POSTGRES_DB`, `POSTGRES_USER` and `POSTGRES_PASSWORD`. Use only letters, numbers and `_`. The app does not start while a value is empty.

Start the app in the folder that contains `docker-compose.yml`:

```bash
docker compose up -d --build
docker compose ps
```

All three containers should be `Up`. Your existing database rows are kept. Open http://localhost:3000.

## 2. Validate everything with three commands

Unit tests (expect `Ran 26 tests` and `OK`):

```bash
docker compose exec tax-validator-app python -m unittest discover -s tests -v
```

SAP load, all test PDFs, reports and MCP tools (expect `All checks passed.`). It stores the test invoices:

```bash
python3 tests/poc_test.py
```

Original JSON endpoints (expect 11 `PASS` lines and `All checks passed.`). It adds rows to the audit log:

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

LangGraph endpoint. The rules decide the result and Ollama explains it, so it can take a minute:

```bash
curl -s -X POST http://localhost:8000/validate-invoice -H "Content-Type: application/json" -d @sample_invoices/valid_invoice.json
```

## 4. Stop

```bash
docker compose down
```

Adding `-v` to that command also deletes the database.

## Change the database password

Postgres reads `POSTGRES_PASSWORD` only when it first creates the database. To change it later, open a database prompt:

```bash
docker compose exec postgres-tax-db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

Type `\password`, enter the new password twice, then type `\q`. Put the same password in `.env` and restart:

```bash
docker compose up -d
```

## Start again with a new user and password

This deletes the local database with all stored invoices and the audit log. Run it before you change `.env`:

```bash
docker compose down -v
```

Then write the new values in `.env` and start the app as in section 1.

## Troubleshooting

- **"Set POSTGRES_PASSWORD in .env":** `.env` is missing or incomplete. See section 1.
- **"password authentication failed":** the user or password in `.env` differs from the one in the database. See the two sections above.
- **`/audit-logs` returns 500 with "connection refused":** `DB_PORT` in `docker-compose.yml` must be `5432`. Port 5433 is only for connecting from your Mac.
- **Port 3000, 8000 or 5433 is in use:** stop the other program, or change the left-hand port number in `docker-compose.yml`.
- **`ai_explanation` is null:** check that Ollama is running with `curl -s http://localhost:11434/api/tags`.

## Change the web page

`docker compose up -d --build` builds the page again. To see changes at once, run the development server and open http://localhost:5173:

```bash
cd ui
npm install
npm run dev
```

## Create the test data again

```bash
pip install -r requirements-dev.txt
python3 tools/generate_test_data.py
```
