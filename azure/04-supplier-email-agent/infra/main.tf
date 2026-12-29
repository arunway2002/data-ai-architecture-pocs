terraform {
  required_version = ">= 1.9"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

# Set ARM_SUBSCRIPTION_ID and sign in with "az login" before you run Terraform.
provider "azurerm" {
  resource_providers_to_register = [
    "Microsoft.App",
    "Microsoft.DocumentDB",
    "Microsoft.EventHub",
    "Microsoft.Insights",
    "Microsoft.OperationalInsights",
    "Microsoft.Storage",
    "Microsoft.Web",
  ]
  features {}
}

variable "location" {
  description = "Azure region"
  type        = string
  default     = "germanywestcentral"
}

# Some Azure names must be unique worldwide.
resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

locals {
  tags = {
    project = "poc-supplier-agent"
    purpose = "proof-of-concept"
  }
}

resource "azurerm_resource_group" "main" {
  name     = "rg-poc-supplier-agent"
  location = var.location
  tags     = local.tags
}

variable "ai_endpoint" {
  description = "Optional. Address of your Azure AI Foundry resource, https://<name>.openai.azure.com. Empty: fixed rules are used"
  type        = string
  default     = ""
}

variable "ai_deployment" {
  description = "Optional. Name of the model deployment"
  type        = string
  default     = ""
}

data "azurerm_client_config" "current" {}

# Events
resource "azurerm_eventhub_namespace" "main" {
  name                = "evhns-supplier-${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  sku                 = "Basic"
  capacity            = 1
  tags                = local.tags
}

resource "azurerm_eventhub" "emails" {
  name              = "supplier-emails"
  namespace_id      = azurerm_eventhub_namespace.main.id
  partition_count   = 2
  message_retention = 1
}

# State. Serverless Cosmos DB costs money per request and has no fixed hourly price.
resource "azurerm_cosmosdb_account" "main" {
  name                         = "cosmos-supplier-${random_string.suffix.result}"
  resource_group_name          = azurerm_resource_group.main.name
  location                     = azurerm_resource_group.main.location
  offer_type                   = "Standard"
  local_authentication_enabled = false # No keys, only Microsoft Entra identities
  tags                         = local.tags

  capabilities {
    name = "EnableServerless"
  }
  consistency_policy {
    consistency_level = "Session"
  }
  geo_location {
    location          = azurerm_resource_group.main.location
    failover_priority = 0
  }
}

resource "azurerm_cosmosdb_sql_database" "main" {
  name                = "supplier_agent"
  resource_group_name = azurerm_resource_group.main.name
  account_name        = azurerm_cosmosdb_account.main.name
}

resource "azurerm_cosmosdb_sql_container" "emails" {
  name                = "emails"
  resource_group_name = azurerm_resource_group.main.name
  account_name        = azurerm_cosmosdb_account.main.name
  database_name       = azurerm_cosmosdb_sql_database.main.name
  partition_key_paths = ["/id"]
  default_ttl         = 7776000 # Results are deleted after 90 days
}

# Monitoring
resource "azurerm_log_analytics_workspace" "main" {
  name                = "log-supplier-${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
  tags                = local.tags
}

resource "azurerm_application_insights" "main" {
  name                = "appi-supplier-${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  workspace_id        = azurerm_log_analytics_workspace.main.id
  application_type    = "web"
  tags                = local.tags
}

# Function app
resource "azurerm_storage_account" "function" {
  name                     = "stsupplier${random_string.suffix.result}"
  resource_group_name      = azurerm_resource_group.main.name
  location                 = azurerm_resource_group.main.location
  account_tier             = "Standard"
  account_replication_type = "LRS"
  tags                     = local.tags
}

resource "azurerm_storage_container" "code" {
  name                  = "function-code"
  storage_account_id    = azurerm_storage_account.function.id
  container_access_type = "private"
}

resource "azurerm_service_plan" "main" {
  name                = "asp-supplier-${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  os_type             = "Linux"
  sku_name            = "FC1"
  tags                = local.tags
}

resource "azurerm_function_app_flex_consumption" "main" {
  name                = "func-supplier-${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  service_plan_id     = azurerm_service_plan.main.id
  https_only          = true
  tags                = local.tags

  runtime_name           = "python"
  runtime_version        = "3.13"
  maximum_instance_count = 40
  instance_memory_in_mb  = 2048

  storage_container_type      = "blobContainer"
  storage_container_endpoint  = "${azurerm_storage_account.function.primary_blob_endpoint}${azurerm_storage_container.code.name}"
  storage_authentication_type = "StorageAccountConnectionString"
  storage_access_key          = azurerm_storage_account.function.primary_access_key

  identity {
    type = "SystemAssigned"
  }

  site_config {
    application_insights_connection_string = azurerm_application_insights.main.connection_string
  }

  app_settings = {
    COSMOS_ENDPOINT                   = azurerm_cosmosdb_account.main.endpoint
    EVENTHUB__fullyQualifiedNamespace = "${azurerm_eventhub_namespace.main.name}.servicebus.windows.net"
    AI_ENDPOINT                       = var.ai_endpoint
    AI_DEPLOYMENT                     = var.ai_deployment
  }
}

# Rights: the function may read events and write results. You may send test events.
resource "azurerm_role_assignment" "function_reads_events" {
  scope                = azurerm_eventhub_namespace.main.id
  role_definition_name = "Azure Event Hubs Data Receiver"
  principal_id         = azurerm_function_app_flex_consumption.main.identity[0].principal_id
}

resource "azurerm_role_assignment" "you_send_events" {
  scope                = azurerm_eventhub.emails.id
  role_definition_name = "Azure Event Hubs Data Sender"
  principal_id         = data.azurerm_client_config.current.object_id
}

# 00000000-0000-0000-0000-000000000002 is the built-in role "Cosmos DB Data Contributor"
resource "azurerm_cosmosdb_sql_role_assignment" "function_writes_results" {
  resource_group_name = azurerm_resource_group.main.name
  account_name        = azurerm_cosmosdb_account.main.name
  role_definition_id  = "${azurerm_cosmosdb_account.main.id}/sqlRoleDefinitions/00000000-0000-0000-0000-000000000002"
  principal_id        = azurerm_function_app_flex_consumption.main.identity[0].principal_id
  scope               = "${azurerm_cosmosdb_account.main.id}/dbs/${azurerm_cosmosdb_sql_database.main.name}"
}

output "function_app" {
  value = azurerm_function_app_flex_consumption.main.name
}

output "resource_group" {
  value = azurerm_resource_group.main.name
}

output "event_hub_namespace" {
  value = "${azurerm_eventhub_namespace.main.name}.servicebus.windows.net"
}

output "function_identity" {
  description = "Give this identity access to your model if you use Azure AI Foundry"
  value       = azurerm_function_app_flex_consumption.main.identity[0].principal_id
}
