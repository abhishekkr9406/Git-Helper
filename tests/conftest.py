"""Shared test fixtures for GitHelper test suite."""

from __future__ import annotations

import pytest
from keyring.errors import PasswordDeleteError

from githelper.git_integration import github_service


@pytest.fixture(autouse=True)
def isolated_keyring(monkeypatch: pytest.MonkeyPatch) -> dict[tuple[str, str], str]:
    """Prevent tests from reading or mutating real Windows Credential Manager entries."""
    vault: dict[tuple[str, str], str] = {}

    def _get_password(service: str, username: str) -> str | None:
        return vault.get((service, username))

    def _set_password(service: str, username: str, password: str) -> None:
        vault[(service, username)] = password

    def _delete_password(service: str, username: str) -> None:
        if (service, username) not in vault:
            raise PasswordDeleteError("Password not found")
        del vault[(service, username)]

    monkeypatch.setattr(github_service.keyring, "get_password", _get_password)
    monkeypatch.setattr(github_service.keyring, "set_password", _set_password)
    monkeypatch.setattr(github_service.keyring, "delete_password", _delete_password)
    return vault
