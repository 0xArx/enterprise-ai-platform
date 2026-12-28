# No Azure credentials. A provider mock supplies computed IDs. These tests
# exercise input guards and the real resource graph, not Azure API acceptance.
mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      tenant_id       = "11111111-1111-4111-8111-111111111111"
      subscription_id = "22222222-2222-4222-8222-222222222222"
    }
  }
  mock_data "azurerm_virtual_network" {
    defaults = {
      id = "/subscriptions/22222222-2222-4222-8222-222222222222/resourceGroups/simulated-hub/providers/Microsoft.Network/virtualNetworks/hub"
    }
  }
}

variables {
  operator_group = {
    id   = "33333333-3333-4333-8333-333333333333"
    name = "simulated-operators"
  }
  hub = { vnet_name = "hub", resource_group = "simulated-hub", firewall_ip = "10.100.0.4" }
}

run "environment_defaults" {
  command = plan
  assert {
    condition     = output.gpu_pool_count == 0 && output.outbound_type == "userDefinedRouting"
    error_message = "GPU cost must be opt-in and the hub must route via firewall."
  }
  assert {
    condition     = output.workload_subject == "system:serviceaccount:enterprise-ai:enterprise-ai" && output.postgres_env.PG_USE_ENTRA == "true" && output.postgres_env.PGSSLMODE == "verify-full"
    error_message = "Workload federation and PostgreSQL TLS contract must agree with the deployment."
  }
  assert {
    condition     = output.postgres_cidr == "10.${var.network_number}.17.0/24"
    error_message = "Database subnet changed. Review NetworkPolicy exceptions."
  }
}

run "enable_inference_pool" {
  command = plan
  variables {
    gpu = { max = 1 }
  }
  assert {
    condition     = output.gpu_pool_count == 1
    error_message = "Enabling inference must create one bounded, independently scaled pool."
  }
}

run "development_egress" {
  command = plan
  variables {
    environment = "dev"
    hub         = null
  }
  assert {
    condition     = output.outbound_type == "loadBalancer"
    error_message = "Dev without an enterprise hub should use standard outbound rules."
  }
}

run "reject_open_prod" {
  command = plan
  variables {
    environment = "prod"
    nodes       = { min = 3, max = 6 }
    hub         = null
  }
  expect_failures = [var.hub]
}

run "reject_invalid_pool_limits" {
  command = plan
  variables {
    nodes = { min = 3, max = 2 }
    gpu   = { max = 5 }
  }
  expect_failures = [var.nodes, var.gpu]
}
