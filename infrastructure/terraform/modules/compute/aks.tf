resource "azurerm_user_assigned_identity" "control" {
  name                = "aks-control-${var.base.name}"
  location            = var.base.location
  resource_group_name = var.base.resource_group
  tags                = var.base.tags
}

resource "azurerm_role_assignment" "network" {
  scope                = var.network.id
  role_definition_name = "Network Contributor"
  principal_id         = azurerm_user_assigned_identity.control.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_user_assigned_identity" "kubelet" {
  name                = "aks-kubelet-${var.base.name}"
  location            = var.base.location
  resource_group_name = var.base.resource_group
  tags                = var.base.tags
}

resource "azurerm_role_assignment" "assign_kubelet" {
  scope                = azurerm_user_assigned_identity.kubelet.id
  role_definition_name = "Managed Identity Operator"
  principal_id         = azurerm_user_assigned_identity.control.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_kubernetes_cluster" "aks" {
  name                                = "aks-${var.base.name}"
  dns_prefix                          = var.base.name
  resource_group_name                 = var.base.resource_group
  location                            = var.base.location
  tags                                = var.base.tags
  sku_tier                            = var.environment == "dev" ? "Free" : "Standard"
  private_cluster_enabled             = true
  private_cluster_public_fqdn_enabled = false
  private_dns_zone_id                 = "System"
  run_command_enabled                 = false
  local_account_disabled              = true
  role_based_access_control_enabled   = true
  azure_policy_enabled                = true
  oidc_issuer_enabled                 = true
  workload_identity_enabled           = true
  automatic_upgrade_channel           = "patch"
  node_os_upgrade_channel             = "NodeImage"

  azure_active_directory_role_based_access_control {
    tenant_id          = var.base.tenant_id
    azure_rbac_enabled = true
  }
  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.control.id]
  }
  kubelet_identity {
    client_id                 = azurerm_user_assigned_identity.kubelet.client_id
    object_id                 = azurerm_user_assigned_identity.kubelet.principal_id
    user_assigned_identity_id = azurerm_user_assigned_identity.kubelet.id
  }
  node_provisioning_profile { mode = "Manual" }
  default_node_pool {
    name                        = "system"
    temporary_name_for_rotation = "rotate"
    vm_size                     = var.nodes.vm_size
    vnet_subnet_id              = var.network.nodes
    os_sku                      = "Ubuntu"
    os_disk_size_gb             = 128
    auto_scaling_enabled        = true
    node_count                  = var.nodes.min
    min_count                   = var.nodes.min
    max_count                   = var.nodes.max
    zones                       = var.environment == "prod" ? ["1", "2", "3"] : null
    tags                        = var.base.tags
    upgrade_settings {
      max_surge = "1"
    }
  }
  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_data_plane  = "cilium"
    network_policy      = "cilium"
    load_balancer_sku   = "standard"
    outbound_type       = var.network.outbound_type
    service_cidr        = var.network.services
    dns_service_ip      = cidrhost(var.network.services, 10)
    pod_cidr            = var.network.pods
  }
  storage_profile {
    disk_driver_enabled         = true
    file_driver_enabled         = false
    snapshot_controller_enabled = true
  }
  workload_autoscaler_profile {
    keda_enabled = true
  }
  key_vault_secrets_provider {
    secret_rotation_enabled  = true
    secret_rotation_interval = "2m"
  }
  lifecycle {
    ignore_changes = [default_node_pool[0].node_count]
  }
  depends_on = [azurerm_role_assignment.network, azurerm_role_assignment.assign_kubelet, azurerm_role_assignment.image_pull]
}

resource "azurerm_kubernetes_cluster_node_pool" "gpu" {
  count                 = var.gpu.max == 0 ? 0 : 1
  name                  = "inference"
  kubernetes_cluster_id = azurerm_kubernetes_cluster.aks.id
  mode                  = "User"
  vm_size               = var.gpu.vm_size
  vnet_subnet_id        = var.network.nodes
  os_sku                = "Ubuntu"
  os_disk_size_gb       = 128
  gpu_driver            = "Install"
  auto_scaling_enabled  = true
  node_count            = 0
  min_count             = 0
  max_count             = var.gpu.max
  node_labels           = { workload = "inference" }
  node_taints           = ["nvidia.com/gpu=present:NoSchedule"]
  lifecycle {
    ignore_changes = [node_count]
  }
  tags = var.base.tags
}

resource "azurerm_role_assignment" "operators" {
  for_each             = toset(["Azure Kubernetes Service Cluster User Role", "Azure Kubernetes Service RBAC Cluster Admin"])
  scope                = azurerm_kubernetes_cluster.aks.id
  role_definition_name = each.key
  principal_id         = var.operator_group_id
  principal_type       = "Group"
}

resource "azurerm_role_assignment" "image_pull" {
  scope                = var.registry_id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.kubelet.principal_id
  principal_type       = "ServicePrincipal"
}
