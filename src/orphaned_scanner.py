"""Orphaned Azure resource scanner -- core logic.

Scans all Azure subscriptions for orphaned resources via Resource Graph
and looks up their current-month cost via Cost Management API.
Only resources with cost > 0 are included in the results.
"""

import asyncio
import csv
import io
import logging
from datetime import datetime, timezone
from typing import Any

import aiohttp
from azure.identity import DefaultAzureCredential

logger = logging.getLogger(__name__)

# Cost period is always the current month (1st of month to today)
AZURE_COST_MANAGEMENT_API_VERSION = "2023-11-01"
RESOURCE_GRAPH_API_VERSION = "2022-10-01"
SUBSCRIPTIONS_API_VERSION = "2022-12-01"

# Concurrency / retry settings
MAX_CONCURRENT_COST_LOOKUPS = 10
MAX_RETRIES = 3
RETRY_BACKOFF_BASE = 2  # seconds
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=60)

# ── Resource Graph Queries ──────────────────────────────────────────────

QUERIES = {
    "Unattached Disk": """
Resources
| where type =~ 'microsoft.compute/disks'
| where managedBy == '' or isnull(managedBy)
| where not(name endswith '-ASRReplica' or name startswith 'ms-asr-')
| project id, name, type, location, resourceGroup,
    subscriptionId, sku = tostring(sku.name),
    diskSizeGb = tostring(properties.diskSizeGB),
    timeCreated = tostring(properties.timeCreated)
""",
    "Orphaned Public IP": """
Resources
| where type =~ 'microsoft.network/publicipaddresses'
| where isnull(properties.ipConfiguration.id) or properties.ipConfiguration.id == ''
| where isnull(properties.natGateway.id) or properties.natGateway.id == ''
| project id, name, type, location, resourceGroup,
    subscriptionId,
    allocationMethod = tostring(properties.publicIPAllocationMethod)
""",
    "Empty App Service Plan": """
Resources
| where type =~ 'microsoft.web/serverfarms'
| where properties.numberOfSites == 0
| project id, name, type, location, resourceGroup,
    subscriptionId,
    sku = tostring(sku.name),
    tier = tostring(sku.tier)
""",
    "Orphaned SQL Elastic Pool": """
Resources
| where type =~ 'microsoft.sql/servers/elasticpools'
| project id, name, type, location, resourceGroup,
    subscriptionId,
    sku = tostring(sku.name),
    tier = tostring(sku.tier),
    dtu = tostring(properties.dtu),
    serverName = tostring(split(id, '/')[8])
""",
    "Orphaned Application Gateway": """
Resources
| where type =~ 'microsoft.network/applicationgateways'
| where isnull(properties.backendAddressPools) or array_length(properties.backendAddressPools) == 0
    or properties.backendAddressPools == '[]'
| project id, name, type, location, resourceGroup,
    subscriptionId,
    sku = tostring(sku.name),
    tier = tostring(sku.tier)
""",
    "Orphaned NAT Gateway": """
Resources
| where type =~ 'microsoft.network/natgateways'
| where isnull(properties.subnets) or array_length(properties.subnets) == 0
| project id, name, type, location, resourceGroup,
    subscriptionId
""",
    "Orphaned Load Balancer": """
Resources
| where type =~ 'microsoft.network/loadbalancers'
| where properties.backendAddressPools == '[]' or isnull(properties.backendAddressPools)
    or array_length(properties.backendAddressPools) == 0
| project id, name, type, location, resourceGroup,
    subscriptionId,
    sku = tostring(sku.name)
""",
    "Orphaned Private DNS Zone": """
Resources
| where type =~ 'microsoft.network/privatednszones'
| where isnull(properties.numberOfVirtualNetworkLinks) or properties.numberOfVirtualNetworkLinks == 0
| project id, name, type, location, resourceGroup,
    subscriptionId
""",
    "Orphaned Private Endpoint": """
Resources
| where type =~ 'microsoft.network/privateendpoints'
| where isnull(properties.privateLinkServiceConnections) or array_length(properties.privateLinkServiceConnections) == 0
    or properties.privateLinkServiceConnections[0].properties.privateLinkServiceConnectionState.status != 'Approved'
| project id, name, type, location, resourceGroup,
    subscriptionId
""",
    "Orphaned Virtual Network Gateway": """
Resources
| where type =~ 'microsoft.network/virtualnetworkgateways'
| where isnull(properties.ipConfigurations) or array_length(properties.ipConfigurations) == 0
| project id, name, type, location, resourceGroup,
    subscriptionId,
    sku = tostring(properties.sku.name),
    gatewayType = tostring(properties.gatewayType)
""",
    "Orphaned DDoS Protection Plan": """
Resources
| where type =~ 'microsoft.network/ddosprotectionplans'
| where isnull(properties.virtualNetworks) or array_length(properties.virtualNetworks) == 0
| project id, name, type, location, resourceGroup,
    subscriptionId
""",
}

CSV_COLUMNS = [
    "Subscription ID",
    "Subscription Name",
    "Resource Type",
    "Resource ID",
    "Resource Name",
    "Cost",
]


# ── Helper functions ────────────────────────────────────────────────────


def get_token(credential: DefaultAzureCredential) -> str:
    """Acquire a bearer token for Azure management plane."""
    token = credential.get_token("https://management.azure.com/.default")
    return token.token


async def _request_with_retry(
    session: aiohttp.ClientSession,
    method: str,
    url: str,
    headers: dict[str, str],
    json_body: dict[str, Any] | None = None,
) -> aiohttp.ClientResponse:
    """Execute an HTTP request with retry on 429 / 5xx / timeout."""
    for attempt in range(MAX_RETRIES):
        try:
            resp = await session.request(method, url, headers=headers, json=json_body)
            if resp.status == 429 or resp.status >= 500:
                retry_after = int(
                    resp.headers.get("Retry-After", RETRY_BACKOFF_BASE ** (attempt + 1))
                )
                logger.debug(
                    "HTTP %s from %s – retrying in %ss", resp.status, url, retry_after
                )
                await asyncio.sleep(retry_after)
                continue
            return resp
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            if attempt == MAX_RETRIES - 1:
                raise
            wait = RETRY_BACKOFF_BASE ** (attempt + 1)
            logger.debug(
                "Request error (%s) – retrying in %ss: %s",
                type(exc).__name__,
                wait,
                exc,
            )
            await asyncio.sleep(wait)
    return resp  # type: ignore[possibly-undefined]


async def get_subscriptions(
    session: aiohttp.ClientSession, headers: dict[str, str]
) -> list[dict[str, str]]:
    """Return all enabled Azure subscriptions."""
    url = f"https://management.azure.com/subscriptions?api-version={SUBSCRIPTIONS_API_VERSION}"
    resp = await _request_with_retry(session, "GET", url, headers)
    resp.raise_for_status()
    data = await resp.json()
    return [
        {"id": s["subscriptionId"], "name": s.get("displayName", s["subscriptionId"])}
        for s in data.get("value", [])
        if s.get("state") == "Enabled"
    ]


async def execute_resource_graph_query(
    session: aiohttp.ClientSession,
    headers: dict[str, str],
    query: str,
    subscription_ids: list[str],
) -> list[dict[str, Any]]:
    """Run a KQL query against Azure Resource Graph with pagination."""
    url = (
        "https://management.azure.com/providers/Microsoft.ResourceGraph/resources"
        f"?api-version={RESOURCE_GRAPH_API_VERSION}"
    )
    all_rows: list[dict[str, Any]] = []
    skip_token: str | None = None

    while True:
        body: dict[str, Any] = {"query": query, "subscriptions": subscription_ids}
        if skip_token:
            body["options"] = {"$skipToken": skip_token}

        resp = await _request_with_retry(session, "POST", url, headers, body)
        if resp.status != 200:
            text = await resp.text()
            logger.warning("Resource Graph query failed (%s): %s", resp.status, text)
            break
        result = await resp.json()
        all_rows.extend(result.get("data", []))

        skip_token = result.get("$skipToken")
        if not skip_token:
            break

    return all_rows


async def get_resource_cost(
    session: aiohttp.ClientSession,
    headers: dict[str, str],
    semaphore: asyncio.Semaphore,
    subscription_id: str,
    resource_id: str,
) -> float | None:
    """Query Cost Management for a single resource's current-month cost (throttled)."""
    now = datetime.now(timezone.utc)
    start_date = now.replace(day=1)

    url = (
        f"https://management.azure.com/subscriptions/{subscription_id}"
        f"/providers/Microsoft.CostManagement/query"
        f"?api-version={AZURE_COST_MANAGEMENT_API_VERSION}"
    )
    body = {
        "type": "ActualCost",
        "timeframe": "Custom",
        "timePeriod": {
            "from": start_date.strftime("%Y-%m-%dT00:00:00Z"),
            "to": now.strftime("%Y-%m-%dT23:59:59Z"),
        },
        "dataset": {
            "granularity": "None",
            "aggregation": {"totalCost": {"name": "Cost", "function": "Sum"}},
            "filter": {
                "dimensions": {
                    "name": "ResourceId",
                    "operator": "In",
                    "values": [resource_id],
                }
            },
        },
    }

    async with semaphore:
        try:
            resp = await _request_with_retry(session, "POST", url, headers, body)
            if resp.status == 200:
                data = await resp.json()
                rows = data.get("properties", {}).get("rows", [])
                return float(rows[0][0]) if rows else 0.0
            logger.debug("Cost query failed for %s: HTTP %s", resource_id, resp.status)
            return None
        except Exception as exc:
            logger.debug("Cost query error for %s: %s", resource_id, exc)
            return None


# ── Public API ──────────────────────────────────────────────────────────


async def scan_orphaned_resources(
    credential: DefaultAzureCredential,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Scan all subscriptions for orphaned resources and look up costs.

    Returns:
        (resources_list, subscription_name_map)
    """
    token = get_token(credential)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    async with aiohttp.ClientSession(timeout=REQUEST_TIMEOUT) as session:
        subscriptions = await get_subscriptions(session, headers)
        if not subscriptions:
            logger.warning("No enabled Azure subscriptions found.")
            return [], {}

        subscription_ids = [s["id"] for s in subscriptions]
        sub_name_map = {s["id"]: s["name"] for s in subscriptions}

        logger.info(
            "Found %d subscription(s). Scanning for orphaned resources...",
            len(subscriptions),
        )

        all_orphaned: list[dict[str, Any]] = []
        for label, query in QUERIES.items():
            resources = await execute_resource_graph_query(
                session, headers, query, subscription_ids
            )
            for r in resources:
                r["orphan_type"] = label
            all_orphaned.extend(resources)
            if resources:
                logger.info("  %s: %d found", label, len(resources))

        if not all_orphaned:
            logger.info("No orphaned resources found.")
            return [], sub_name_map

        logger.info(
            "Total orphaned resources: %d. Looking up current-month costs...",
            len(all_orphaned),
        )

        semaphore = asyncio.Semaphore(MAX_CONCURRENT_COST_LOOKUPS)

        async def lookup_cost(resource: dict[str, Any]) -> None:
            sub_id = resource.get("subscriptionId", "")
            resource_id = resource.get("id", "")
            if sub_id and resource_id:
                cost = await get_resource_cost(
                    session, headers, semaphore, sub_id, resource_id
                )
                resource["estimated_cost_usd"] = cost

        await asyncio.gather(*(lookup_cost(r) for r in all_orphaned))

    # Only include resources with cost > 0
    all_orphaned = [r for r in all_orphaned if (r.get("estimated_cost_usd") or 0) > 0]
    logger.info("Resources with cost > 0: %d", len(all_orphaned))

    return all_orphaned, sub_name_map


def build_csv_string(
    resources: list[dict[str, Any]],
    sub_name_map: dict[str, str],
) -> str:
    """Build CSV content as a string from orphaned resource data."""
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=CSV_COLUMNS)
    writer.writeheader()
    for r in resources:
        sub_id = r.get("subscriptionId", "")
        cost = r.get("estimated_cost_usd")
        writer.writerow(
            {
                "Subscription ID": sub_id,
                "Subscription Name": sub_name_map.get(sub_id, sub_id),
                "Resource Type": r.get("orphan_type", ""),
                "Resource ID": r.get("id", ""),
                "Resource Name": r.get("name", ""),
                "Cost": f"{cost:.2f}" if cost is not None else "",
            }
        )
    return output.getvalue()
