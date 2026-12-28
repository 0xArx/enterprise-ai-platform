variable "base" {
  type = object({
    name           = string
    location       = string
    resource_group = string
    tenant_id      = string
    tags           = map(string)
  })
}
variable "environment" { type = string }
variable "registry_id" { type = string }
variable "vault_id" { type = string }
variable "operator_group_id" { type = string }
variable "nodes" {
  type = object({ min = number, max = number, vm_size = string })
}
variable "gpu" {
  type = object({ max = number, vm_size = string })
}
variable "workload" {
  type = object({ namespace = string, service_account = string })
}
variable "network" {
  type = object({ id = string, nodes = string, services = string, pods = string, outbound_type = string })
}
