output "registry_id" { value = azurerm_container_registry.images.id }
output "registry" { value = azurerm_container_registry.images.login_server }
output "vault_id" { value = azurerm_key_vault.runtime.id }
output "vault_name" { value = azurerm_key_vault.runtime.name }
output "postgres_host" { value = azurerm_postgresql_flexible_server.db.fqdn }
output "database" { value = azurerm_postgresql_flexible_server_database.documents.name }
