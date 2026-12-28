resource "azurerm_virtual_network" "spoke" {
  name                = "vnet-${var.base.name}"
  location            = var.base.location
  resource_group_name = var.base.resource_group
  address_space       = ["10.${var.network_number}.0.0/16"]
  tags                = var.base.tags
}

resource "azurerm_subnet" "nodes" {
  name                 = "nodes"
  resource_group_name  = var.base.resource_group
  virtual_network_name = azurerm_virtual_network.spoke.name
  address_prefixes     = [cidrsubnet(one(azurerm_virtual_network.spoke.address_space), 4, 0)]
}

resource "azurerm_subnet" "endpoints" {
  name                 = "endpoints"
  resource_group_name  = var.base.resource_group
  virtual_network_name = azurerm_virtual_network.spoke.name
  address_prefixes     = [cidrsubnet(one(azurerm_virtual_network.spoke.address_space), 8, 16)]
}

resource "azurerm_subnet" "postgres" {
  name                 = "postgres"
  resource_group_name  = var.base.resource_group
  virtual_network_name = azurerm_virtual_network.spoke.name
  address_prefixes     = [cidrsubnet(one(azurerm_virtual_network.spoke.address_space), 8, 17)]
  delegation {
    name = "postgres"
    service_delegation {
      name    = "Microsoft.DBforPostgreSQL/flexibleServers"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}

data "azurerm_virtual_network" "hub" {
  count               = var.hub == null ? 0 : 1
  name                = var.hub.vnet_name
  resource_group_name = var.hub.resource_group
}

resource "azurerm_virtual_network_peering" "to_hub" {
  count                     = var.hub == null ? 0 : 1
  name                      = "to-hub"
  resource_group_name       = var.base.resource_group
  virtual_network_name      = azurerm_virtual_network.spoke.name
  remote_virtual_network_id = data.azurerm_virtual_network.hub[0].id
  allow_forwarded_traffic   = true
}

resource "azurerm_virtual_network_peering" "to_spoke" {
  count                     = var.hub == null ? 0 : 1
  name                      = "to-${var.base.name}"
  resource_group_name       = var.hub.resource_group
  virtual_network_name      = var.hub.vnet_name
  remote_virtual_network_id = azurerm_virtual_network.spoke.id
  allow_forwarded_traffic   = true
  depends_on                = [azurerm_virtual_network_peering.to_hub]
}

resource "azurerm_route_table" "egress" {
  count               = var.hub == null ? 0 : 1
  name                = "rt-${var.base.name}"
  location            = var.base.location
  resource_group_name = var.base.resource_group
  tags                = var.base.tags
  route {
    name                   = "firewall"
    address_prefix         = "0.0.0.0/0"
    next_hop_type          = "VirtualAppliance"
    next_hop_in_ip_address = var.hub.firewall_ip
  }
}

resource "azurerm_subnet_route_table_association" "egress" {
  count          = var.hub == null ? 0 : 1
  subnet_id      = azurerm_subnet.nodes.id
  route_table_id = azurerm_route_table.egress[0].id
}

output "spoke" {
  value = {
    id            = azurerm_virtual_network.spoke.id
    nodes         = azurerm_subnet.nodes.id
    endpoints     = azurerm_subnet.endpoints.id
    postgres      = azurerm_subnet.postgres.id
    postgres_cidr = one(azurerm_subnet.postgres.address_prefixes)
    services      = "10.${var.network_number + 1}.0.0/16"
    pods          = "10.${var.network_number + 2}.0.0/16"
    outbound_type = var.hub == null ? "loadBalancer" : "userDefinedRouting"
  }
  depends_on = [azurerm_virtual_network_peering.to_spoke, azurerm_subnet_route_table_association.egress]
}
