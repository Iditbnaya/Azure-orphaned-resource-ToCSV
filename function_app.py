"""Azure Function: daily orphaned-resource scan to CSV in Blob Storage.

Timer-triggered function (midnight UTC) that scans all Azure subscriptions
for orphaned resources, builds a CSV report, and uploads it to Blob Storage.
Uses Managed Identity for all authentication.
"""

import logging

import azure.functions as func
from azure.identity import DefaultAzureCredential

from orphaned_scanner import build_csv_string, scan_orphaned_resources
from blob_writer import upload_csv_to_blob

app = func.FunctionApp()

logger = logging.getLogger(__name__)


@app.timer_trigger(
    schedule="0 0 0 * * *",
    arg_name="timer",
    run_on_startup=False,
)
async def orphaned_resources_timer(timer: func.TimerRequest) -> None:
    """Scan for orphaned Azure resources and upload CSV to Blob Storage."""
    if timer.past_due:
        logger.warning("Timer trigger is past due. Running anyway.")

    blob_name = "orphaned_resources.csv"

    logger.info("Starting orphaned resource scan")

    credential = DefaultAzureCredential()

    try:
        resources, sub_name_map = await scan_orphaned_resources(credential)

        if not resources:
            logger.info("No orphaned resources found. Skipping CSV upload.")
            return

        csv_content = build_csv_string(resources, sub_name_map)

        total_cost = sum(r.get("estimated_cost_usd") or 0.0 for r in resources)
        logger.info(
            "Found %d orphaned resources (total cost $%.2f). Uploading %s ...",
            len(resources),
            total_cost,
            blob_name,
        )

        blob_url = upload_csv_to_blob(credential, csv_content, blob_name)
        logger.info("Successfully uploaded report to %s", blob_url)

    except Exception:
        logger.exception("Orphaned resource scan failed.")
        raise
