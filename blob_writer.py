"""Upload CSV content to Azure Blob Storage using Managed Identity."""

import logging
import os

from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient, ContentSettings

logger = logging.getLogger(__name__)

CONTAINER_NAME = "orphaned-reports"


def upload_csv_to_blob(
    credential: DefaultAzureCredential,
    csv_content: str,
    blob_name: str,
) -> str:
    """Upload CSV string to Azure Blob Storage.

    Args:
        credential: DefaultAzureCredential instance.
        csv_content: The CSV file content as a string.
        blob_name: Name of the blob (e.g. orphaned_resources_2026-02-12.csv).

    Returns:
        The full blob URL.
    """
    account_name = os.environ.get("STORAGE_ACCOUNT_NAME")
    if not account_name:
        raise ValueError("STORAGE_ACCOUNT_NAME app setting is not set.")

    account_url = f"https://{account_name}.blob.core.windows.net"
    blob_service_client = BlobServiceClient(account_url, credential=credential)
    container_client = blob_service_client.get_container_client(CONTAINER_NAME)

    try:
        container_client.get_container_properties()
    except Exception:
        container_client.create_container()
        logger.info("Created blob container '%s'.", CONTAINER_NAME)

    blob_client = container_client.get_blob_client(blob_name)
    blob_client.upload_blob(
        csv_content.encode("utf-8"),
        overwrite=True,
        content_settings=ContentSettings(content_type="text/csv; charset=utf-8"),
    )

    blob_url = f"{account_url}/{CONTAINER_NAME}/{blob_name}"
    logger.info("Uploaded blob: %s", blob_url)
    return blob_url
