"""Shared test-only configuration for the FastAPI application."""

import os

# This predictable value is confined to the test process. Production secrets
# must be generated independently and supplied through the environment.
os.environ.setdefault(
    "API_OPERATOR_TOKEN",
    "test-only-operator-token-never-use-outside-automated-tests-2026",
)
