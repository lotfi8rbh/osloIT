# Optional managed PostgreSQL. It is billed even when idle (unless your subscription has
# a free-tier allowance), so the default is SQLite inside the container.

resource "random_password" "postgres" {
  count   = var.use_postgres ? 1 : 0
  length  = 32
  special = false
}

resource "azurerm_postgresql_flexible_server" "main" {
  count                  = var.use_postgres ? 1 : 0
  name                   = "${var.name}-${var.postgres_suffix}"
  resource_group_name    = azurerm_resource_group.main.name
  location               = azurerm_resource_group.main.location
  version                = "16"
  sku_name               = "B_Standard_B1ms"
  storage_mb             = 32768
  administrator_login    = "bikes"
  administrator_password = random_password.postgres[0].result
  zone                   = "1"
}

resource "azurerm_postgresql_flexible_server_database" "bikes" {
  count     = var.use_postgres ? 1 : 0
  name      = "bikes"
  server_id = azurerm_postgresql_flexible_server.main[0].id
}

# 0.0.0.0 is Azure's convention for "allow connections from Azure services".
resource "azurerm_postgresql_flexible_server_firewall_rule" "azure" {
  count            = var.use_postgres ? 1 : 0
  name             = "azure-services"
  server_id        = azurerm_postgresql_flexible_server.main[0].id
  start_ip_address = "0.0.0.0"
  end_ip_address   = "0.0.0.0"
}

locals {
  database_url = var.use_postgres ? format(
    "postgresql+psycopg://bikes:%s@%s:5432/bikes?sslmode=require",
    random_password.postgres[0].result,
    azurerm_postgresql_flexible_server.main[0].fqdn,
  ) : "sqlite:////app/data/bikes.db"
}
