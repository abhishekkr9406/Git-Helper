"""Optional OAuth configuration for GitHub Device Flow sign-in."""

from __future__ import annotations

# Maintainers distributing custom builds can set their public GitHub OAuth App Client ID here.
# Device Flow requires NO client secret. Leave empty ("") to show only the Guided Token Wizard.
GITHUB_OAUTH_CLIENT_ID: str = ""

GITHUB_DEVICE_SCOPES: str = "repo workflow read:user"
