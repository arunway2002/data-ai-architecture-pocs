# Data and AI architecture: proofs of concept

> **Status: PoC in progress.** The SAP tax validator is validated on a laptop from start to finish. The four Azure projects run on a laptop and are tested. The next step is to deploy them.

Small, working projects by [Arun Kumar](https://www.linkedin.com/in/arunwaykumar), Data Architect. They show how I design data models, pipelines and AI solutions on Azure. My main project, deployed and tested in Azure, is the [SAP and Azure invoice check](https://github.com/arunway2002/azure_sap_finance_ai_poc).

| Area | Project | Main topics |
|---|---|---|
| Supply chain | [Supply chain lakehouse](azure/01-supply-chain-lakehouse) | Databricks, Delta Lake, star schema, data quality |
| Retail | [Real-time shopper events](azure/02-realtime-shopper-events) | Event Hubs, Structured Streaming, features from configuration |
| Data governance | [Pipeline lineage](azure/03-pipeline-lineage) | Data Factory, notebooks, impact analysis |
| Procurement | [Supplier email agent](azure/04-supplier-email-agent) | Azure Functions, Cosmos DB, AI Foundry, human review |
| Finance | [SAP tax validator](finance/sap-tax-validator) | PDF extraction, tax rules, FastAPI, MCP, LangGraph, React |
| Finance | [Invoice to pay](finance/invoice-to-pay) | Architecture for AI agents with human review |

## Example: SAP tax validator

![SAP tax validator architecture](finance/sap-tax-validator/docs/poc-architecture.png)

## How the projects are built

- **Made-up data only.** There is no company or customer data in this repository.
- **Runs on a laptop first.** You can try every project with code without a cloud account.
- **Tests.** The Azure projects are tested automatically after every push.
- **Infrastructure as code.** Terraform creates the Azure resources.
- **Honest status.** Each area says what works and what is only a design. The Azure deployments are not tested yet.
