# Invoice to pay: architecture

An event-driven design for supplier invoice emails. AI agents read the email and its attachments, check the invoice status, and pass doubtful cases to a specialist.

![Invoice-to-pay architecture](diagrams/invoice-to-pay-architecture.png)

| Step | What happens |
|---|---|
| 1. Email intake | Microsoft Graph reports a new email. Attachments go to Blob Storage and an event goes to Event Hubs |
| 2. Duplicate check | A short memory cache and Cosmos DB make sure that each email is handled once |
| 3. Agents | An orchestrator uses Document Intelligence and checking agents, and asks the invoice systems for the status |
| 4. Human review | A specialist approves or corrects the answer before it goes to the supplier |

This folder contains the design only. A small working example of steps 2 to 4 is in [supplier-email-agent](https://github.com/arunway2002/azure-data-ai-pocs/tree/main/04-supplier-email-agent).

Editable diagram: [invoice-to-pay-architecture.drawio](diagrams/invoice-to-pay-architecture.drawio)
