# SAP tax validator

> **Status: validated on a laptop (January 2027).** All 31 test invoices give the expected result, and the automatic tests pass.

Does the tax on this invoice match SAP and the tax rules? The app reads invoice PDFs, gives every field a confidence score, and compares the result with SAP data for German VAT and US sales tax.

All data is made up. SAP is simulated with CSV files.

**Shows:** data modelling, PDF extraction, tax rules, REST API, MCP tools, LangGraph, PostgreSQL, React, Docker.

![Architecture](docs/poc-architecture.png)

## Start

You need Docker Desktop. [Ollama](https://ollama.com/) with `llama3.2:latest` is needed only for the written explanation of one endpoint.

```bash
cp -n .env.example .env
```

Open `.env` and write your own database name, user and password. The app does not start while one of them is empty. Then start it:

```bash
docker compose up -d --build
```

Open the web page at http://localhost:3000 or the API documentation at http://localhost:8000/docs.

## How it works

1. The CSV files in `sapinput/` are loaded into PostgreSQL.
2. An invoice PDF is uploaded in the web page or through the API.
3. Fixed rules, not a language model, read the fields and calculate the confidence.
4. The invoice is compared with SAP and the tax rules.
5. Reports show mismatches, with filters. AI assistants can use the same functions through MCP.

## Documents

- [Architecture and data model](docs/ARCHITECTURE.md)
- [Run and validate](docs/RUN_AND_VALIDATE.md)
- [Test guide (Word)](docs/SAP_Tax_Validator_Test_Guide.docx) and [test workbook (Excel)](docs/SAP_Tax_Validator_Test_Workbook.xlsx)
- [MCP Inspector guide (Word)](docs/MCP_Inspector_Validation_Guide.docx)
