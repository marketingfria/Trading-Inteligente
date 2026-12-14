"""Authenticated provenance gate for offline walk-forward plans.

This layer binds a verified ingestion manifest to the exact source dataset and
walk-forward plan. It does not provide replay protection or production key
management; callers must still supply an independently trusted key set.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from typing import Mapping, Protocol

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .ohlcv import ValidatedDataset, ohlcv_bar_sha256
from .source_manifest import (
    SourceDatasetManifest,
    SourceManifestError,
    canonical_manifest_bytes,
    verify_source_dataset_manifest,
)
from .validation import (
    DevelopmentSet,
    HoldoutSet,
    SplitError,
    WalkForwardPlan,
    build_walk_forward_plan,
    split_dataset_chronologically,
    validate_walk_forward_plan,
)


class AuthenticatedWalkForwardError(ValueError):
    """The source provenance cannot be bound to the walk-forward plan."""


@dataclass(frozen=True, slots=True)
class AuthenticatedWalkForwardPlan:
    """A walk-forward plan plus its signed source and isolated development split."""

    plan: WalkForwardPlan
    source_dataset: ValidatedDataset
    development_set: DevelopmentSet
    holdout_set: HoldoutSet
    source_manifest: SourceDatasetManifest
    binding_sha256: str


def _binding_sha256(
    plan: WalkForwardPlan,
    dataset: ValidatedDataset,
    manifest: SourceDatasetManifest,
) -> str:
    signed_manifest = canonical_manifest_bytes(manifest) + b"\x00" + manifest.signature_b64.encode("ascii")
    identity = {
        "plan_sha256": plan.plan_sha256,
        "source_dataset_sha256": dataset.manifest.content_sha256,
        "development_dataset_sha256": plan.source_dataset_sha256,
        "development_split_sha256": plan.development_split_sha256,
        "reserved_holdout_sha256": plan.reserved_holdout_sha256,
        "holdout_start": plan.reserved_holdout_start.isoformat(),
        "manifest_sha256": hashlib.sha256(signed_manifest).hexdigest(),
        "manifest_id": manifest.manifest_id,
        "ingestion_id": manifest.ingestion_id,
        "key_id": manifest.key_id,
    }
    return hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def build_authenticated_walk_forward_plan(
    dataset: ValidatedDataset,
    source_manifest: SourceDatasetManifest,
    *,
    trusted_public_keys: Mapping[str, Ed25519PublicKey],
    train_bars: int,
    validation_bars: int,
    step_bars: int,
    purge_bars: int = 0,
    embargo_bars: int = 0,
    max_windows: int | None = None,
    raw_payload: bytes | None = None,
    train_fraction: Decimal = Decimal("0.7"),
    validation_fraction: Decimal = Decimal("0.2"),
) -> AuthenticatedWalkForwardPlan:
    """Verify the signed source before deriving any walk-forward windows."""
    try:
        verify_source_dataset_manifest(
            source_manifest,
            dataset=dataset,
            trusted_public_keys=trusted_public_keys,
            raw_payload=raw_payload,
        )
        split = split_dataset_chronologically(
            dataset,
            train_fraction=train_fraction,
            validation_fraction=validation_fraction,
            purge_bars=purge_bars,
            embargo_bars=embargo_bars,
        )
        plan = build_walk_forward_plan(
            split.development,
            train_bars=train_bars,
            validation_bars=validation_bars,
            step_bars=step_bars,
            purge_bars=purge_bars,
            embargo_bars=embargo_bars,
            max_windows=max_windows,
        )
        validate_walk_forward_plan(plan)
    except (SourceManifestError, SplitError, TypeError, ValueError) as exc:
        raise AuthenticatedWalkForwardError(
            f"No se pudo construir un plan con procedencia autenticada: {exc}"
        ) from exc
    return AuthenticatedWalkForwardPlan(
        plan=plan,
        source_dataset=dataset,
        development_set=split.development,
        holdout_set=split.holdout,
        source_manifest=source_manifest,
        binding_sha256=_binding_sha256(plan, dataset, source_manifest),
    )


def validate_authenticated_walk_forward_plan(
    authenticated_plan: AuthenticatedWalkForwardPlan,
    *,
    trusted_public_keys: Mapping[str, Ed25519PublicKey],
    raw_payload: bytes | None = None,
) -> None:
    """Reverify the signature and prove that plan indices map to signed source bars.

    If the manifest declares a raw payload hash, raw_payload is mandatory on
    every verification. No in-memory 'verified' flag is treated as trust.
    """
    if not isinstance(authenticated_plan, AuthenticatedWalkForwardPlan):
        raise AuthenticatedWalkForwardError("Se requiere AuthenticatedWalkForwardPlan.")
    if not isinstance(authenticated_plan.development_set, DevelopmentSet):
        raise AuthenticatedWalkForwardError("Se requiere DevelopmentSet emitido por split cronológico.")
    if not isinstance(authenticated_plan.holdout_set, HoldoutSet):
        raise AuthenticatedWalkForwardError("Se requiere HoldoutSet emitido por split cronológico.")
    try:
        verify_source_dataset_manifest(
            authenticated_plan.source_manifest,
            dataset=authenticated_plan.source_dataset,
            trusted_public_keys=trusted_public_keys,
            raw_payload=raw_payload,
        )
        validate_walk_forward_plan(authenticated_plan.plan)
    except (SourceManifestError, SplitError, TypeError, ValueError) as exc:
        raise AuthenticatedWalkForwardError(
            f"La procedencia o el plan no superan la verificación: {exc}"
        ) from exc

    plan = authenticated_plan.plan
    dataset = authenticated_plan.source_dataset
    development = authenticated_plan.development_set
    holdout = authenticated_plan.holdout_set
    try:
        expected_split = split_dataset_chronologically(
            dataset,
            train_fraction=development.train_fraction,
            validation_fraction=development.validation_fraction,
            purge_bars=development.purge_bars,
            embargo_bars=development.embargo_bars,
        )
    except SplitError as exc:
        raise AuthenticatedWalkForwardError(
            "No se pudo reconstruir la separación autenticada de desarrollo y holdout."
        ) from exc
    if (
        development.source_dataset_sha256 != dataset.manifest.content_sha256
        or development.dataset != expected_split.development.dataset
        or development.holdout_dataset_sha256 != expected_split.holdout.dataset.manifest.content_sha256
        or development.holdout_start != expected_split.holdout.holdout_start
        or development.split_sha256 != expected_split.development.split_sha256
        or holdout.dataset != expected_split.holdout.dataset
        or holdout.source_dataset_sha256 != dataset.manifest.content_sha256
        or holdout.development_dataset_sha256 != development.dataset.manifest.content_sha256
        or holdout.holdout_start != development.holdout_start
        or holdout.split_sha256 != development.split_sha256
        or plan.source_dataset_sha256 != development.dataset.manifest.content_sha256
        or plan.development_split_sha256 != development.split_sha256
        or plan.reserved_holdout_sha256 != holdout.dataset.manifest.content_sha256
        or plan.reserved_holdout_start != holdout.holdout_start
        or plan.source_bar_count != len(development.dataset.bars)
        or plan.source_bar_open_times != tuple(bar.open_time for bar in development.dataset.bars)
        or plan.source_bar_sha256 != tuple(ohlcv_bar_sha256(bar) for bar in development.dataset.bars)
    ):
        raise AuthenticatedWalkForwardError(
            "El plan no corresponde exactamente al dataset autenticado."
        )
    expected_binding = _binding_sha256(
        plan, dataset, authenticated_plan.source_manifest
    )
    if authenticated_plan.binding_sha256 != expected_binding:
        raise AuthenticatedWalkForwardError(
            "La vinculación criptográfica entre manifiesto, dataset y plan fue alterada."
        )


class TrustedPublicKeyStore(Protocol):
    """Persisted source of currently active public signing keys."""

    def load_active_public_keys(
        self, *, as_of: datetime | None = None
    ) -> Mapping[str, Ed25519PublicKey]: ...


def _load_trusted_keys(
    trusted_key_store: TrustedPublicKeyStore,
) -> Mapping[str, Ed25519PublicKey]:
    loader = getattr(trusted_key_store, "load_active_public_keys", None)
    if not callable(loader):
        raise AuthenticatedWalkForwardError(
            "Se requiere un almacén de claves confiables persistente."
        )
    try:
        keys = loader(as_of=datetime.now(timezone.utc))
    except Exception as exc:
        raise AuthenticatedWalkForwardError(
            "No se pudieron cargar las claves públicas confiables."
        ) from exc
    if not isinstance(keys, Mapping):
        raise AuthenticatedWalkForwardError(
            "El almacén no devolvió un mapa válido de claves públicas."
        )
    return keys


def build_authenticated_walk_forward_plan_from_store(
    dataset: ValidatedDataset,
    source_manifest: SourceDatasetManifest,
    *,
    trusted_key_store: TrustedPublicKeyStore,
    train_bars: int,
    validation_bars: int,
    step_bars: int,
    purge_bars: int = 0,
    embargo_bars: int = 0,
    max_windows: int | None = None,
    raw_payload: bytes | None = None,
    train_fraction: Decimal = Decimal("0.7"),
    validation_fraction: Decimal = Decimal("0.2"),
) -> AuthenticatedWalkForwardPlan:
    """Build a plan using only keys currently active in the configured store."""
    keys = _load_trusted_keys(trusted_key_store)
    return build_authenticated_walk_forward_plan(
        dataset,
        source_manifest,
        trusted_public_keys=keys,
        train_bars=train_bars,
        validation_bars=validation_bars,
        step_bars=step_bars,
        purge_bars=purge_bars,
        embargo_bars=embargo_bars,
        max_windows=max_windows,
        raw_payload=raw_payload,
        train_fraction=train_fraction,
        validation_fraction=validation_fraction,
    )


def validate_authenticated_walk_forward_plan_from_store(
    authenticated_plan: AuthenticatedWalkForwardPlan,
    *,
    trusted_key_store: TrustedPublicKeyStore,
    raw_payload: bytes | None = None,
) -> None:
    """Re-read the trust registry on every validation; never cache trust state."""
    keys = _load_trusted_keys(trusted_key_store)
    validate_authenticated_walk_forward_plan(
        authenticated_plan,
        trusted_public_keys=keys,
        raw_payload=raw_payload,
    )
