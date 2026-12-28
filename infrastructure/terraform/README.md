# Azure landing zone for the document service

One Terraform root composes the network, data and compute modules. Each environment has its own input file and **must** have separate backend state. Kubernetes resources belong to Helm. Terraform never opens a connection to the cluster, handles application passwords or installs a model.

**Validation boundary.** The local tests exercise resource configuration against the AzureRM schema, Terraform's mock provider and an isolated PostgreSQL fixture. An Azure account, private runner, real Entra tokens and tenant-specific network policies are needed for live tests. No cloud deployment is claimed.

```mermaid
flowchart TB
    Ops["Approved Terraform operator"] -->|Azure Resource Manager| Cluster
    Ops -->|Entra auth and blob lease| State["External Azure Blob state"]
    CI["Protected GitHub environment<br/>private ephemeral runner"] -->|OIDC, AcrPush| ACR
    CI -->|Entra, namespace release| Cluster
    subgraph Spoke["Environment VNet"]
        subgraph Nodes["Node subnet · /20"]
            Cluster["Private AKS<br/>Azure CNI Overlay + Cilium"]
            CPU["API and workers<br/>KEDA and cluster autoscaler"]
            GPU["Optional tainted GPU pool<br/>vLLM + Azure Disk CSI"]
            Cluster --> CPU
            CPU -->|internal inference| GPU
        end
        subgraph Endpoints["Private endpoint subnet · /24"]
            ACR["Premium ACR"]
            KV["Application Key Vault"]
        end
        PG["Delegated PostgreSQL subnet · /24<br/>Flexible Server + pgvector"]
        Cluster -->|kubelet identity pulls| ACR
        CPU -->|workload identity via CSI| KV
        CPU -->|Entra token and TLS| PG
    end
    Nodes -->|prod default route| Hub["Peered firewall hub<br/>allowlisted egress"]
```

## How to inspect this without spending money

Run in `infrastructure/terraform`. Terraform 1.17.3 and AzureRM 5.16.0 were used to validate the configuration. Commit the lock file. Review provider changes before upgrading.

```bash
terraform fmt -check -recursive
terraform init -backend=false -lockfile=readonly
terraform validate
for stage in dev staging prod; do
  terraform test -var-file="environments/$stage/terraform.tfvars"
done
trivy config --severity HIGH,CRITICAL --exit-code 1 .
# Requires Docker, Bash and jq. Starts a disposable network-isolated pgvector container.
./tests/bootstrap.sh
```

The tests cover private registry and vault endpoints, passwordless PostgreSQL, high availability, the exact federated identity subject, private AKS, Cilium, GPU isolation, the firewall route and invalid node limits. The mock hub and GUIDs exist only in tests. These checks cannot detect regional quota, permissions, SKU retirement or network reachability.

## Topology and operating limits

| Environment | Node / service / pod networks | CPU range | AKS tier | PostgreSQL 16 | Egress |
| --- | --- | --- | --- | --- | --- |
| dev | 10.60 / 10.61 / 10.62 | 2–3 | Free | B2s, 32 GiB, 7 days of backups | Standard LB |
| staging | 10.70 / 10.71 / 10.72 | 2–4 | Standard | D2ds v5, 32 GiB, 7 days | Standard LB or hub |
| prod | 10.80 / 10.81 / 10.82 | 3–6 across zones | Standard | D2ds v5, 128 GiB, zone-redundant, 35 days | Existing firewall hub required |

Each entry above denotes a /16. Nodes occupy the first /20 of the VNet. Private endpoints use the next /24 and PostgreSQL uses the following /24. The Helm policy accepts the database subnet from `terraform output -raw postgres_cidr`. For other customers, change `network_number` **before provisioning** and check all three blocks for overlap with other spokes, hubs, VPNs and on-premises networks. Do not route pod and service ranges as VNet addresses.

The `network` module creates both sides of same-subscription VNet peering when supplied with a hub. Its route table forces **node** default traffic through the supplied virtual appliance. It does not configure the firewall, transit gateways, hub DNS forwarders or private runners. The operator must approve this hub change. Enable SNAT and forwarding, and permit the [documented AKS dependencies](https://learn.microsoft.com/en-us/azure/aks/outbound-rules-control-egress), Entra token exchange, DNS and approved observability destinations. Mirror third-party images and model weights behind the firewall before closing public egress. A private API endpoint alone does not restrict outbound connections.

The `data` module links dedicated private DNS zones to the spoke. PostgreSQL uses VNet delegation. Registry and vault use Private Link. AKS manages its own private zone. An operator outside the spoke needs routes plus DNS forwarding or appropriate private zone links for **every** private endpoint. Peering alone does not forward private DNS. When connecting multiple environments to a central resolver, avoid linking competing zones of the same name. Use a shared DNS design or isolate resolution by environment. Retain the normal database hostname for TLS verification.

The `compute` module has three identities with distinct permissions. The control plane manages networking in this VNet and can assign the kubelet identity. Kubelets only need `AcrPull` on this registry. The application identity has `Key Vault Secrets User` on the dedicated vault and a separate SQL role. The OIDC trust matches the issuer and exactly one Kubernetes namespace/service-account pair. The operator group is highly privileged with AKS admin and PostgreSQL bootstrap duties. Limit membership and activation. Do not use it as a CI or workload identity.

## Prepare a real environment

1. Obtain a budget approval, target subscription, approved prefix and region, tenant and an existing operator security group. Check quotas for regional Dsv5 nodes and surge capacity, PostgreSQL zone redundancy, IP ranges and any requested NVIDIA SKU. Register Microsoft.Network, Microsoft.Compute, Microsoft.Storage, Microsoft.ContainerService, Microsoft.ContainerRegistry, Microsoft.ManagedIdentity, Microsoft.KeyVault, Microsoft.PolicyInsights, Microsoft.DBforPostgreSQL and prerequisites in the target subscription. Confirm the tenant supports [PostgreSQL Entra authentication](https://learn.microsoft.com/en-us/azure/postgresql/security/security-manage-entra-users).
2. Have the platform owner prepare an independent private Azure Storage account and a blob container per environment. Require HTTPS, Entra data access, retention, blob versioning and recovery controls. Restrict each identity to its container with Storage Blob Data Contributor for lease acquisition and state changes. Protect state and plan files like credentials. Configure the runner network to reach the blob endpoint. The [azurerm backend](https://developer.hashicorp.com/terraform/language/backend/azurerm) uses a blob lease to prevent concurrent writers. Never disable locking to fix a stuck job. Confirm the original owner is gone before considering a forced unlock.
3. Use a plan identity with Azure Reader and access to the state container. A separate, approved provisioning identity needs resource group creation, scoped resource management, restricted role-assignment permissions, and permission to peer the existing hub. Do not give those grants to the GitHub release identity.
4. From a trusted terminal use Azure CLI sign-in with the expected tenant. The following example prepares a dev plan. Keep input values outside Git. Use a fresh directory for each backend cache.

```bash
# Supply STATE_ACCOUNT, STATE_CONTAINER, OPERATOR_GROUP_ID and OPERATOR_GROUP_NAME.
export ARM_SUBSCRIPTION_ID="$(az account show --query id -o tsv)"
export ARM_TENANT_ID="$(az account show --query tenantId -o tsv)"
export TF_VAR_operator_group="$(jq -cn --arg id "$OPERATOR_GROUP_ID" \
  --arg name "$OPERATOR_GROUP_NAME" '{id:$id,name:$name}')"
stage=dev
export TF_DATA_DIR="$PWD/.terraform/$stage"
# Required for prod and optional for staging or dev.
# export TF_VAR_hub="$(jq -cn --arg rg "$HUB_RG" --arg name "$HUB_VNET" --arg ip "$FIREWALL_IP" \
#   '{resource_group:$rg,vnet_name:$name,firewall_ip:$ip}')"
terraform init -reconfigure -lockfile=readonly \
  -backend-config="storage_account_name=$STATE_ACCOUNT" \
  -backend-config="container_name=$STATE_CONTAINER" \
  -backend-config="key=enterprise-ai/$stage.tfstate"
umask 077
terraform plan -lock-timeout=2m -var-file="environments/$stage/terraform.tfvars" -out="$stage.tfplan"
terraform show "$stage.tfplan"
```

After change review and explicit spending authorization, an operator can run `terraform apply "$stage.tfplan"` from the same trusted terminal. No workflow applies infrastructure. Refresh expired plans and review again. Use separate state storage grants for each stage. Once a root has been applied, never change its selected environment or backend key to perform an upgrade.

## Bootstrap identity and data

Use the initialized root on a host with private DNS, Azure CLI, psql, jq and trusted CA certificates. The group administrator runs the following after Azure reports readiness.

```bash
# PGSSLROOTCERT may point to a different system trust bundle on the operator host.
./bootstrap-postgres.sh
terraform output -json postgres_env
terraform output -raw workload_subject
```

The script retrieves a short-lived PostgreSQL token without printing it. The `postgres` database maps the application managed identity **principal ID** to a non-admin service role, verifies that mapping on repeat runs, and refuses an identity mismatch. The script installs `vector` in `documents` and grants the role schema usage and creation for the application's startup DDL. The app authenticates with the **client ID** supplied to its service account, verifies the server certificate and opens a new connection using an Entra token. For stricter separation, split migrations from startup and remove runtime CREATE after assigning table privileges. Test backup restores in isolation and run the identity mapping check after failover to a different server.

Give a designated secret operator time-bound vault write access. Supply separate high-entropy `api-token`, `redis-password` and `model-token` values through the private vault endpoint. Read protected files from outside the repository. Do not pass secret values in Helm flags, Terraform variables or workflow logs.

```bash
vault=$(terraform output -raw vault_name)
for key in api-token redis-password model-token; do
  az keyvault secret set --vault-name "$vault" --name "$key" \
    --file "${SECRET_DIR:?}/$key" --encoding utf-8 --output none
done
```

Use files without trailing newlines. CSI polls the vault every two minutes. Processes reading environment variables need a coordinated rollout after rotation. Update clients and Redis together. Keep unrelated secrets in separate vaults. Purge protection prevents immediate reuse of a deleted vault name for 90 days.

## Release and recovery

Create the `enterprise-ai` namespace beforehand and grant only the deployment principal permission to manage the chart's namespaced resources, including Helm history Secrets, NetworkPolicies, SecretProviderClasses, KEDA ScaledObjects and test pods. The operator controls namespace creation, CRDs and add-ons. Verify `terraform output -raw workload_subject` matches `system:serviceaccount:enterprise-ai:enterprise-ai`. The workload needs the correct client ID annotation and the workload identity pod label.

The two [GitHub workflows](../../.github/workflows) use separate identities and protected environments. Set required reviewers, prevent self-review, limit to protected main, and restrict a private **ephemeral** Linux x64 runner group named `azure-private` to these reviewed main workflows. Do not attach a persistent private-network runner to arbitrary fork or pull request jobs. The runner requires Azure CLI, kubelogin, jq, Docker, Helm 3, Trivy, a compatible kubectl and access to approved image, package and scan sources. If the repository or plan cannot enforce reviewer and runner restrictions, keep releases disabled and run reviewed commands in an isolated operator environment.

Create a distinct Entra federated credential for each environment. Use issuer `https://token.actions.githubusercontent.com`, audience `api://AzureADTokenExchange` and a subject such as `repo:OWNER/REPO:environment:deploy-dev`. Verify the subject actually issued for that repository, including any customized or immutable-ID subject format. See [GitHub deployment protection](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments). The AzureRM provider consumes OIDC directly during planning. The release job uses Azure Login.

| GitHub environment | Configuration variables and privileges |
| --- | --- |
| All | `ARM_SUBSCRIPTION_ID`, `ARM_TENANT_ID`, `ARM_CLIENT_ID` for the relevant plan or deploy identity |
| `plan-dev`, `plan-staging`, `plan-prod` | `STATE_ACCOUNT`, `STATE_CONTAINER`, `TF_OPERATOR_GROUP` JSON and optional `TF_HUB`, `TF_GPU` JSON matching the selected configuration. Prod requires the hub. Use Reader and scoped blob permissions only. |
| `deploy-dev`, `deploy-staging`, `deploy-prod` | `RESOURCE_GROUP`, `AKS_CLUSTER`, `ACR_LOGIN_SERVER`, `WORKLOAD_CLIENT_ID`, `VAULT_NAME`, `POSTGRES_CIDR`, `PGHOST`, `PGUSER`, `PGDATABASE` from Terraform outputs. Use `AcrPush` on this registry, AKS Cluster User and namespaced workload permissions. Set `AKS_RELEASE_ENABLED=true` only after the gate is configured. |

Manual **Azure infrastructure** dispatch runs the credential-free checks, then requests a plan for the selected environment. Only change counts go to the job summary. The release workflow builds the reviewed main commit, scans the image, pushes it to ACR, verifies the pushed digest and releases that digest with Helm. An atomic Helm upgrade rolls back if readiness fails. The subsequent Helm test is separate. If it fails, inspect `helm history enterprise-ai -n enterprise-ai` and dispatch **Release or roll back on AKS** with operation `rollback` and a known successful revision. Retain images for the full Helm history. A rollback cannot undo SQL migrations, volume writes or secret rotation. Practice restore and compatibility checks first.

### GPU and scaling

GPU nodes are absent unless explicitly requested. Set `TF_VAR_gpu='{"max":1}'` before planning to permit one NC4as_T4_v3 with a zero-node floor. Apply only after quota and spending approval. A pending pod requiring `nvidia.com/gpu` triggers the node scaler. The pool installs drivers and uses `workload=inference` plus `nvidia.com/gpu=present:NoSchedule`. Check for a [device plugin](https://learn.microsoft.com/en-us/azure/aks/gpu-cluster) before installing one. If absent, use an approved NVIDIA device plugin release with the same toleration and node selector. Verify the allocatable resource in `kubectl describe node` before enabling inference. Do not install a duplicate device plugin. Budget for the model, KV cache, runtime and cold-start downloads. The small T4 SKU cannot fit every model.

The default release uses CPU application nodes and KEDA. For a GPU release, review the chart's inference values and pin a compatible model and image. Use Azure Disk CSI storage classes such as `managed-csi-premium` for a model cache. A single read-write-once disk cannot safely serve independent writers on multiple nodes. Use separate caches per replica or a prepopulated read-only distribution mechanism. New PVCs, snapshots and retained disks affect billing even if the GPU scales down.

### First checks when a deployment fails

| Symptom | Investigate first |
| --- | --- |
| Plan cannot lock state | Check the container role, private DNS and stale writers. Inspect lease ownership before intervention. |
| Cluster API unreachable | Resolve the private FQDN from the runner, verify routes and confirm the Cluster User role. No public API or admin kubeconfig fallback is enabled. |
| ImagePullBackOff | Check the registry and data endpoint DNS, kubelet identity, AcrPull propagation and digest. |
| FailedMount | Check the vault private endpoint, the workload identity issuer and exact subject, registered client ID and vault role. |
| Database rejects login | Confirm private hostname, CA trust, tenant, non-admin principal mapping and PostgreSQL scope. Check grants separately from authentication. |
| Pending inference pod | Inspect taint toleration, device plugin, resource requests, PVC zone, GPU quota and autoscaler events. |

See the [cost model](COSTS.md) before changing node counts or enabling GPUs.

## Local verification and outstanding controls

On 2026-12-28, Terraform 1.17.3 initialized the locked AzureRM 5.16.0 provider with the backend disabled. Formatting and validation passed. All seven mocked plan tests passed against each of the three environment files. The isolated PostgreSQL test completed two bootstraps, rejected a mismatched principal, and wrote a 384-dimensional vector using the restricted application role. It replaces Entra functions with local fixtures. The cloud workflows passed actionlint 1.7.12.

Trivy 0.77.0 found zero high or critical configuration findings in each environment. The scan supplied the mock operator group and hub so the parser could evaluate all resources. Three lower-severity checks remain open per configuration.

| Check | Operational decision |
| --- | --- |
| AZU-0040, medium | Azure Monitor collection is not configured. Before regulated use, attach the customer's approved private monitoring workspace and collection rules, choose log retention and budget ingestion. Application metrics alone do not capture cluster audit logs. |
| AZU-0021, medium | The [Flexible Server parameter catalog](https://learn.microsoft.com/en-us/azure/postgresql/parameters/concepts-parameters) does not list `connection_throttling`. Check the selected server version before adding an unsupported parameter. Bound application concurrency, monitor failed connections and confirm tenant limits. |
| AZU-0067, low | No customer-managed disk encryption set. Establish key ownership, rotation and recovery permissions before enabling it for a customer requiring customer-managed keys. |

An Azure-backed plan, actual resource creation, tenant policy validation, OIDC login, Key Vault rotation, GPU scheduling, live failover and a real AKS release still require cloud validation.
