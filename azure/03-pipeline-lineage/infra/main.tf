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
  resource_providers_to_register = ["Microsoft.DataFactory"]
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
    project = "poc-lineage"
    purpose = "proof-of-concept"
  }
}

resource "azurerm_resource_group" "main" {
  name     = "rg-poc-lineage"
  location = var.location
  tags     = local.tags
}

# An empty factory. "python -m lineage.azure_factory upload" adds the sample pipelines.
resource "azurerm_data_factory" "main" {
  name                = "adf-lineage-${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  tags                = local.tags
}

output "resource_group" {
  value = azurerm_resource_group.main.name
}

output "factory_name" {
  value = azurerm_data_factory.main.name
}
