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
  resource_providers_to_register = ["Microsoft.EventHub"]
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
    project = "poc-shopper-events"
    purpose = "proof-of-concept"
  }
}

resource "azurerm_resource_group" "main" {
  name     = "rg-poc-shopper-events"
  location = var.location
  tags     = local.tags
}

data "azurerm_client_config" "current" {}

# Standard is the lowest tier with the Kafka endpoint that Databricks reads from.
resource "azurerm_eventhub_namespace" "main" {
  name                = "evhns-shopper-${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  sku                 = "Standard"
  capacity            = 1
  tags                = local.tags
}

resource "azurerm_eventhub" "events" {
  name              = "shopper-events"
  namespace_id      = azurerm_eventhub_namespace.main.id
  partition_count   = 2
  message_retention = 1
}

# The producer signs in as you, without a key.
resource "azurerm_role_assignment" "producer" {
  scope                = azurerm_eventhub.events.id
  role_definition_name = "Azure Event Hubs Data Sender"
  principal_id         = data.azurerm_client_config.current.object_id
}

# Databricks gets a key that can only read this one event hub.
resource "azurerm_eventhub_authorization_rule" "listen" {
  name                = "databricks-listen"
  namespace_name      = azurerm_eventhub_namespace.main.name
  eventhub_name       = azurerm_eventhub.events.name
  resource_group_name = azurerm_resource_group.main.name
  listen              = true
  send                = false
  manage              = false
}

output "namespace" {
  value = "${azurerm_eventhub_namespace.main.name}.servicebus.windows.net"
}

output "listen_connection_string" {
  value     = azurerm_eventhub_authorization_rule.listen.primary_connection_string
  sensitive = true
}
