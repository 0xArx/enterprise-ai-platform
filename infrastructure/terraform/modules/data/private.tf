resource "azurerm_container_registry" "images" {
  name                          = "acr${replace(var.base.name, "-", "")}"
  resource_group_name           = var.base.resource_group
  location                      = var.base.location
  sku                           = "Premium"
  role_assignment_mode          = "LegacyRegistryPermissions"
  admin_enabled                 = false
  anonymous_pull_enabled        = false
  public_network_access_enabled = false
  network_rule_bypass_option    = "None"
  data_endpoint_enabled         = true
  tags                          = var.base.tags
}

resource "azurerm_key_vault" "runtime" {
  name                          = "kv${replace(var.base.name, "-", "")}"
  location                      = var.base.location
  resource_group_name           = var.base.resource_group
  tenant_id                     = var.base.tenant_id
  sku_name                      = "standard"
  rbac_authorization_enabled    = true
  public_network_access_enabled = false
  purge_protection_enabled      = true
  soft_delete_retention_days    = 90
  network_acls {
    bypass         = "None"
    default_action = "Deny"
  }
  tags = var.base.tags
}

locals {
  targets = {
    vault    = azurerm_key_vault.runtime.id
    registry = azurerm_container_registry.images.id
  }
  zones = {
    vault    = "privatelink.vaultcore.azure.net"
    registry = "privatelink.azurecr.io"
    postgres = "${var.base.name}.postgres.database.azure.com"
  }
}

resource "azurerm_private_dns_zone" "zone" {
  for_each            = local.zones
  name                = each.value
  resource_group_name = var.base.resource_group
  tags                = var.base.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "spoke" {
  for_each             = local.zones
  name                 = "link-${each.key}"
  private_dns_zone_id  = azurerm_private_dns_zone.zone[each.key].id
  virtual_network_id   = var.network.id
  registration_enabled = false
  tags                 = var.base.tags
}

resource "azurerm_private_endpoint" "target" {
  for_each            = local.targets
  name                = "pe-${each.key}-${var.base.name}"
  resource_group_name = var.base.resource_group
  location            = var.base.location
  subnet_id           = var.network.endpoints
  tags                = var.base.tags

  private_service_connection {
    name                           = "psc-${each.key}"
    private_connection_resource_id = each.value
    is_manual_connection           = false
    subresource_names              = [each.key]
  }
  private_dns_zone_group {
    name                 = "default"
    private_dns_zone_ids = [azurerm_private_dns_zone.zone[each.key].id]
  }
}
