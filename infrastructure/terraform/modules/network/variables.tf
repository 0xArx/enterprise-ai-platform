variable "base" {
  type = object({
    name           = string
    location       = string
    resource_group = string
    tenant_id      = string
    tags           = map(string)
  })
}
variable "network_number" { type = number }
variable "hub" {
  type = object({
    resource_group = string
    vnet_name      = string
    firewall_ip    = string
  })
}
