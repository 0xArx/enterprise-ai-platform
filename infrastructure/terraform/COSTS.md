# Azure operating cost estimate

USD retail planning estimate for **East US** queried on 2026-12-28. Assumes 730 hours, Linux pay-as-you-go, minimum CPU node count and no GPUs. Prices vary by region and agreement. The production estimate is incremental to an existing enterprise hub.

| Meter and assumption | dev | staging | prod |
| --- | ---: | ---: | ---: |
| D4s v5 at $0.192/hour, 2 / 2 / 3 nodes | 280.32 | 280.32 | 420.48 |
| 128 GiB P10 LRS OS disk allowance per node at $19.71 | 39.42 | 39.42 | 59.13 |
| AKS Free or Standard SLA at $0.10/hour | 0.00 | 73.00 | 73.00 |
| Premium ACR at $1.6666/day for Private Link | 50.69 | 50.69 | 50.69 |
| Three private endpoint allowances at $0.01/hour | 21.90 | 21.90 | 21.90 |
| Four private DNS zones at $0.50/month | 2.00 | 2.00 | 2.00 |
| Standard LB and IPv4 allowance at $0.030/hour, or existing hub | 21.90 | 21.90 | 0.00 |
| PostgreSQL B2s at $0.068/hour or 2-vCore Ddsv5 at $0.178/hour per server | 49.64 | 129.94 | 259.88 |
| PostgreSQL storage at $0.115/GiB, 32 / 32 / 128 × 2 | 3.68 | 3.68 | 29.44 |
| **Estimated baseline per month** | **469.55** | **622.85** | **916.52** |

The database standby doubles the modeled compute and storage in prod. The endpoint and OS disk lines are allowances. Confirm which managed control plane endpoint and disk meters apply on the actual invoice. These are three independent environments. Running all three would total approximately **$2,009/month** before variable expenses.

- Each additional always-on D4s v5 and disk adds about **$160/month**. Maximum steady CPU capacity adds one node in dev, two in staging and three in prod. An upgrade can temporarily surge above the cap.
- One NC4as_T4_v3 costs **$0.526/hour** for compute. At 730 hours that is **$383.98** or about **$404** with the disk allowance. A 40-hour evaluation incurs about $21 in compute plus storage, download and startup time. An inference deployment requesting a GPU at all times prevents a zero-node floor from saving money.
- Excludes firewall, hub, VPN, peering traffic, private runners, extra ingress, model cache and other PVCs, snapshot retention, excess backup storage, database growth, state storage, vault and DNS transactions, logging, traffic processing, egress, support, taxes and any remote model subscription. Evaluate those separately before approval. The production figure can materially understate the total for a greenfield network.
- Set Azure Cost Management budget alerts against the resource group and AKS node resource group. Include tagged shared resources when allocating cost. Budgets send notifications and do not stop spending. For a demonstration, prefer local Kind and CPU inference until a GPU workload is scheduled.

## Recheck rates

The [Microsoft Retail Prices API](https://learn.microsoft.com/rest/api/cost-management/retail-prices/azure-retail-prices) returns [public USD rates](https://prices.azure.com/api/retail/prices). Select Consumption, exclude Windows, spot and low-priority SKUs, and check units before multiplying. For example, inspect the GPU quote without Azure credentials.

```bash
curl -fsSG 'https://prices.azure.com/api/retail/prices' \
  --data-urlencode "\$filter=armRegionName eq 'eastus' and priceType eq 'Consumption' and armSkuName eq 'Standard_NC4as_T4_v3'" \
  | jq '.Items[] | select((.productName + .meterName | test("Windows|Spot|Low Priority")) | not)
        | {armSkuName, productName, meterName, unitOfMeasure, retailPrice, currencyCode}'
```

Use `Standard_D4s_v5` for CPU. For the database, query `serviceName eq 'Azure Database for PostgreSQL'` and select the rate for the whole 2-vCore SKU. The amount already includes both cores. Private Link, Standard Load Balancer and DNS use global meters, so remove the region filter for them.
