#!/usr/bin/env python3
"""Configure Google and/or Okta identity providers in a Microsoft Entra External ID tenant.

Uses Microsoft Graph:
  - beta: create socialIdentityProvider (Google) and oidcIdentityProvider (Okta)
  - v1:   attach providers to the self-service user flow (same as external_app.py)

The Azure CLI token cannot call the identity-provider API itself. This script
uses that token only to create a small app in the customer tenant, grant that
app Microsoft Graph IdentityProvider.ReadWrite.All and
Policy.ReadWrite.AuthenticationFlows, and then call Graph as the
app. The signed-in account must be allowed to grant those permissions in the
customer tenant (a Global Administrator can).

Secrets are only sent to Graph; they are not written to disk.

Usage:
  python3 external_idp_providers.py \\
    --az .venv/bin/az \\
    --tenant-id <customer-directory-tenant-guid> \\
    --env-name <envName> \\
    --google-client-id ... --google-client-secret ... \\
    --okta-issuer https://dev-xxxx.okta.com \\
    --okta-client-id ... --okta-client-secret ...

Omit --google-* or --okta-* to skip that provider.
"""

from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

GRAPH_V1 = "https://graph.microsoft.com/v1.0"
GRAPH_BETA = "https://graph.microsoft.com/beta"
GRAPH_APP_ID = "00000003-0000-0000-c000-000000000000"
# Application permissions on Microsoft Graph. Identity providers and the user
# flow that they are attached to are separate APIs.
GRAPH_APP_ROLES = {
    "90db2b9a-d928-4d33-a4dd-8442ae3d41e4": "IdentityProvider.ReadWrite.All",
    "25f85f3c-f66c-4205-8cd5-de92dd7f0cec": "Policy.ReadWrite.AuthenticationFlows",
}
SETUP_APP_NAME = "renglo-idp-setup"

# Default claim mapping for Okta OIDC (adjust if your Okta authorization server emits different names).
DEFAULT_OKTA_INBOUND_MAPPING = {
    "sub": "sub",
    "name": "name",
    "given_name": "given_name",
    "family_name": "family_name",
    "email": "email",
    "email_verified": "email_verified",
}


def _az_graph_token(az: str, tenant_id: str) -> str:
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
    detail = (completed.stderr or completed.stdout or "no token").strip()
    raise SystemExit(detail)


def _form_post(url: str, fields: dict[str, str]) -> dict:
    request = urllib.request.Request(
        url,
        data=urllib.parse.urlencode(fields).encode(),
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        try:
            return json.loads(detail) if detail else {}
        except json.JSONDecodeError:
            return {"error": "http_error", "error_description": detail or exc.reason}


def _token_roles(token: str) -> list:
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except (IndexError, ValueError, json.JSONDecodeError):
        return []
    roles = claims.get("roles") or []
    return list(roles) if isinstance(roles, list) else []


def _graph_resource_access() -> dict:
    return {
        "resourceAppId": GRAPH_APP_ID,
        "resourceAccess": [
            {"id": role_id, "type": "Role"} for role_id in GRAPH_APP_ROLES
        ],
    }


def _with_idp_access(current: list) -> list | None:
    updated = []
    found = False
    changed = False
    for item in current:
        if item.get("resourceAppId") != GRAPH_APP_ID:
            updated.append(item)
            continue
        found = True
        entries = list(item.get("resourceAccess") or [])
        present = {entry.get("id") for entry in entries}
        for role_id in GRAPH_APP_ROLES:
            if role_id not in present:
                entries.append({"id": role_id, "type": "Role"})
                changed = True
        updated.append({**item, "resourceAccess": entries})
    if not found:
        updated.append(_graph_resource_access())
        changed = True
    return updated if changed else None


def _ensure_setup_app(admin_token: str) -> tuple[str, str]:
    query = urllib.parse.urlencode({
        "$filter": f"displayName eq '{SETUP_APP_NAME}'",
        "$select": "id,appId,requiredResourceAccess",
    })
    found = _must(admin_token, GRAPH_V1, "GET", f"/applications?{query}")
    values = found.get("value") or []
    access = _graph_resource_access()
    if values:
        application = values[0]
        updated = _with_idp_access(application.get("requiredResourceAccess") or [])
        if updated is not None:
            _must(
                admin_token,
                GRAPH_V1,
                "PATCH",
                f"/applications/{application['id']}",
                {"requiredResourceAccess": updated},
            )
        return str(application["id"]), str(application["appId"])
    created = _must(admin_token, GRAPH_V1, "POST", "/applications", {
        "displayName": SETUP_APP_NAME,
        "signInAudience": "AzureADMyOrg",
        "requiredResourceAccess": [access],
    })
    return str(created["id"]), str(created["appId"])


def _ensure_service_principal(admin_token: str, client_id: str) -> str:
    query = urllib.parse.urlencode({"$filter": f"appId eq '{client_id}'", "$select": "id"})
    found = _must(admin_token, GRAPH_V1, "GET", f"/servicePrincipals?{query}")
    values = found.get("value") or []
    if values:
        return str(values[0]["id"])
    created = _must(admin_token, GRAPH_V1, "POST", "/servicePrincipals", {"appId": client_id})
    return str(created["id"])


def _grant_graph_roles(admin_token: str, principal_id: str) -> None:
    query = urllib.parse.urlencode({"$filter": f"appId eq '{GRAPH_APP_ID}'", "$select": "id"})
    found = _must(admin_token, GRAPH_V1, "GET", f"/servicePrincipals?{query}")
    values = found.get("value") or []
    if not values:
        raise SystemExit("Microsoft Graph is not available in this customer tenant.")
    resource_id = values[0]["id"]
    for role_id, role_name in GRAPH_APP_ROLES.items():
        status, payload = graph_request(
            admin_token,
            GRAPH_V1,
            "POST",
            f"/servicePrincipals/{principal_id}/appRoleAssignments",
            {
                "principalId": principal_id,
                "resourceId": resource_id,
                "appRoleId": role_id,
            },
        )
        if status < 400 or "already exist" in _error_message(payload).lower():
            continue
        raise SystemExit(
            f"Could not grant {role_name} in the customer tenant "
            f"({status}): {_error_message(payload)}. "
            "The account that ran az login has to be a Global Administrator of that tenant."
        )


def _replace_secret(admin_token: str, object_id: str) -> tuple[str, str]:
    current = _must(
        admin_token,
        GRAPH_V1,
        "GET",
        f"/applications/{object_id}?$select=passwordCredentials",
    )
    for credential in current.get("passwordCredentials") or []:
        if credential.get("displayName") == SETUP_APP_NAME and credential.get("keyId"):
            _must(
                admin_token,
                GRAPH_V1,
                "POST",
                f"/applications/{object_id}/removePassword",
                {"keyId": credential["keyId"]},
            )
    added = _must(admin_token, GRAPH_V1, "POST", f"/applications/{object_id}/addPassword", {
        "passwordCredential": {"displayName": SETUP_APP_NAME},
    })
    secret = str(added.get("secretText") or "")
    key_id = str(added.get("keyId") or "")
    if not secret:
        raise SystemExit("Microsoft Graph did not return a secret for the identity-provider app.")
    return secret, key_id


def _remove_secret(admin_token: str, object_id: str, key_id: str) -> None:
    if not key_id:
        return
    graph_request(
        admin_token,
        GRAPH_V1,
        "POST",
        f"/applications/{object_id}/removePassword",
        {"keyId": key_id},
    )


def _app_token(tenant_id: str, client_id: str, secret: str) -> str:
    last = "The identity-provider app could not sign in to Microsoft Graph."
    for _attempt in range(6):
        payload = _form_post(
            f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token",
            {
                "client_id": client_id,
                "client_secret": secret,
                "scope": "https://graph.microsoft.com/.default",
                "grant_type": "client_credentials",
            },
        )
        token = str(payload.get("access_token") or "")
        roles = set(_token_roles(token))
        if token and set(GRAPH_APP_ROLES.values()) <= roles:
            return token
        last = str(payload.get("error_description") or payload.get("error") or last)
        time.sleep(5)
    raise SystemExit(last)


def graph_token(az: str, tenant_id: str) -> str:
    """App-only Graph token that can manage identity providers.

    The Azure CLI token is used to grant the permission. The returned token
    belongs to renglo-idp-setup, and its password is removed before return.
    """
    admin = _az_graph_token(az, tenant_id)
    object_id, client_id = _ensure_setup_app(admin)
    principal_id = _ensure_service_principal(admin, client_id)
    _grant_graph_roles(admin, principal_id)
    secret, key_id = _replace_secret(admin, object_id)
    try:
        return _app_token(tenant_id, client_id, secret)
    finally:
        _remove_secret(admin, object_id, key_id)


def graph_request(
    token: str,
    base: str,
    method: str,
    path: str,
    body=None,
    *,
    expect_json: bool = True,
) -> tuple[int, object]:
    data = None if body is None else json.dumps(body).encode()
    headers: dict[str, str] = {"Authorization": f"Bearer {token}"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        base + path,
        data=data,
        method=method,
        headers=headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read()
            if response.status == 204 or not raw:
                return response.status, {}
            if not expect_json:
                return response.status, raw.decode("utf-8", errors="replace")
            return response.status, json.loads(raw.decode())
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
        if isinstance(payload.get("message"), str):
            return payload["message"]
    return str(payload)


def _must(token: str, base: str, method: str, path: str, body=None) -> dict:
    status, payload = graph_request(token, base, method, path, body)
    if status >= 400:
        raise SystemExit(f"Graph {method} {path} failed ({status}): {_error_message(payload)}")
    return payload if isinstance(payload, dict) else {}


def find_user_flow_id(token: str, display_name: str) -> str:
    status, listed = graph_request(token, GRAPH_V1, "GET", "/identity/authenticationEventsFlows")
    if status >= 400:
        raise SystemExit(f"List user flows failed ({status}): {_error_message(listed)}")
    for flow in (listed.get("value") or []) if isinstance(listed, dict) else []:
        if flow.get("displayName") == display_name:
            return str(flow.get("id") or "")
    raise SystemExit(
        f"No user flow named {display_name!r}. Create it first (external_app.py does this as renglo-<env>)."
    )


def flow_idp_ref_path(flow_id: str) -> str:
    return (
        f"/identity/authenticationEventsFlows/{flow_id}"
        "/microsoft.graph.externalUsersSelfServiceSignUpEventsFlow"
        "/onAuthenticationMethodLoadStart"
        "/microsoft.graph.onAuthenticationMethodLoadStartExternalUsersSelfServiceSignUp"
        "/identityProviders/$ref"
    )


def attach_idp_to_user_flow(token: str, flow_id: str, idp_resource_id: str) -> None:
    """Link a tenant identity provider to the user flow (v1 $ref)."""
    body = {
        "@odata.id": f"{GRAPH_V1}/identity/identityProviders/{idp_resource_id}",
    }
    status, payload = graph_request(token, GRAPH_V1, "POST", flow_idp_ref_path(flow_id), body)
    if status in (204, 201):
        return
    msg = _error_message(payload)
    if status == 400 and "already" in msg.lower():
        return
    raise SystemExit(f"Attach IdP to user flow failed ({status}): {msg}")


def list_identity_providers_beta(token: str) -> list[dict]:
    # Avoid fragile OData filters; tenant IdP count is small.
    status, payload = graph_request(
        token,
        GRAPH_BETA,
        "GET",
        "/identity/identityProviders",
    )
    if status >= 400:
        raise SystemExit(f"List identity providers failed ({status}): {_error_message(payload)}")
    return list((payload.get("value") or [])) if isinstance(payload, dict) else []


def find_google_provider(
    providers: list[dict],
    display_name: str,
) -> dict | None:
    for p in providers:
        if p.get("displayName") != display_name:
            continue
        odata = str(p.get("@odata.type") or "")
        if "socialIdentityProvider" in odata and p.get("identityProviderType") == "Google":
            return p
    return None


def find_okta_provider(
    providers: list[dict],
    display_name: str,
    issuer_hint: str,
) -> dict | None:
    issuer_norm = issuer_hint.rstrip("/")
    for p in providers:
        if p.get("displayName") != display_name:
            continue
        odata = str(p.get("@odata.type") or "")
        if "oidcIdentityProvider" not in odata:
            continue
        iss = str(p.get("issuer") or "").rstrip("/")
        if iss == issuer_norm:
            return p
    return None


def ensure_google(
    token: str,
    *,
    display_name: str,
    client_id: str,
    client_secret: str,
) -> str:
    existing_all = list_identity_providers_beta(token)
    existing = find_google_provider(existing_all, display_name)
    if existing and existing.get("id"):
        provider_id = str(existing["id"])
        _must(token, GRAPH_BETA, "PATCH", f"/identity/identityProviders/{provider_id}", {
            "@odata.type": "microsoft.graph.socialIdentityProvider",
            "clientId": client_id,
            "clientSecret": client_secret,
        })
        return provider_id
    body = {
        "@odata.type": "microsoft.graph.socialIdentityProvider",
        "displayName": display_name,
        "identityProviderType": "Google",
        "clientId": client_id,
        "clientSecret": client_secret,
    }
    created = _must(token, GRAPH_BETA, "POST", "/identity/identityProviders", body)
    rid = str(created.get("id") or "")
    if not rid:
        raise SystemExit("Google IdP was created but Graph did not return an id.")
    return rid


def ensure_okta_oidc(
    token: str,
    *,
    display_name: str,
    client_id: str,
    client_secret: str,
    issuer: str,
    well_known_endpoint: str,
    scope: str,
    inbound_mapping: dict[str, str],
) -> str:
    existing_all = list_identity_providers_beta(token)
    existing = find_okta_provider(existing_all, display_name, issuer)
    if existing and existing.get("id"):
        return str(existing["id"])
    body = {
        "@odata.type": "microsoft.graph.oidcIdentityProvider",
        "displayName": display_name,
        "issuer": issuer.rstrip("/"),
        "wellKnownEndpoint": well_known_endpoint,
        "responseType": "code",
        "scope": scope,
        "clientId": client_id,
        "clientAuthentication": {
            "@odata.type": "microsoft.graph.oidcClientSecretAuthentication",
            "clientSecret": client_secret,
        },
        "inboundClaimMapping": inbound_mapping,
    }
    created = _must(token, GRAPH_BETA, "POST", "/identity/identityProviders", body)
    rid = str(created.get("id") or "")
    if not rid:
        raise SystemExit("Okta OIDC IdP was created but Graph did not return an id.")
    return rid


def main() -> None:
    parser = argparse.ArgumentParser(description="Configure Google/Okta IdPs for Entra External ID.")
    parser.add_argument("--az", default="az", help="Path to Azure CLI (default: az)")
    parser.add_argument("--tenant-id", required=True, help="Customer directory tenant id (GUID)")
    parser.add_argument(
        "--env-name",
        required=True,
        help="Same envName as main.bicepparam (user flow is named renglo-<env-name>)",
    )
    parser.add_argument(
        "--google-display-name",
        default="Google",
        help="Display name for the Google IdP in Entra (default: Google)",
    )
    parser.add_argument("--google-client-id", default="", help="Google OAuth web client id")
    parser.add_argument("--google-client-secret", default="", help="Google OAuth client secret")
    parser.add_argument(
        "--okta-display-name",
        default="Okta",
        help="Display name for the Okta OIDC IdP in Entra (default: Okta)",
    )
    parser.add_argument(
        "--okta-issuer",
        default="",
        help="Okta issuer, e.g. https://dev-xxxx.okta.com/oauth2/default",
    )
    parser.add_argument("--okta-client-id", default="", help="Okta app client id")
    parser.add_argument("--okta-client-secret", default="", help="Okta app client secret")
    parser.add_argument(
        "--okta-well-known",
        default="",
        help="OIDC metadata URL (default: {issuer}/.well-known/openid-configuration)",
    )
    parser.add_argument(
        "--okta-scope",
        default="openid profile email",
        help="Scopes requested from Okta (default: openid profile email)",
    )
    args = parser.parse_args()

    tenant_id = args.tenant_id.strip()
    env_name = args.env_name.strip()
    flow_name = f"renglo-{env_name}"

    configure_google = bool(args.google_client_id.strip() and args.google_client_secret.strip())
    okta_issuer = args.okta_issuer.strip()
    configure_okta = bool(
        okta_issuer and args.okta_client_id.strip() and args.okta_client_secret.strip()
    )

    if not configure_google and not configure_okta:
        raise SystemExit(
            "Provide --google-client-id and --google-client-secret and/or "
            "--okta-issuer with --okta-client-id and --okta-client-secret."
        )

    token = graph_token(args.az, tenant_id)
    flow_id = find_user_flow_id(token, flow_name)

    google_id = ""
    okta_id = ""

    if configure_google:
        google_id = ensure_google(
            token,
            display_name=args.google_display_name.strip(),
            client_id=args.google_client_id.strip(),
            client_secret=args.google_client_secret.strip(),
        )
        attach_idp_to_user_flow(token, flow_id, google_id)

    if configure_okta:
        well_known = args.okta_well_known.strip()
        if not well_known:
            well_known = okta_issuer.rstrip("/") + "/.well-known/openid-configuration"
        okta_id = ensure_okta_oidc(
            token,
            display_name=args.okta_display_name.strip(),
            client_id=args.okta_client_id.strip(),
            client_secret=args.okta_client_secret.strip(),
            issuer=okta_issuer,
            well_known_endpoint=well_known,
            scope=args.okta_scope.strip(),
            inbound_mapping=dict(DEFAULT_OKTA_INBOUND_MAPPING),
        )
        attach_idp_to_user_flow(token, flow_id, okta_id)

    print()
    print("External identity providers")
    print(f"  Tenant: {tenant_id}")
    print(f"  User flow: {flow_name} (id {flow_id})")
    if configure_google:
        print("  Google: client id saved and linked to the user flow.")
        print(f"  Google client id: {args.google_client_id.strip()}")
        print(f"  VITE_ENTRA_IDP_GOOGLE={google_id}")
    if configure_okta:
        print("  Okta (OIDC): created or already present; linked to user flow.")
        print(f"  VITE_ENTRA_IDP_OKTA={okta_id}")
    print()
    print("Register the Okta app redirect URI with Entra's value from the admin center")
    print("for this IdP if the IdP creation wizard shows one (often required for OIDC).")


if __name__ == "__main__":
    main()
