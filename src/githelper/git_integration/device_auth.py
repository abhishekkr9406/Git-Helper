"""GitHub OAuth Device Flow client for optional passwordless browser sign-in.

Requires NO client secret. Active only when `GITHUB_OAUTH_CLIENT_ID` is set in
`githelper.common.oauth_config`. Zero listening sockets or local callback servers.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import TYPE_CHECKING

from githelper.common import oauth_config
from githelper.common.security import create_verified_ssl_context, is_safe_external_url
from githelper.diagnostics.log_config import redact_secrets

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable

GITHUB_DEVICE_CODE_URL = "https://github.com/login/device/code"
GITHUB_DEVICE_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_DEVICE_VERIFY_URL = "https://github.com/login/device"
_DEVICE_GRANT_TYPE = "urn:ietf:params:oauth:grant-type:device_code"


@dataclass(frozen=True)
class DeviceCodeResponse:
    """Response from GitHub Device Flow authorization initiation."""

    device_code: str
    user_code: str
    verification_uri: str
    expires_in: int = 900
    interval: int = 5


@dataclass(frozen=True)
class DevicePollResult:
    """Result of polling GitHub Device Flow access token endpoint."""

    status: str  # authorized | pending | slow_down | expired | denied | cancelled | error
    access_token: str = ""
    interval: int = 5
    message: str = ""


def get_oauth_client_id() -> str:
    """Return configured public GitHub OAuth App Client ID, or empty string."""
    return (oauth_config.GITHUB_OAUTH_CLIENT_ID or "").strip()


def is_device_flow_enabled() -> bool:
    """Return True when a public GitHub OAuth App Client ID is configured."""
    return bool(get_oauth_client_id())


def _post_form_json(url: str, form_data: dict[str, str], timeout: float = 10.0) -> dict[str, object]:
    """Send a form-urlencoded HTTPS POST request and return parsed JSON object."""
    encoded = urllib.parse.urlencode(form_data).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=encoded,
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "GitHelper-Desktop-App",
        },
    )
    with urllib.request.urlopen(
        req, timeout=timeout, context=create_verified_ssl_context()
    ) as resp:
        raw = resp.read().decode("utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Unexpected non-object JSON response from GitHub.")
        return {str(k): v for k, v in data.items()}


def request_device_code(
    client_id: str | None = None,
    scope: str | None = None,
) -> DeviceCodeResponse:
    """Request a user verification code from GitHub Device Flow."""
    cid = (client_id if client_id is not None else get_oauth_client_id()).strip()
    if not cid:
        raise ValueError("GitHub OAuth Client ID is not configured.")

    effective_scope = (scope if scope is not None else oauth_config.GITHUB_DEVICE_SCOPES).strip()
    data = _post_form_json(
        GITHUB_DEVICE_CODE_URL,
        {"client_id": cid, "scope": effective_scope},
    )

    if "error" in data:
        desc = str(data.get("error_description") or data.get("error") or "Device authorization failed")
        raise RuntimeError(redact_secrets(desc))

    device_code = str(data.get("device_code") or "").strip()
    user_code = str(data.get("user_code") or "").strip()
    verification_uri = str(data.get("verification_uri") or GITHUB_DEVICE_VERIFY_URL).strip()
    if not is_safe_external_url(verification_uri):
        verification_uri = GITHUB_DEVICE_VERIFY_URL

    if not device_code or not user_code:
        raise RuntimeError("GitHub did not return a valid verification code.")

    raw_expires = data.get("expires_in", 900)
    raw_interval = data.get("interval", 5)
    expires_in = int(raw_expires) if isinstance(raw_expires, (int, float, str)) else 900
    interval = int(raw_interval) if isinstance(raw_interval, (int, float, str)) else 5

    return DeviceCodeResponse(
        device_code=device_code,
        user_code=user_code,
        verification_uri=verification_uri,
        expires_in=max(1, expires_in),
        interval=max(1, interval),
    )


def poll_device_token_once(
    client_id: str,
    device_code: str,
    current_interval: int = 5,
) -> DevicePollResult:
    """Perform one poll request against GitHub's Device Flow access_token endpoint."""
    try:
        data = _post_form_json(
            GITHUB_DEVICE_TOKEN_URL,
            {
                "client_id": client_id.strip(),
                "device_code": device_code.strip(),
                "grant_type": _DEVICE_GRANT_TYPE,
            },
        )
    except urllib.error.HTTPError as exc:
        return DevicePollResult(
            status="error",
            interval=current_interval,
            message=redact_secrets(f"GitHub HTTP error ({exc.code}): {exc.reason}"),
        )
    except urllib.error.URLError as exc:
        return DevicePollResult(
            status="error",
            interval=current_interval,
            message=redact_secrets(f"Network error during GitHub sign-in: {exc.reason}"),
        )
    except Exception as exc:
        return DevicePollResult(
            status="error",
            interval=current_interval,
            message=redact_secrets(str(exc)),
        )

    token = str(data.get("access_token") or "").strip()
    if token:
        return DevicePollResult(
            status="authorized",
            access_token=token,
            interval=current_interval,
            message="Approved in GitHub.",
        )

    err = str(data.get("error") or "").strip()
    if err == "authorization_pending":
        return DevicePollResult(
            status="pending",
            interval=current_interval,
            message="Waiting for you to authorize GitHelper in your browser...",
        )
    if err == "slow_down":
        raw_int = data.get("interval")
        new_interval = (
            int(raw_int)
            if isinstance(raw_int, (int, float, str)) and int(raw_int) > current_interval
            else current_interval + 5
        )
        return DevicePollResult(
            status="slow_down",
            interval=new_interval,
            message="Waiting for GitHub approval (adjusting check interval)...",
        )
    if err == "expired_token":
        return DevicePollResult(
            status="expired",
            interval=current_interval,
            message="Verification code expired. Click 'Sign in with GitHub in Browser' to start again.",
        )
    if err == "access_denied":
        return DevicePollResult(
            status="denied",
            interval=current_interval,
            message="GitHub sign-in request was cancelled or denied.",
        )

    desc = str(data.get("error_description") or err or "GitHub sign-in failed.")
    return DevicePollResult(
        status="error",
        interval=current_interval,
        message=redact_secrets(desc),
    )


def poll_for_device_token(
    client_id: str,
    code_resp: DeviceCodeResponse,
    *,
    cancel_event: threading.Event | None = None,
    on_status: Callable[[DevicePollResult], None] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
    monotonic_fn: Callable[[], float] | None = None,
) -> DevicePollResult:
    """Poll GitHub Device Flow until approved, expired, denied, errored, or cancelled."""
    now_fn = monotonic_fn or time.monotonic
    interval = max(1, code_resp.interval)
    deadline = now_fn() + max(1, code_resp.expires_in)

    def _wait_interval(seconds: float) -> bool:
        """Sleep `seconds`; return True if cancelled early."""
        if cancel_event is not None and cancel_event.is_set():
            return True
        if sleep_fn is not None:
            sleep_fn(seconds)
            return bool(cancel_event is not None and cancel_event.is_set())
        if cancel_event is not None:
            return cancel_event.wait(timeout=seconds)
        time.sleep(seconds)
        return False

    while True:
        if cancel_event is not None and cancel_event.is_set():
            return DevicePollResult(status="cancelled", message="Sign-in cancelled.")

        if _wait_interval(float(interval)):
            return DevicePollResult(status="cancelled", message="Sign-in cancelled.")

        if now_fn() > deadline:
            return DevicePollResult(
                status="expired",
                message="Verification code expired. Please try again.",
            )

        res = poll_device_token_once(client_id, code_resp.device_code, current_interval=interval)
        if res.status in ("pending", "slow_down"):
            interval = max(1, res.interval)
            if on_status is not None:
                on_status(res)
            continue
        return res
