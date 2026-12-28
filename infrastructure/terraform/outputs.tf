output "resource_group" { value = azurerm_resource_group.platform.name }
output "cluster" { value = module.compute.cluster }
output "registry" { value = module.data.registry }
output "vault_name" { value = module.data.vault_name }
output "workload_client_id" { value = module.compute.client_id }
output "workload_principal_id" { value = module.compute.principal_id }
output "workload_subject" { value = module.compute.subject }
output "tenant_id" { value = local.base.tenant_id }
output "postgres_admin_group" { value = var.operator_group.name }
output "postgres_cidr" { value = module.network.spoke.postgres_cidr }
output "outbound_type" { value = module.network.spoke.outbound_type }
output "gpu_pool_count" { value = module.compute.gpu_pools }
output "postgres_env" {
  value = {
    PGHOST        = module.data.postgres_host
    PGPORT        = "5432"
    PGDATABASE    = module.data.database
    PGUSER        = module.compute.app_name
    PG_USE_ENTRA  = "true"
    PGSSLMODE     = "verify-full"
    PGSSLROOTCERT = "/etc/ssl/certs/ca-certificates.crt"
  }
}
