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
variable "operator_group" {
  type = object({ id = string, name = string })
}
variable "network" {
  type = object({ id = string, endpoints = string, postgres = string })
}
