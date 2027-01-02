# Finance: proofs of concept

> **Status:** the SAP tax validator is validated on a laptop from start to finish.

Finance projects by [Arun Kumar](https://www.linkedin.com/in/arunwaykumar), Data Architect. They show how I use data models, tax rules and AI to check invoices. My main project, deployed and tested in Azure, is the [SAP and Azure invoice check](https://github.com/arunway2002/azure_sap_finance_ai_poc). My other Azure projects are in [azure-data-ai-pocs](https://github.com/arunway2002/azure-data-ai-pocs).

| Area | Project | Main topics |
|---|---|---|
| Finance | [SAP tax validator](finance/sap-tax-validator) | PDF extraction, tax rules, FastAPI, MCP, LangGraph, React |

## Example: SAP tax validator

![SAP tax validator architecture](finance/sap-tax-validator/docs/poc-architecture.png)

## How the projects are built

- **Made-up data only.** There is no company or customer data in this repository.
- **Runs on a laptop.** You can try the tax validator without a cloud account.
- **Tests.** The tax validator has unit tests and tests of the running app, with 31 test invoices.
- **Honest status.** The README says what works and which parts are simulated.
