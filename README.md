# Orphaned Azure Resources to CSV

Scans all Azure subscriptions for orphaned (unused) resources, looks up their current-month cost via the Cost Management API, and exports the results to a CSV file. Only resources with cost > 0 are included.

## Orphaned Resource Types Detected

| # | Resource Type | Orphaned When |
|---|---|---|
| 1 | Managed Disks | Not attached to any VM |
| 2 | Public IPs | No IP configuration or NAT gateway |
| 3 | App Service Plans | Zero hosted sites |
| 4 | SQL Elastic Pools | No databases |
| 5 | Application Gateways | No backend address pools |
| 6 | NAT Gateways | Not associated with any subnet |
| 7 | Load Balancers | No backend address pools |
| 8 | Private DNS Zones | No virtual network links |
| 9 | Private Endpoints | No connections or connection not approved |
| 10 | Virtual Network Gateways | No IP configurations |
| 11 | DDoS Protection Plans | No virtual networks associated |

## CSV Output

A single file named `orphaned_resources.csv` with the following columns:

| Column | Description |
|---|---|
| Subscription ID | Azure subscription GUID |
| Subscription Name | Display name of the subscription |
| Resource Type | Type of orphaned resource (e.g. "Unattached Disk") |
| Resource ID | Full ARM resource ID |
| Resource Name | Name of the resource |
| Cost | Current-month cost in USD (only resources with cost > 0) |

---

## Standalone Script

Run the scan locally from the command line.

### Prerequisites

```bash
pip install azure-identity aiohttp
```

You must be authenticated to Azure (e.g. `az login`).

### Usage

```bash
# Output CSV to current directory
python export_orphaned_to_csv.py

# Output CSV to a specific directory
python export_orphaned_to_csv.py --output-dir c:\output
```

---

## Azure Function (Daily Automated Run)

A timer-triggered Azure Function that runs daily at midnight UTC, scans all subscriptions, and uploads the CSV to Azure Blob Storage. Located in the `OrphanedToCsvFunction/` directory.

### Project Structure

```
OrphanedToCsvFunction/
  function_app.py          # Timer trigger entry point (midnight UTC)
  orphaned_scanner.py      # Core scanning logic (Resource Graph + Cost Management)
  blob_writer.py           # Blob upload via Managed Identity
  requirements.txt         # Python dependencies
  host.json                # Function runtime config (10-min timeout)
  local.settings.json      # App settings (set STORAGE_ACCOUNT_NAME)
  .funcignore              # Deployment exclusions
```

### Authentication

The Function App uses **system-assigned Managed Identity** for all authentication -- no secrets or connection strings required.

### Required RBAC Roles

Assign these roles to the Function App's managed identity:

| Role | Scope | Purpose |
|---|---|---|
| Reader | Management Group or each subscription | List subscriptions and query Resource Graph |
| Cost Management Reader | Management Group or each subscription | Query Cost Management API |
| Storage Blob Data Contributor | Target storage account | Create container and upload CSV blobs |

### Assigning Roles (Azure CLI)

```bash
# Get the managed identity principal ID
PRINCIPAL_ID=$(az functionapp identity show \
  --name <function-app-name> \
  --resource-group <resource-group> \
  --query principalId -o tsv)

# Reader on management group (covers all subscriptions)
az role assignment create \
  --assignee "$PRINCIPAL_ID" \
  --role "Reader" \
  --scope "/providers/Microsoft.Management/managementGroups/<mg-id>"

# Cost Management Reader
az role assignment create \
  --assignee "$PRINCIPAL_ID" \
  --role "Cost Management Reader" \
  --scope "/providers/Microsoft.Management/managementGroups/<mg-id>"

# Storage Blob Data Contributor on the storage account
az role assignment create \
  --assignee "$PRINCIPAL_ID" \
  --role "Storage Blob Data Contributor" \
  --scope "/subscriptions/<sub-id>/resourceGroups/<rg>/providers/Microsoft.Storage/storageAccounts/<account>"
```

### App Settings

| Setting | Value | Description |
|---|---|---|
| `FUNCTIONS_WORKER_RUNTIME` | `python` | Required by Azure Functions |
| `STORAGE_ACCOUNT_NAME` | Your storage account name | Target for CSV upload (just the name, not the full URL) |

### Deployment

```bash
cd OrphanedToCsvFunction
func azure functionapp publish <your-function-app-name>
```

### Output

The CSV is uploaded daily to:

```
https://<storage-account>.blob.core.windows.net/orphaned-reports/orphaned_resources.csv
```

The file is overwritten each day with the latest scan results.

### Timeout Considerations

- `host.json` sets `functionTimeout` to 10 minutes (Consumption plan maximum).
- Cost lookups run concurrently (10 parallel) with retry and exponential backoff.
- Resource Graph queries use pagination for large result sets (>1000 resources).
- If you have many subscriptions and the scan exceeds 10 minutes, consider using a Premium plan (30-minute timeout).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup, coding standards, and how to add new resource types.

## License

This project is licensed under the MIT License. See [LICENSE.md](LICENSE.md) for details.
