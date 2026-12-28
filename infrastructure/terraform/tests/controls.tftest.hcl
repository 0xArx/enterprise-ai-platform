mock_provider "azurerm" {}

variables {
  base = {
    name           = "test-platform"
    location       = "eastus"
    resource_group = "simulated"
    tenant_id      = "11111111-1111-4111-8111-111111111111"
    tags           = {}
  }
  network = {
    id            = "/subscriptions/22222222-2222-4222-8222-222222222222/resourceGroups/simulated/providers/Microsoft.Network/virtualNetworks/spoke"
    endpoints     = "/subscriptions/22222222-2222-4222-8222-222222222222/resourceGroups/simulated/providers/Microsoft.Network/virtualNetworks/spoke/subnets/pe"
    postgres      = "/subscriptions/22222222-2222-4222-8222-222222222222/resourceGroups/simulated/providers/Microsoft.Network/virtualNetworks/spoke/subnets/db"
    nodes         = "/subscriptions/22222222-2222-4222-8222-222222222222/resourceGroups/simulated/providers/Microsoft.Network/virtualNetworks/spoke/subnets/aks"
    services      = "10.61.0.0/16"
    pods          = "10.62.0.0/16"
    outbound_type = "userDefinedRouting"
  }
}

run "private_services" {
  command = plan
  module {
    source = "./modules/data"
  }
  variables {
    environment    = "prod"
    operator_group = { id = "33333333-3333-4333-8333-333333333333", name = "simulated-operators" }
  }
  assert {
    condition = (
      !azurerm_key_vault.runtime.public_network_access_enabled &&
      azurerm_key_vault.runtime.purge_protection_enabled &&
      !azurerm_container_registry.images.public_network_access_enabled &&
      !azurerm_container_registry.images.admin_enabled &&
      length(azurerm_private_endpoint.target) == 2
    )
    error_message = "The private vault and registry cannot have public endpoints or local admin."
  }
  assert {
    condition = (
      !azurerm_postgresql_flexible_server.db.public_network_access_enabled &&
      !azurerm_postgresql_flexible_server.db.authentication[0].password_auth_enabled &&
      azurerm_postgresql_flexible_server.db.authentication[0].active_directory_auth_enabled &&
      azurerm_postgresql_flexible_server.db.high_availability[0].mode == "ZoneRedundant" &&
      azurerm_postgresql_flexible_server_configuration.parameters["azure.extensions"].value == "VECTOR"
    )
    error_message = "Production requires private Entra-only PostgreSQL with HA and pgvector support."
  }
}

run "aks_trust_boundaries" {
  command = plan
  module {
    source = "./modules/compute"
  }
  variables {
    operator_group_id = "33333333-3333-4333-8333-333333333333"
    registry_id       = "/subscriptions/22222222-2222-4222-8222-222222222222/resourceGroups/simulated/providers/Microsoft.ContainerRegistry/registries/images"
    vault_id          = "/subscriptions/22222222-2222-4222-8222-222222222222/resourceGroups/simulated/providers/Microsoft.KeyVault/vaults/runtime"
    nodes             = { min = 3, max = 5, vm_size = "Standard_D4s_v5" }
    gpu               = { max = 1, vm_size = "Standard_NC4as_T4_v3" }
    workload          = { namespace = "sample", service_account = "reader" }
  }
  assert {
    condition = (
      azurerm_kubernetes_cluster.aks.private_cluster_enabled &&
      azurerm_kubernetes_cluster.aks.local_account_disabled &&
      !azurerm_kubernetes_cluster.aks.run_command_enabled &&
      azurerm_kubernetes_cluster.aks.workload_identity_enabled &&
      azurerm_kubernetes_cluster.aks.network_profile[0].network_policy == "cilium" &&
      azurerm_federated_identity_credential.app.subject == "system:serviceaccount:sample:reader"
    )
    error_message = "Keep AKS private with Entra, policy enforcement and an exact workload subject."
  }
  assert {
    condition = (
      azurerm_kubernetes_cluster_node_pool.gpu[0].min_count == 0 &&
      contains(azurerm_kubernetes_cluster_node_pool.gpu[0].node_taints, "nvidia.com/gpu=present:NoSchedule")
    )
    error_message = "GPU nodes must scale to zero and repel generic compute."
  }
}
