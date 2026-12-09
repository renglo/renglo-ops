"""Create the customer app registration inside an Entra External ID tenant.

The subscription deployment creates the tenant. This script runs as the same
user, who is an administrator of that new tenant, and registers the console
and the Graph client there. A workforce-tenant deployment cannot do that.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

GRAPH = "https://graph.microsoft.com/v1.0"
GRAPH_APP_ID = "00000003-0000-0000-c000-000000000000"
USER_READ_WRITE_ALL = "741f803b-c850-494e-b5df-cde7c675a1ca"
SCOPE_VALUE = "access_as_user"
REDIRECTS = [
    "http://127.0.0.1:5174/callback",
    "http://localhost:5174/callback",
    "http://127.0.0.1:5174/login",
    "http://localhost:5174/login",
]
CLAIM_NAMES = ("preferred_username", "email", "given_name", "family_name")


def authority_from_openid(metadata: dict) -> str:
    """Base URL whose /v2.0 path is the token issuer."""
    issuer = str(metadata.get("issuer") or "").strip().rstrip("/")
    if issuer.endswith("/v2.0"):
        return issuer[: -len("/v2.0")]
    return issuer


def _claim_list():
    return [{"name": name, "essential": False} for name in CLAIM_NAMES]


def graph_token(az: str, tenant_id: str) -> str:
    last = "The customer directory did not accept a Microsoft Graph token."
    for _attempt in range(8):
        completed = subprocess.run(
            [
                az,
                "account",
                "get-access-token",
                "--tenant",
                tenant_id,
                "--resource",
                "https://graph.microsoft.com",
                "--query",
                "accessToken",
                "-o",
                "tsv",
            ],
            capture_output=True,
            text=True,
        )
        token = completed.stdout.strip()
        if completed.returncode == 0 and token:
            return token
        last = (completed.stderr or completed.stdout or last).strip()
        time.sleep(15)
    raise SystemExit(last)


def graph(token: str, method: str, path: str, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        GRAPH + path,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=40) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(detail) if detail else {}
        except json.JSONDecodeError:
            payload = {"error": {"message": detail or exc.reason}}
        return exc.code, payload


def _error_message(payload) -> str:
    if isinstance(payload, dict):
        error = payload.get("error") or {}
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])
    return str(payload)


def _must(token: str, method: str, path: str, body=None):
    status, payload = graph(token, method, path, body)
    if status >= 400:
        raise SystemExit(f"Graph {method} {path} failed ({status}): {_error_message(payload)}")
    return payload


def find_application(token: str, display_name: str):
    query = urllib.parse.urlencode({
        "$filter": f"displayName eq '{display_name}'",
        "$select": "id,appId,displayName",
    })
    payload = _must(token, "GET", f"/applications?{query}")
    values = payload.get("value") or []
    return values[0] if values else None


def ensure_application(token: str, display_name: str, env_name: str):
    existing = find_application(token, display_name) or find_application(token, f"Renglo {env_name}")
    if existing:
        if existing.get("displayName") != display_name:
            _must(token, "PATCH", f"/applications/{existing['id']}", {"displayName": display_name})
            existing["displayName"] = display_name
        return existing
    created = _must(token, "POST", "/applications", {
        "displayName": display_name,
        "signInAudience": "AzureADMyOrg",
        "description": f"Customer sign-in for {env_name}. Users of other environments are not in this directory.",
        "tags": ["renglo", env_name],
        "spa": {"redirectUris": REDIRECTS},
    })
    return {"id": created["id"], "appId": created["appId"], "displayName": display_name}


def merged_redirects(token: str, object_id: str) -> list[str]:
    """Keep URIs already on the app, including the hosted console from ../cnsl/publish.sh."""
    saved = _must(token, "GET", f"/applications/{object_id}?$select=spa")
    current: list[str] = []
    for item in (saved.get("spa") or {}).get("redirectUris") or []:
        uri = str(item).strip()
        if uri and uri not in current:
            current.append(uri)
    for uri in REDIRECTS:
        if uri not in current:
            current.append(uri)
    return current


def configure_application(token: str, application: dict):
    client_id = application["appId"]
    object_id = application["id"]
    scope_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"api://{client_id}/{SCOPE_VALUE}"))
    _must(token, "PATCH", f"/applications/{object_id}", {
        "spa": {"redirectUris": merged_redirects(token, object_id)},
        "identifierUris": [f"api://{client_id}"],
        "optionalClaims": {"idToken": _claim_list(), "accessToken": _claim_list()},
        "requiredResourceAccess": [{
            "resourceAppId": GRAPH_APP_ID,
            "resourceAccess": [{"id": USER_READ_WRITE_ALL, "type": "Role"}],
        }],
        "api": {
            "requestedAccessTokenVersion": 2,
            "oauth2PermissionScopes": [{
                "adminConsentDescription": "Allow the Renglo console to call the Renglo API as the signed-in customer.",
                "adminConsentDisplayName": "Access Renglo API",
                "id": scope_id,
                "isEnabled": True,
                "type": "User",
                "userConsentDescription": "Allow Renglo to call its API as you.",
                "userConsentDisplayName": "Access Renglo API",
                "value": SCOPE_VALUE,
            }],
        },
    })
    saved = _must(token, "GET", f"/applications/{object_id}?$select=api")
    api = saved.get("api") or {}
    scopes = api.get("oauth2PermissionScopes") or []
    for scope in scopes:
        if scope.get("value") == SCOPE_VALUE:
            scope_id = scope["id"]
    preauth = []
    found = False
    for entry in api.get("preAuthorizedApplications") or []:
        item = {
            "appId": entry.get("appId"),
            "delegatedPermissionIds": list(entry.get("delegatedPermissionIds") or []),
        }
        if item["appId"] == client_id:
            found = True
            if scope_id not in item["delegatedPermissionIds"]:
                item["delegatedPermissionIds"].append(scope_id)
        preauth.append(item)
    if not found:
        preauth.append({"appId": client_id, "delegatedPermissionIds": [scope_id]})
    _must(token, "PATCH", f"/applications/{object_id}", {
        "api": {
            "requestedAccessTokenVersion": 2,
            "oauth2PermissionScopes": scopes,
            "preAuthorizedApplications": preauth,
        }
    })
    return client_id


def secrets_path() -> Path:
    """Key ids already shown to an operator. Kept beside the workspace, not in this package."""
    import os

    raw = os.environ.get("RENGLO_CUSTOMER_SECRETS", "").strip()
    if raw:
        return Path(raw)
    return Path.cwd() / ".renglo" / "customer-secrets"


def _shown_secret_ids() -> set[str]:
    path = secrets_path()
    if not path.is_file():
        return set()
    return {line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}


def remember_secret(key_id: str) -> None:
    if not key_id:
        return
    path = secrets_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    shown = _shown_secret_ids()
    shown.add(key_id)
    path.write_text("\n".join(sorted(shown)) + "\n", encoding="utf-8")


def ensure_secret(token: str, object_id: str) -> tuple[str, str]:
    """Return (secret, key id). A secret that was never printed is replaced."""
    current = _must(token, "GET", f"/applications/{object_id}?$select=passwordCredentials")
    shown = _shown_secret_ids()
    named = [
        credential
        for credential in current.get("passwordCredentials") or []
        if credential.get("displayName") == "renglo-api"
    ]
    if any(credential.get("keyId") in shown for credential in named):
        return "", ""
    for credential in named:
        key_id = credential.get("keyId")
        if key_id:
            _must(token, "POST", f"/applications/{object_id}/removePassword", {"keyId": key_id})
    added = _must(token, "POST", f"/applications/{object_id}/addPassword", {
        "passwordCredential": {"displayName": "renglo-api"}
    })
    return str(added.get("secretText") or ""), str(added.get("keyId") or "")


def ensure_service_principal(token: str, client_id: str) -> str:
    query = urllib.parse.urlencode({"$filter": f"appId eq '{client_id}'", "$select": "id"})
    found = _must(token, "GET", f"/servicePrincipals?{query}")
    values = found.get("value") or []
    if values:
        return values[0]["id"]
    created = _must(token, "POST", "/servicePrincipals", {"appId": client_id})
    return created["id"]


def grant_graph(token: str, principal_id: str) -> bool:
    query = urllib.parse.urlencode({"$filter": f"appId eq '{GRAPH_APP_ID}'", "$select": "id"})
    found = _must(token, "GET", f"/servicePrincipals?{query}")
    values = found.get("value") or []
    if not values:
        return False
    status, payload = graph(token, "POST", f"/servicePrincipals/{principal_id}/appRoleAssignments", {
        "principalId": principal_id,
        "resourceId": values[0]["id"],
        "appRoleId": USER_READ_WRITE_ALL,
    })
    if status < 400:
        return True
    return "already exist" in _error_message(payload).lower()


def ensure_sign_up(token: str, env_name: str, client_id: str) -> str:
    """Email-and-password sign-up attached to this environment's app."""
    display_name = f"renglo-{env_name}"
    status, listed = graph(token, "GET", "/identity/authenticationEventsFlows")
    if status >= 400:
        return _error_message(listed)
    flow_id = ""
    for flow in listed.get("value") or []:
        if flow.get("displayName") == display_name:
            flow_id = flow["id"]
            break
    if not flow_id:
        status, payload = graph(token, "POST", "/identity/authenticationEventsFlows", {
            "@odata.type": "#microsoft.graph.externalUsersSelfServiceSignUpEventsFlow",
            "displayName": display_name,
            "description": f"Sign up and sign in for {env_name}.",
            "onInteractiveAuthFlowStart": {
                "@odata.type": "#microsoft.graph.onInteractiveAuthFlowStartExternalUsersSelfServiceSignUp",
                "isSignUpAllowed": True,
            },
            "onAuthenticationMethodLoadStart": {
                "@odata.type": "#microsoft.graph.onAuthenticationMethodLoadStartExternalUsersSelfServiceSignUp",
                "identityProviders": [{"id": "EmailPassword-OAUTH"}],
            },
        })
        if status >= 400:
            return _error_message(payload)
        flow_id = payload.get("id") or ""
    if not flow_id:
        return "Sign-up flow was created without an id."
    link = (
        f"/identity/authenticationEventsFlows/{flow_id}"
        "/conditions/applications/includeApplications"
    )
    status, payload = graph(token, "POST", link, {
        "@odata.type": "#microsoft.graph.authenticationConditionApplication",
        "appId": client_id,
    })
    if status >= 400 and "already exist" not in _error_message(payload).lower():
        return _error_message(payload)
    return ""


def discover_authority(subdomain: str, tenant_id: str) -> tuple[str, str, str]:
    """Return the token-issuer base, the JWKS URI, and the browser sign-in base.

    The issuer host validates tokens. The sign-in host is the one named
    authorization_endpoint. On an External ID tenant that host is
    {subdomain}.ciamlogin.com, and only that host renders Create account.
    """
    candidates = [
        f"https://{subdomain}.ciamlogin.com/{tenant_id}/v2.0/.well-known/openid-configuration",
        f"https://{tenant_id}.ciamlogin.com/{tenant_id}/v2.0/.well-known/openid-configuration",
        f"https://login.microsoftonline.com/{tenant_id}/v2.0/.well-known/openid-configuration",
    ]
    last = "OpenID metadata was not published yet."
    for url in candidates:
        try:
            with urllib.request.urlopen(url, timeout=20) as response:
                metadata = json.loads(response.read().decode())
        except Exception as exc:
            last = str(exc)
            continue
        authority = authority_from_openid(metadata)
        jwks = str(metadata.get("jwks_uri") or "")
        authorize = str(metadata.get("authorization_endpoint") or "")
        marker = "/oauth2/v2.0/authorize"
        if authorize.endswith(marker):
            authorize = authorize[: -len(marker)]
        if authority and jwks and authorize:
            return authority, jwks, authorize
    raise SystemExit(last)


def provision(az: str, tenant_id: str, subdomain: str, domain: str, env_name: str) -> None:
    token = graph_token(az, tenant_id)
    display_name = env_name
    application = ensure_application(token, display_name, env_name)
    client_id = configure_application(token, application)
    secret, secret_id = ensure_secret(token, application["id"])
    principal_id = ensure_service_principal(token, client_id)
    consented = grant_graph(token, principal_id)
    authority, jwks, sign_in = discover_authority(subdomain, tenant_id)
    print()
    print(f"Customer directory for {env_name}")
    print("  This directory is the user pool. It is separate from the workforce tenant.")
    print(f"  CLOUD=azure")
    print(f"  ENTRA_TENANT_ID={tenant_id}")
    print(f"  ENTRA_TENANT_DOMAIN={domain}")
    print(f"  ENTRA_CLIENT_ID={client_id}")
    if secret:
        print(f"  ENTRA_CLIENT_SECRET={secret}")
        print("  The client secret is shown once. Later deploys keep the existing renglo-api secret.")
        remember_secret(secret_id)
    else:
        print("  ENTRA_CLIENT_SECRET is already stored on the app (renglo-api) and was not rotated.")
    print("  Optional (authority and JWKS are derived from ENTRA_TENANT_ID when omitted):")
    print(f"  ENTRA_AUTHORITY={authority}")
    print(f"  ENTRA_JWKS_URI={jwks}")
    print("  VITE_CLOUD=azure")
    print(f"  VITE_ENTRA_TENANT_ID={tenant_id}")
    print(f"  VITE_ENTRA_CLIENT_ID={client_id}")
    print("  Optional overrides (console derives sign-in host and api scope when unset):")
    print(f"  VITE_ENTRA_AUTHORITY={sign_in}")
    print(f"  VITE_ENTRA_API_SCOPE=api://{client_id}/{SCOPE_VALUE}")
    sign_up_error = ensure_sign_up(token, env_name, client_id)
    if consented:
        print("  Microsoft Graph User.ReadWrite.All is granted in the customer directory.")
    else:
        print("  Microsoft Graph User.ReadWrite.All was not granted in the customer directory.", file=sys.stderr)
    if sign_up_error:
        print(f"  Email sign-up was not attached: {sign_up_error}", file=sys.stderr)
        print("  In the customer tenant, open External Identities and attach an email-password sign-up flow to this app.", file=sys.stderr)
    else:
        print("  Email and password sign-up is attached to this app.")


def main(argv: list[str]) -> None:
    if len(argv) != 6:
        raise SystemExit("usage: external_app.py <az> <tenant-id> <subdomain> <domain> <env-name>")
    provision(argv[1], argv[2], argv[3], argv[4], argv[5])


if __name__ == "__main__":
    main(sys.argv)
