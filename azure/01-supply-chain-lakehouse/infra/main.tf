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
  resource_providers_to_register = ["Microsoft.Databricks"]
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
    project = "poc-supply-chain"
    purpose = "proof-of-concept"
  }
}

resource "azurerm_resource_group" "main" {
  name     = "rg-poc-supply-chain"
  location = var.location
  tags     = local.tags
}

# Premium is needed for Unity Catalog. The workspace has no cluster, so compute costs start
# only when you run a notebook.
resource "azurerm_databricks_workspace" "main" {
  name                = "dbw-supply-chain-${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  sku                 = "premium"
  tags                = local.tags
}

output "workspace_url" {
  value = "https://${azurerm_databricks_workspace.main.workspace_url}"
}
