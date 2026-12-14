"""Shared test-only configuration for the FastAPI application."""

import os

from fastapi import testclient as fastapi_testclient

# This predictable value is confined to the test process. Production secrets
# must be generated independently and supplied through the environment.
TEST_OPERATOR_TOKEN = "test-only-operator-token-never-use-outside-automated-tests-2026"
os.environ.setdefault("API_OPERATOR_TOKEN", TEST_OPERATOR_TOKEN)


# Existing API tests exercise endpoint behavior, so their default client must
# authenticate. Security-specific tests can override this header with an empty
# value or a deliberately invalid credential.
_OriginalTestClient = fastapi_testclient.TestClient


class AuthenticatedTestClient(_OriginalTestClient):
    def __init__(self, app, *args, **kwargs):
        headers = dict(kwargs.pop("headers", {}) or {})
        headers.setdefault("Authorization", f"Bearer {TEST_OPERATOR_TOKEN}")
        super().__init__(app, *args, headers=headers, **kwargs)


fastapi_testclient.TestClient = AuthenticatedTestClient
