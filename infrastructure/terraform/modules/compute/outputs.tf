output "cluster" { value = azurerm_kubernetes_cluster.aks.name }
output "app_name" { value = azurerm_user_assigned_identity.app.name }
output "client_id" { value = azurerm_user_assigned_identity.app.client_id }
output "principal_id" { value = azurerm_user_assigned_identity.app.principal_id }
output "subject" { value = azurerm_federated_identity_credential.app.subject }
output "gpu_pools" { value = length(azurerm_kubernetes_cluster_node_pool.gpu) }
