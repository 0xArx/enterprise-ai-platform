data "azurerm_client_config" "current" {}

locals {
  suffix = substr(sha256(data.azurerm_client_config.current.subscription_id), 0, 6)
  name   = "${var.prefix}-${var.environment}-${local.suffix}"
  base = {
    name           = local.name
    location       = azurerm_resource_group.platform.location
    resource_group = azurerm_resource_group.platform.name
    tenant_id      = data.azurerm_client_config.current.tenant_id
    tags           = azurerm_resource_group.platform.tags
  }
}

resource "azurerm_resource_group" "platform" {
  name     = "rg-${local.name}"
  location = var.location
  tags = merge(var.tags, {
    application = var.prefix
    environment = var.environment
    managed_by  = "terraform"
  })
}

module "network" {
  source         = "./modules/network"
  base           = local.base
  network_number = var.network_number
  hub            = var.hub
}

module "data" {
  source         = "./modules/data"
  base           = local.base
  environment    = var.environment
  operator_group = var.operator_group
  network        = module.network.spoke
}

module "compute" {
  source            = "./modules/compute"
  base              = local.base
  environment       = var.environment
  operator_group_id = var.operator_group.id
  nodes             = var.nodes
  gpu               = var.gpu
  workload          = var.workload
  network           = module.network.spoke
  registry_id       = module.data.registry_id
  vault_id          = module.data.vault_id
}
