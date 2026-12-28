locals {
  production = var.environment == "prod"
}

resource "azurerm_postgresql_flexible_server" "db" {
  name                          = "pg-${var.base.name}"
  location                      = var.base.location
  resource_group_name           = var.base.resource_group
  version                       = "16"
  sku_name                      = var.environment == "dev" ? "B_Standard_B2s" : "GP_Standard_D2ds_v5"
  storage_mb                    = local.production ? 131072 : 32768
  auto_grow_enabled             = local.production
  backup_retention_days         = local.production ? 35 : 7
  public_network_access_enabled = false
  delegated_subnet_id           = var.network.postgres
  private_dns_zone_id           = azurerm_private_dns_zone.zone["postgres"].id
  tags                          = var.base.tags

  authentication {
    active_directory_auth_enabled = true
    password_auth_enabled         = false
    tenant_id                     = var.base.tenant_id
  }

  dynamic "high_availability" {
    for_each = local.production ? [1] : []
    content {
      mode = "ZoneRedundant"
    }
  }
  # Service-managed failovers can swap these zones.
  lifecycle {
    ignore_changes = [zone, high_availability[0].standby_availability_zone]
  }
  depends_on = [azurerm_private_dns_zone_virtual_network_link.spoke]
}

resource "azurerm_postgresql_flexible_server_active_directory_administrator" "bootstrap" {
  server_name         = azurerm_postgresql_flexible_server.db.name
  resource_group_name = var.base.resource_group
  tenant_id           = var.base.tenant_id
  object_id           = var.operator_group.id
  principal_name      = var.operator_group.name
  principal_type      = "Group"
}

resource "azurerm_postgresql_flexible_server_configuration" "parameters" {
  for_each = {
    "azure.extensions"         = "VECTOR"
    "require_secure_transport" = "on"
    "ssl_min_protocol_version" = "TLSv1.2"
    "log_connections"          = "on"
    "log_checkpoints"          = "on"
    "log_disconnections"       = "on"
  }
  server_id = azurerm_postgresql_flexible_server.db.id
  name      = each.key
  value     = each.value
}

resource "azurerm_postgresql_flexible_server_database" "documents" {
  name      = "documents"
  server_id = azurerm_postgresql_flexible_server.db.id
  charset   = "UTF8"
  collation = "en_US.utf8"
}
