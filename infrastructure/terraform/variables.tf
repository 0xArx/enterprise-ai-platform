variable "environment" {
  type = string
  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "Use one of the three documented environments."
  }
}
variable "prefix" {
  type        = string
  description = "Short application or customer slug. Names also include an environment and subscription suffix."
  default     = "eai"
  validation {
    condition     = can(regex("^[a-z][a-z0-9]{2,6}$", var.prefix))
    error_message = "Use 3–7 lowercase letters or digits, starting with a letter."
  }
}
variable "location" {
  type    = string
  default = "eastus"
}
variable "operator_group" {
  type = object({
    id   = string
    name = string
  })
  description = "Existing, tightly controlled Entra break-glass group for AKS and the PostgreSQL bootstrap."
  validation {
    condition     = can(regex("(?i)^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$", var.operator_group.id)) && length(trimspace(var.operator_group.name)) > 0
    error_message = "Specify the object ID and display name of the Entra group."
  }
}
variable "workload" {
  type = object({
    namespace       = string
    service_account = string
  })
  default = {
    namespace       = "enterprise-ai"
    service_account = "enterprise-ai"
  }
  validation {
    condition     = alltrue([for name in values(var.workload) : can(regex("^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$", name))])
    error_message = "Use a valid DNS label for each workload identity component."
  }
}
variable "nodes" {
  type = object({
    min     = number
    max     = number
    vm_size = optional(string, "Standard_D4s_v5")
  })
  validation {
    condition     = var.nodes.min >= (var.environment == "prod" ? 3 : 2) && var.nodes.max >= var.nodes.min && var.nodes.max <= 20 && alltrue([for n in [var.nodes.min, var.nodes.max] : n == floor(n)])
    error_message = "Choose whole numbers from 2 through 20, minimum 3 in prod, with min <= max."
  }
}
variable "gpu" {
  type = object({
    max     = number
    vm_size = optional(string, "Standard_NC4as_T4_v3")
  })
  description = "Opt-in GPU node pool. Zero removes the pool, a positive ceiling allows scale from zero."
  default     = { max = 0 }
  validation {
    condition     = var.gpu.max >= 0 && var.gpu.max <= 4 && var.gpu.max == floor(var.gpu.max) && startswith(var.gpu.vm_size, "Standard_N")
    error_message = "GPU ceiling must be an integer from 0 through 4 with an N-series SKU."
  }
}
variable "network_number" {
  type        = number
  description = "Second octet of the 10.x.0.0/16 spoke. Service and pod ranges occupy the next two /16 blocks."
  validation {
    condition     = var.network_number >= 0 && var.network_number <= 253 && var.network_number == floor(var.network_number)
    error_message = "Choose a whole number from 0 through 253."
  }
}
variable "hub" {
  description = "Existing same-subscription Azure Firewall hub. Terraform creates peering and routes. Required in prod."
  type = object({
    resource_group = string
    vnet_name      = string
    firewall_ip    = string
  })
  default = null
  validation {
    condition     = var.hub == null ? var.environment != "prod" : can(cidrnetmask("${var.hub.firewall_ip}/32")) && length(var.hub.resource_group) > 0 && length(var.hub.vnet_name) > 0
    error_message = "Provide the hub resource group, network name and firewall IPv4 address. Prod requires a hub."
  }
}
variable "tags" {
  type        = map(string)
  description = "Extra resource tags, including the billing owner or cost centre."
  default     = {}
}
