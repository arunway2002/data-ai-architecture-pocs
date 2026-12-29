# Azure proofs of concept

Four small projects on Azure data and AI services. Each one has its own README with a diagram, simple code, automatic tests and Terraform files.

| Project | Question it answers | Azure services |
|---|---|---|
| [01 Supply chain lakehouse](01-supply-chain-lakehouse) | Which suppliers deliver on time? | Databricks, Delta Lake |
| [02 Real-time shopper events](02-realtime-shopper-events) | What are shoppers looking at right now? | Event Hubs, Databricks |
| [03 Pipeline lineage](03-pipeline-lineage) | What breaks if this table changes? | Data Factory |
| [04 Supplier email agent](04-supplier-email-agent) | Can we answer payment questions faster? | Functions, Event Hubs, Cosmos DB, AI Foundry |

**Status:** all four run on a laptop and pass their tests. The deployment to Azure is prepared and not tested yet.

## Before you use Azure

Install [Terraform](https://developer.hashicorp.com/terraform/install) and the [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli), then sign in:

```bash
az login
export ARM_SUBSCRIPTION_ID="$(az account show --query id -o tsv)"
```

`terraform plan` only shows what would be created. `terraform apply` creates it, after you type `yes`.

The region is `germanywestcentral`. To change it, add `-var location=westeurope`.

## Costs and clean-up

- Event Hubs (02 and 04) costs money for every hour it exists, even without traffic.
- Databricks (01 and 02) costs money while compute runs. Stop your cluster when you finish.
- The other services charge mainly for use, so small tests should cost little. Check the [Azure price calculator](https://azure.microsoft.com/pricing/calculator/) and set a budget alert in the portal.

Delete everything a project created as soon as you finish testing. This also deletes its data. Run it in the project's `infra` folder:

```bash
terraform destroy
```

Terraform's state file can contain keys. It stays on your computer, because `.gitignore` excludes it.
