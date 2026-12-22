# Terraform describes the cloud resources as code. `plan` shows what would change,
# `apply` does it, `destroy` removes everything. It remembers what it created in a
# "state" file, which can contain secrets and is therefore never committed.

terraform {
  required_version = ">= 1.6"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
}

resource "azurerm_resource_group" "main" {
  name     = "${var.name}-rg"
  location = var.location
}

# Container Apps runs containers without servers to manage. The "environment" is the
# shared boundary (network, logs) in which the app lives.
resource "azurerm_container_app_environment" "main" {
  name                = "${var.name}-env"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
}

resource "azurerm_container_app" "api" {
  name                         = var.name
  resource_group_name          = azurerm_resource_group.main.name
  container_app_environment_id = azurerm_container_app_environment.main.id
  revision_mode                = "Single"

  secret {
    name  = "database-url"
    value = local.database_url
  }

  template {
    min_replicas = 0 # scale to zero: no requests, no cost
    max_replicas = 1 # SQLite lives inside the single replica

    container {
      name   = "api"
      image  = var.image
      cpu    = 0.5
      memory = "1Gi"

      env {
        name        = "DATABASE_URL"
        secret_name = "database-url"
      }
      env {
        name  = "POLL_IN_API"
        value = "true"
      }
    }
  }

  ingress {
    external_enabled = true
    target_port      = 8000

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  lifecycle {
    # The CD pipeline ships new images; Terraform must not roll them back.
    ignore_changes = [template[0].container[0].image]
  }
}
