# Supplier email agent

Suppliers often ask "when will you pay my invoice?". This Azure Function reads such an email, finds the invoice and writes a draft answer. Anything doubtful goes to a person, and no email is ever sent.

**Shows:** event-driven design, Azure Functions, Cosmos DB, optional Azure AI Foundry model, duplicate protection, human review, managed identity, Terraform.

## Architecture

```mermaid
flowchart LR
  mail["Supplier email<br/>as an event"] --> hub["Azure Event Hubs"]
  test["HTTP request<br/>for testing"] --> fn
  hub --> fn["Azure Function"]
  fn --> dup{"Seen before?"}
  dup -->|yes| stop["Stop"]
  dup -->|no| classify["Classify<br/>AI model or fixed rules"]
  classify --> rules{"Checks passed?"}
  rules -->|yes| draft["Draft reply"]
  rules -->|no| person["Human review"]
  draft --> cosmos[("Cosmos DB")]
  person --> cosmos
  fn -.-> insights["Application Insights"]
```

## When a person takes over

- The supplier mentions new bank details, a common sign of fraud.
- The sender's address does not belong to the supplier of that invoice.
- The invoice is not found, is blocked, or the email names more than one.
- The confidence is below 0.8, the model fails, or it returns an invoice number that is not in the email.

## Run on your computer

You need Python 3.13. Without Azure settings, fixed rules replace the model and memory replaces Cosmos DB.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python run_local.py samples/status_question.json
pytest
```

## Run on Azure

You need [Azure Functions Core Tools](https://learn.microsoft.com/azure/azure-functions/functions-run-local). Read [costs and clean-up](../README.md#costs-and-clean-up) first. The plan type (Flex Consumption) is not available in every region. This command lists the regions:

```bash
az functionapp list-flexconsumption-locations --output table
```

1. Create the resources and publish the code:

   ```bash
   cd infra
   terraform init
   terraform apply
   cd ..
   func azure functionapp publish "$(terraform -chdir=infra output -raw function_app)"
   ```

2. Get the function key and send the sample email:

   ```bash
   APP="$(terraform -chdir=infra output -raw function_app)"
   KEY="$(az functionapp function keys list -g "$(terraform -chdir=infra output -raw resource_group)" -n "$APP" --function-name supplier_email_http --query default -o tsv)"
   curl -X POST "https://$APP.azurewebsites.net/api/supplier-email" -H "x-functions-key: $KEY" -H "Content-Type: application/json" -d @samples/status_question.json
   ```

   The first answer is a draft reply. The same request again returns `duplicate`.

3. Optional: use a model. Deploy a chat model that supports structured outputs in Azure AI Foundry, and give the function's identity (`terraform output function_identity`) a role that may call it, such as *Cognitive Services OpenAI User*. Then run Terraform again:

   ```bash
   terraform -chdir=infra apply -var ai_endpoint="https://<name>.openai.azure.com" -var ai_deployment="<deployment>"
   ```

## Design decisions

| Decision | Reason |
|---|---|
| Two layers of duplicate protection | Memory stops quick repeats without a database call. Cosmos DB stops the rest, also with several servers |
| An unfinished claim expires after 10 minutes | If the server stops halfway, the email can be handled later |
| The model only classifies | The answer text comes from a template and the invoice data, so the model cannot promise a payment |
| Email text is not stored | Only the result is saved, and it is deleted after 90 days |
| Managed identity for Cosmos DB, Event Hubs and the model | No keys for these in settings. The function's own storage still uses a key, which Terraform keeps in its state file |
