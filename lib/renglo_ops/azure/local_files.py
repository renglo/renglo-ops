"""The three local-dev files, filled from an Azure deployment."""

from __future__ import annotations


def render_local_files(
    *,
    env_name: str,
    location: str,
    outputs: dict,
    customer_app_id: str = "",
    wl_npm: str = "",
) -> dict[str, str]:
    """Return env_config.py, run.sh, and .env.development."""
    storage = str(outputs.get("storageAccountName") or "")
    cosmos = str(outputs.get("cosmosEndpoint") or "")
    database = str(outputs.get("databaseName") or "")
    tenant_id = str(outputs.get("customerTenantId") or "")
    domain = str(outputs.get("customerTenantDomain") or "")
    identity = str(outputs.get("azureManagedIdentityClientId") or "")
    endpoint = str(outputs.get("aiEndpoint") or "")
    models = str(outputs.get("aiModels") or "")
    app_id = customer_app_id or ""
    package = wl_npm or "@arbitium/wl"
    env_config = "\n".join(
        [
            f"WL_NAME = '{env_name}'",
            "CLOUD = 'azure'",
            "",
            "FILES_BUCKET = 'data'",
            f"AZURE_STORAGE_ACCOUNT = '{storage}'",
            "",
            f"ENTRA_TENANT_ID = '{tenant_id}'",
            f"ENTRA_CLIENT_ID = '{app_id}'",
            "ENTRA_CLIENT_SECRET = ''",
            f"ENTRA_TENANT_DOMAIN = '{domain}'",
            "ENTRA_AUTHORITY = ''",
            "ENTRA_JWKS_URI = ''",
            "",
            f"AZURE_COSMOS_DATABASE_NAME = '{database}'",
            f"AZURE_COSMOS_ACCOUNT_ENDPOINT = '{cosmos}'",
            f"AZURE_CLIENT_ID = '{identity}'",
            "",
            f"AZURE_AI_ENDPOINT = '{endpoint}'",
            f"AZURE_AI_MODELS = '{models}'",
            f"AZURE_AI_LOCATION = '{location}'",
            "",
        ]
    )
    dotenv = "\n".join(
        [
            "VITE_API_URL='http://127.0.0.1:5001'",
            "VITE_WEBSOCKET_URL=''",
            "VITE_CLOUD=azure",
            "",
            "VITE_COGNITO_REGION=''",
            "VITE_COGNITO_USERPOOL_ID=''",
            "VITE_COGNITO_APP_CLIENT_ID=''",
            "",
            f"VITE_ENTRA_TENANT_ID={tenant_id}",
            f"VITE_ENTRA_CLIENT_ID={app_id}",
            "",
            "VITE_DEV_MODE=true",
            f"VITE_WL_PACKAGE='{package}'",
            "",
        ]
    )
    run_sh = "\n".join(
        [
            "#!/bin/sh",
            "export CLOUD=azure",
            f"export AZURE_AI_LOCATION={location}",
            'exec "$@"',
            "",
        ]
    )
    return {
        "env_config.py": env_config,
        "run.sh": run_sh,
        ".env.development": dotenv,
    }


def status_text(
    *,
    env_name: str,
    location: str,
    subscription_id: str,
    outputs: dict,
    console_url: str = "",
) -> str:
    host = str(outputs.get("functionAppHostName") or "")
    api = f"https://{host}/" if host else ""
    lines = [
        f"name: {env_name}",
        f"cloud: azure",
        f"subscription: {subscription_id}",
        f"location: {location}",
        f"resource group: {outputs.get('resourceGroupName') or ''}",
        f"storage: {outputs.get('storageAccountName') or ''}",
        f"cosmos: {outputs.get('cosmosEndpoint') or ''}",
        f"database: {outputs.get('databaseName') or ''}",
        f"function: {outputs.get('functionAppName') or ''}",
        f"api: {api}",
        f"console: {console_url}",
        f"customer tenant: {outputs.get('customerTenantId') or ''}",
        f"foundry: {outputs.get('aiEndpoint') or ''}",
        f"models: {outputs.get('aiModels') or ''}",
        "",
    ]
    return "\n".join(lines)
