"""Android-facing facade for the local PAPER dashboard and wallet.

It exposes explicit virtual-wallet setup, public market snapshots, technical
analysis, and persisted BUY/LONG order intents with cancellation. It does not
start an analysis loop, use private exchange credentials, reserve cash, create
fills or positions, or execute orders.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from uuid import uuid4
from decimal import Decimal
from pathlib import Path

from trading_engine.local_store import (
    LocalStoreInvariantError,
    SQLitePaperStore,
)
from trading_engine.runtime import TradingEngine
from trading_engine.multitimeframe_coordinator import (
    MultiTimeframeCoordinationError,
    coordinate_timeframes,
)
from trading_engine.domain_contracts import CancelPaperOrder, CreatePaperOrder
from trading_engine.local_order_store import SQLitePaperOrderStore
from trading_engine.market_data import fetch_public_ticker_json
from trading_engine.market_data_store import SQLiteMarketDataStore
from trading_engine.market_analysis import evaluate_market_data_readiness
from trading_engine.market_history import (
    fetch_public_ohlcv, fetch_public_ohlcv_session, fetch_public_ohlcv_multi_interval,
)
from trading_engine.technical_indicators import calculate_technical_indicators
from trading_engine.technical_analysis_store import SQLiteTechnicalAnalysisStore
from trading_engine.session_vwap import calculate_session_vwap
from trading_engine.session_vwap_store import SQLiteSessionVWAPStore
from trading_engine.market_rules import SQLiteMarketRulesStore, fetch_public_spot_market_rule
from trading_engine.local_cost_policy import SQLiteCostPolicyStore
from trading_engine.local_risk_policy import SQLiteRiskPolicyStore
from trading_engine.local_snapshot import read_local_snapshot
from trading_engine.android_database import connect_local_database
from trading_engine.local_database_backup import export_database_backup, restore_database_backup
from trading_engine.paper_evaluation import PaperEvaluationFacts, evaluate_paper_readiness
from trading_engine.local_task_store import SQLiteLocalTaskStore


def _store_path(private_data_dir: str) -> Path:
    return Path(private_data_dir) / "trading-inteligente" / "paper-wallet.sqlite3"


def export_local_database_backup(private_data_dir: str, output_path: str, password: str | None = None) -> str:
    """Export a verified SQLite backup; password enables authenticated encryption."""
    result = export_database_backup(private_data_dir, output_path, password=password)
    return json.dumps(result, separators=(",", ":"), sort_keys=True)


def restore_local_database_backup(private_data_dir: str, backup_path: str, password: str | None = None) -> str:
    """Restore legacy plaintext or password-encrypted backup; never authorizes execution."""
    result = restore_database_backup(private_data_dir, backup_path, password=password)
    return json.dumps(result, separators=(",", ":"), sort_keys=True)


def _snapshot_json_value(value):
    """Convert immutable snapshot containers into JSON-compatible values."""
    from collections.abc import Mapping

    if isinstance(value, Mapping):
        return {key: _snapshot_json_value(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_snapshot_json_value(item) for item in value]
    return value


def _latest_policy(rows):
    return max(rows, key=lambda row: row["version"]) if rows else None


def _current_approved_policy(rows, *, require_validation: bool = False):
    approved = [row for row in rows if row.get("status") == "APPROVED"]
    latest = _latest_policy(rows)
    if len(approved) != 1 or latest is None or latest.get("status") != "APPROVED":
        return None
    if require_validation and latest.get("validation_status") != "VALIDATED":
        return None
    return approved[0]


def _risk_policy_allows_order(policy, order) -> bool:
    if policy is None:
        return False
    try:
        allowed_symbols = json.loads(policy["allowed_symbols_json"])
        allowed_order_types = json.loads(policy["allowed_order_types_json"])
    except (KeyError, TypeError, json.JSONDecodeError):
        return False
    return (
        isinstance(allowed_symbols, list)
        and order["symbol"] in allowed_symbols
        and isinstance(allowed_order_types, list)
        and order["order_type"] in allowed_order_types
    )


def _market_rules_are_current(rows, captured_at: str):
    approved = _current_approved_policy(rows, require_validation=True)
    if approved is None:
        return False
    try:
        captured = datetime.fromisoformat(str(approved["captured_at"]).replace("Z", "+00:00"))
        current = datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
        if captured.tzinfo is None or current.tzinfo is None:
            return False
        age_seconds = (current.astimezone(timezone.utc) - captured.astimezone(timezone.utc)).total_seconds()
    except (KeyError, TypeError, ValueError):
        return False
    return -60 <= age_seconds <= 900


def prepare_local_database(private_data_dir: str) -> bool:
    """Apply pending local schema migrations before the read-only dashboard opens.

    A missing database remains missing so the first dashboard snapshot stays
    non-creating. Existing databases are migrated through the normal guarded
    migration chain before any read-only snapshot is attempted.
    """
    path = _store_path(private_data_dir)
    if not path.exists():
        return False
    connection = connect_local_database(path)
    try:
        return True
    finally:
        connection.close()


def recover_interrupted_local_tasks(private_data_dir: str) -> str:
    """Mark tasks left RUNNING by a previous process as INTERRUPTED.

    This is a startup recovery step only. It never resumes work automatically.
    """
    path = _store_path(private_data_dir)
    if not path.exists():
        return json.dumps(
            {"status": "NO_DATABASE", "recovered_count": 0, "execution_authorized": False},
            separators=(",", ":"), sort_keys=True,
        )
    store = SQLiteLocalTaskStore(path)
    recovered = store.recover_interrupted_tasks()
    return json.dumps(
        {
            "status": "RECOVERED",
            "recovered_count": len(recovered),
            "task_ids": [task.task_id for task in recovered],
            "execution_authorized": False,
        },
        separators=(",", ":"), sort_keys=True,
    )


def _coordinate_multitimeframe_batch(batch: dict) -> dict:
    """Return a descriptive result only from one complete, fresh SQLite batch."""
    normalized = _snapshot_json_value(batch)
    if not isinstance(normalized, dict) or normalized.get("status") != "READY":
        return {
            "status": "BLOCKED",
            "context": "UNAVAILABLE",
            "opportunity_15m": "NOT_ASSESSED",
            "confirmation_5m": "NOT_ASSESSED",
            "timing_1m": "NOT_ASSESSED",
            "decision": "WAIT",
            "strategy_evaluation_enabled": False,
            "execution_authorized": False,
            "reasons": ["Se requiere una captura completa, correlacionada y FRESH de las cinco temporalidades."],
        }
    try:
        return coordinate_timeframes(normalized)
    except MultiTimeframeCoordinationError as exc:
        return {
            "status": "BLOCKED",
            "context": "UNAVAILABLE",
            "opportunity_15m": "NOT_ASSESSED",
            "confirmation_5m": "NOT_ASSESSED",
            "timing_1m": "NOT_ASSESSED",
            "decision": "WAIT",
            "strategy_evaluation_enabled": False,
            "execution_authorized": False,
            "reasons": [str(exc)],
        }


def dashboard_snapshot(private_data_dir: str) -> str:
    """Return one coherent, read-only dashboard snapshot and PAPER readiness reports."""
    engine = TradingEngine().snapshot()
    snapshot = read_local_snapshot(_store_path(private_data_dir), symbol="BTCUSDT", interval="1m")
    market = _snapshot_json_value(snapshot.market_data)
    analysis = evaluate_market_data_readiness(market)

    if snapshot.portfolio is None:
        wallet = {
            "status": "NOT_INITIALIZED",
            "currency": "USDT",
            "balance": None,
            "ledger_entries": 0,
        }
    else:
        wallet = {
            "status": "READY",
            "currency": snapshot.portfolio["currency"],
            "balance": snapshot.portfolio["ledger_balance"],
            "ledger_entries": snapshot.portfolio["ledger_entries"],
        }

    latest_technical_analysis = (
        _snapshot_json_value(snapshot.technical_analysis[0])
        if snapshot.technical_analysis else None
    )
    multitimeframe_analysis = _snapshot_json_value(snapshot.technical_analysis_batch)
    multitimeframe_coordination = _coordinate_multitimeframe_batch(multitimeframe_analysis)
    latest_session_vwap = _snapshot_json_value(snapshot.session_vwap)
    market_rules = (
        _snapshot_json_value(max(snapshot.market_rules, key=lambda row: row["version"]))
        if snapshot.market_rules else None
    )
    cost_policy = (
        _snapshot_json_value(max(snapshot.cost_policies, key=lambda row: row["version"]))
        if snapshot.cost_policies else None
    )
    risk_rows = [_snapshot_json_value(row) for row in snapshot.risk_policies]
    latest_risk = _latest_policy(risk_rows)
    approved_risk = _current_approved_policy(risk_rows, require_validation=True)

    paper_orders = []
    paper_evaluations = []
    for order in snapshot.orders:
        symbol = order["symbol"]
        symbol_snapshot = snapshot.symbol_data.get(symbol)
        symbol_data = _snapshot_json_value(symbol_snapshot) if symbol_snapshot is not None else {}
        symbol_market = symbol_data.get("market_data") or {}
        symbol_health = symbol_market.get("feed_health") or {}
        symbol_quote = symbol_market.get("latest_quote")
        market_readiness = evaluate_market_data_readiness(symbol_market)
        feed_ready = symbol_health.get("status") == "FRESH"
        max_quote_age_seconds = (
            approved_risk.get("max_quote_age_seconds", 15)
            if approved_risk is not None else 15
        )
        if isinstance(max_quote_age_seconds, bool) or not isinstance(max_quote_age_seconds, int):
            max_quote_age_seconds = 0
        quote_age_limit_ms = min(15000, max(0, max_quote_age_seconds) * 1000)
        quote_fresh = (
            isinstance(symbol_quote, dict)
            and symbol_quote.get("status") == "FRESH"
            and isinstance(symbol_quote.get("age_ms"), int)
            and not isinstance(symbol_quote.get("age_ms"), bool)
            and 0 <= symbol_quote["age_ms"] <= quote_age_limit_ms
        )
        symbol_rules = symbol_data.get("market_rules") or ()
        symbol_costs = symbol_data.get("cost_policies") or ()
        facts = PaperEvaluationFacts(
            order_status=order["status"],
            feed_ready=feed_ready,
            quote_fresh=quote_fresh,
            risk_policy_approved=_risk_policy_allows_order(approved_risk, order),
            cost_policy_approved=_current_approved_policy(symbol_costs) is not None,
            market_rules_approved=_market_rules_are_current(symbol_rules, snapshot.captured_at),
            accounting_ready=False,
        )
        evaluated = evaluate_paper_readiness(facts)
        evaluation = {
            "order_id": order["order_id"],
            "symbol": symbol,
            "status": evaluated.status,
            "blockers": list(evaluated.blockers),
            "informational_only": evaluated.informational_only,
            "execution_authorized": evaluated.execution_authorized,
            "reservation_created": evaluated.reservation_created,
            "fill_created": evaluated.fill_created,
            "order_mutated": evaluated.order_mutated,
            "evidence": {
                "feed_ready": feed_ready,
                "quote_fresh": quote_fresh,
                "market_data_status": market_readiness["status"],
                "risk_policy_approved": _risk_policy_allows_order(approved_risk, order),
                "cost_policy_approved": _current_approved_policy(symbol_costs) is not None,
                "market_rules_approved": _market_rules_are_current(symbol_rules, snapshot.captured_at),
                "accounting_ready": False,
            },
        }
        paper_evaluations.append(evaluation)
        paper_orders.append({
            "order_id": order["order_id"],
            "symbol": symbol,
            "side": order["side"],
            "trade_action": order["trade_action"],
            "order_type": order["order_type"],
            "quantity": str(order["quantity"]),
            "stop_price": str(order["stop_price"]),
            "limit_price": str(order["limit_price"]) if order["limit_price"] is not None else None,
            "status": order["status"],
            "version": order["lifecycle_version"],
            "created_at": order["created_at"],
            "decision": "READ",
            "execution_authorized": False,
            "paper_evaluation": evaluation,
        })

    risk_policy = {
        "latest": latest_risk,
        "approved": approved_risk,
        "execution_authorized": False,
    }
    return json.dumps(
        {
            "mode": engine.mode.value,
            "engine_status": engine.status.value,
            "live_trading_enabled": engine.live_trading_enabled,
            "connected": engine.connected,
            "wallet": wallet,
            "market_data_status": market["feed_health"]["status"],
            "market_data": market,
            "analysis_status": analysis["status"],
            "analysis": analysis,
            "technical_analysis": latest_technical_analysis,
            "multitimeframe_analysis": multitimeframe_analysis,
            "multitimeframe_coordination": multitimeframe_coordination,
            "session_vwap": latest_session_vwap,
            "market_rules": market_rules,
            "cost_policy": cost_policy,
            "risk_policy": risk_policy,
            "paper_orders": paper_orders,
            "paper_evaluations": paper_evaluations,
            "message": "Evaluación PAPER solo informativa; contabilidad incompleta y ejecución no implementada.",
        },
        separators=(",", ":"),
        sort_keys=True,
    )


def create_paper_wallet(private_data_dir: str, initial_balance: str) -> str:
    """Create the user's explicitly chosen virtual USDT starting balance."""
    store = SQLitePaperStore(_store_path(private_data_dir))
    portfolio = store.create_portfolio(
        initial_balance,
        idempotency_key="android-paper-wallet-initial-0001",
    )
    return json.dumps(
        {
            "status": "READY",
            "currency": portfolio.currency,
            "balance": str(portfolio.ledger_balance),
            "ledger_entries": portfolio.ledger_entries,
        },
        separators=(",", ":"),
        sort_keys=True,
    )



def _order_dict(order) -> dict[str, object]:
    return {
        "order_id": order.order_id,
        "symbol": order.symbol,
        "side": order.side,
        "trade_action": order.trade_action,
        "order_type": order.order_type,
        "quantity": str(order.quantity),
        "stop_price": str(order.stop_price),
        "limit_price": str(order.limit_price) if order.limit_price is not None else None,
        "status": order.status,
        "version": order.version,
        "created_at": order.created_at,
        "decision": order.decision,
        "execution_authorized": False,
    }


def create_paper_order(
    private_data_dir: str,
    symbol: str,
    order_type: str,
    quantity: str,
    stop_price: str,
    idempotency_key: str,
    limit_price: str | None = None,
) -> str:
    """Persist a BUY/LONG PAPER intent; this never reserves cash or executes."""
    request = CreatePaperOrder(
        symbol=symbol,
        side="LONG",
        trade_action="BUY",
        order_type=order_type,
        quantity=Decimal(quantity),
        stop_price=Decimal(stop_price),
        limit_price=Decimal(limit_price) if limit_price is not None else None,
        idempotency_key=idempotency_key,
    )
    order = SQLitePaperOrderStore(_store_path(private_data_dir)).create(request)
    return json.dumps(_order_dict(order), separators=(",", ":"), sort_keys=True)


def list_paper_orders(private_data_dir: str) -> str:
    orders = SQLitePaperOrderStore(_store_path(private_data_dir)).list_orders()
    return json.dumps(
        [_order_dict(order) for order in orders],
        separators=(",", ":"),
        sort_keys=True,
    )


def cancel_paper_order(private_data_dir: str, order_id: str, idempotency_key: str) -> str:
    """Cancel only an AWAITING_PRICE intent; lifecycle and audit event are atomic."""
    order = SQLitePaperOrderStore(_store_path(private_data_dir)).cancel(
        order_id, CancelPaperOrder(idempotency_key=idempotency_key)
    )
    return json.dumps(_order_dict(order), separators=(",", ":"), sort_keys=True)



def fetch_and_store_market_ticker(private_data_dir: str, symbol: str = "BTCUSDT") -> str:
    """Fetch one public ticker, persist it, and record durable feed health."""
    market_store = SQLiteMarketDataStore(_store_path(private_data_dir))
    try:
        quote = json.loads(fetch_public_ticker_json(symbol))
        persistence_status = market_store.save_quote(quote)
        snapshot = market_store.snapshot(symbol)
        return json.dumps(
            {
                "status": quote["status"],
                "persistence_status": persistence_status,
                "latest_quote": snapshot["latest_quote"],
                "feed_health": snapshot["feed_health"],
                "message": "Cotización validada y estado local actualizado.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )
    except Exception as exc:
        # Store only the exception class, not raw network text or sensitive data.
        market_store.record_failure(symbol, type(exc).__name__)
        snapshot = market_store.snapshot(symbol)
        return json.dumps(
            {
                "status": "ERROR",
                "persistence_status": "NOT_SAVED",
                "latest_quote": snapshot["latest_quote"],
                "feed_health": snapshot["feed_health"],
                "error_code": type(exc).__name__,
                "message": "No se pudo obtener una cotización válida. Se conserva el último dato guardado.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )


def _save_analysis_for_task(store, result, task_id: str, connection):
    saved = store.save(result, task_id=task_id, connection=connection)
    if saved.get("task_id") != task_id:
        raise ValueError("El análisis no es nuevo; no puede completar esta tarea.")
    return saved


def _save_analysis_batch_for_task(store, snapshots, *, capture_id, captured_at, task_id, connection):
    saved = store.save_batch(
        snapshots, capture_id=capture_id, captured_at=captured_at,
        task_id=task_id, connection=connection,
    )
    if any(item.get("task_id") != task_id for item in saved):
        raise ValueError("La captura multitemporal no quedó vinculada a esta tarea.")
    return saved


def fetch_and_analyze_market_history(
    private_data_dir: str,
    symbol: str = "BTCUSDT",
    interval: str = "1m",
    limit: int = 500,
    request_id: str | None = None,
) -> str:
    """Track a public OHLCV download and its technical-analysis calculation."""
    store = SQLiteTechnicalAnalysisStore(_store_path(private_data_dir))
    task_store = SQLiteLocalTaskStore(_store_path(private_data_dir))
    if request_id is not None and (not isinstance(request_id, str) or not 8 <= len(request_id) <= 128):
        raise ValueError("Identificador de solicitud no válido.")
    task = task_store.create_task(
        "TECHNICAL_ANALYSIS",
        idempotency_key=f"technical-analysis:{request_id or uuid4().hex}",
    )
    if task.status != "PENDING":
        return json.dumps({
            "status": task.status, "task_status": task.status,
            "task_id": task.task_id,
            "message": "Esta solicitud ya existe; no se repitió el análisis automáticamente.",
            "execution_authorized": False,
        }, separators=(",", ":"), sort_keys=True)
    task_store.start_task(task.task_id)
    try:
        dataset = fetch_public_ohlcv(symbol=symbol, interval=interval, limit=limit)
        task_store.save_checkpoint(
            task.task_id,
            {"phase": "DATA_DOWNLOADED", "symbol": symbol, "interval": interval},
        )
        result = calculate_technical_indicators(dataset)
        task_store.save_checkpoint(
            task.task_id,
            {"phase": "INDICATORS_CALCULATED", "symbol": symbol, "interval": interval},
        )
        saved, _completed = task_store.complete_with_result(
            task.task_id,
            lambda connection: _save_analysis_for_task(
                store, result, task.task_id, connection
            ),
        )
        return json.dumps(
            {
                "status": "READY", "task_status": "COMPLETED",
                "analysis": saved,
                "task_id": task.task_id,
                "message": "Historial público validado; indicadores calculados y guardados localmente.",
                "execution_authorized": False,
            },
            separators=(",", ":"),
            sort_keys=True,
        )
    except Exception as exc:
        task_status = "RUNNING"
        try:
            task_status = task_store.fail_task(
                task.task_id, error_code=type(exc).__name__
            ).status
        except Exception:
            # If persistence itself failed, inspect the durable state if possible.
            try:
                task_status = task_store.get_task(task.task_id).status
            except Exception:
                pass
        previous = store.snapshot(symbol, interval)
        return json.dumps(
            {
                "status": "ERROR", "task_status": task_status,
                "analysis": previous,
                "task_id": task.task_id,
                "error_code": type(exc).__name__,
                "message": "No se pudo completar un nuevo análisis. Se conserva el último análisis local válido.",
                "execution_authorized": False,
            },
            separators=(",", ":"),
            sort_keys=True,
        )


def fetch_and_analyze_market_history_multi_interval(
    private_data_dir: str,
    symbol: str = "BTCUSDT",
    limit: int = 500,
    request_id: str | None = None,
) -> str:
    """Track one coordinated public five-timeframe technical-analysis batch."""
    store = SQLiteTechnicalAnalysisStore(_store_path(private_data_dir))
    task_store = SQLiteLocalTaskStore(_store_path(private_data_dir))
    if request_id is not None and (not isinstance(request_id, str) or not 8 <= len(request_id) <= 128):
        raise ValueError("Identificador de solicitud no válido.")
    task = task_store.create_task(
        "TECHNICAL_ANALYSIS",
        idempotency_key=f"multitimeframe-analysis:{request_id or uuid4().hex}",
    )
    if task.status != "PENDING":
        return json.dumps({
            "status": task.status, "task_status": task.status,
            "task_id": task.task_id,
            "message": "Esta solicitud ya existe; no se repitió el análisis multitemporal automáticamente.",
            "execution_authorized": False,
        }, separators=(",", ":"), sort_keys=True)
    task_store.start_task(task.task_id)
    try:
        datasets = fetch_public_ohlcv_multi_interval(
            symbol=symbol, intervals=("1m", "5m", "15m", "1h", "4h"), limit=limit
        )
        if len(datasets) != 5:
            raise ValueError("La captura multitemporal está incompleta.")
        captured_at = datasets[0].manifest.captured_at
        if any(dataset.manifest.captured_at != captured_at for dataset in datasets):
            raise ValueError("Los intervalos no comparten la misma captura.")
        task_store.save_checkpoint(
            task.task_id,
            {"phase": "DATA_DOWNLOADED", "symbol": symbol, "intervals": ["1m", "5m", "15m", "1h", "4h"]},
        )
        snapshots = tuple(calculate_technical_indicators(dataset) for dataset in datasets)
        task_store.save_checkpoint(
            task.task_id,
            {"phase": "INDICATORS_CALCULATED", "symbol": symbol, "intervals": ["1m", "5m", "15m", "1h", "4h"]},
        )
        captured_at_text = captured_at.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
        saved, _completed = task_store.complete_with_result(
            task.task_id,
            lambda connection: _save_analysis_batch_for_task(
                store, snapshots, capture_id=uuid4().hex,
                captured_at=captured_at_text, task_id=task.task_id,
                connection=connection,
            ),
        )
        return json.dumps(
            {
                "status": "READY", "task_status": "COMPLETED",
                "symbol": symbol,
                "capture_id": saved[0]["capture_id"],
                "captured_at": saved[0]["captured_at"],
                "intervals": saved,
                "task_id": task.task_id,
                "execution_authorized": False,
                "message": "Las cinco temporalidades se calcularon y guardaron como un único lote PAPER.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )
    except Exception as exc:
        task_status = "RUNNING"
        try:
            task_status = task_store.fail_task(
                task.task_id, error_code=type(exc).__name__
            ).status
        except Exception:
            # If persistence itself failed, inspect the durable state if possible.
            try:
                task_status = task_store.get_task(task.task_id).status
            except Exception:
                pass
        previous = store.snapshot_batch(symbol) if _store_path(private_data_dir).exists() else {
            "symbol": symbol, "status": "INCOMPLETE", "capture_id": None,
            "captured_at": None, "intervals": (None, None, None, None, None),
            "missing_intervals": ("1m", "5m", "15m", "1h", "4h"), "stale_intervals": (),
        }
        return json.dumps(
            {
                "status": "ERROR", "task_status": task_status,
                "batch": _snapshot_json_value(previous),
                "task_id": task.task_id,
                "error_code": type(exc).__name__,
                "execution_authorized": False,
                "message": "No se pudo completar la captura multitemporal; no se guardó ningún lote parcial.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )


def fetch_and_store_session_vwap(private_data_dir: str, symbol: str = "BTCUSDT") -> str:
    """Fetch, validate, calculate and persist one complete public UTC-session VWAP."""
    store = SQLiteSessionVWAPStore(_store_path(private_data_dir))
    try:
        dataset = fetch_public_ohlcv_session(symbol=symbol)
        result = calculate_session_vwap(dataset)
        expected_count = int(
            (dataset.manifest.requested_end - dataset.manifest.requested_start).total_seconds()
            // 60
        )
        saved = store.save_result(
            result,
            captured_at=dataset.manifest.captured_at,
            expected_count=expected_count,
        )
        return json.dumps(
            {
                "status": "READY",
                "session_vwap": saved,
                "execution_authorized": False,
                "message": "Sesión UTC completa validada; VWAP calculado y guardado localmente.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )
    except Exception as exc:
        # Without a trusted server-time/session manifest, do not persist a fabricated
        # INCOMPLETE/ERROR row or replace the last known record with partial data.
        return json.dumps(
            {
                "status": "ERROR",
                "session_vwap": None,
                "error_code": type(exc).__name__,
                "execution_authorized": False,
                "message": "No se pudo completar la sesión VWAP; no se guardó ningún resultado parcial.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )



def fetch_and_store_public_market_rules(private_data_dir: str, symbol: str = "BTCUSDT") -> str:
    """Capture public Binance Spot filters into a versioned DRAFT/PENDING snapshot."""
    store = SQLiteMarketRulesStore(_store_path(private_data_dir))
    try:
        rule = fetch_public_spot_market_rule(symbol)
        saved = store.save(rule)
        return json.dumps(
            {
                "status": "SAVED",
                "rule": saved,
                "message": "Reglas públicas capturadas y guardadas como borrador pendiente; no están aprobadas.",
                "execution_authorized": False,
            },
            separators=(",", ":"),
            sort_keys=True,
        )
    except Exception as exc:
        previous = store.latest(symbol) if symbol.endswith("USDT") else None
        return json.dumps(
            {
                "status": "ERROR",
                "rule": previous,
                "error_code": type(exc).__name__,
                "message": "No se pudieron actualizar las reglas. Se conserva la última versión local.",
                "execution_authorized": False,
            },
            separators=(",", ":"),
            sort_keys=True,
        )



def validate_paper_market_rules(private_data_dir: str, rule_id: str) -> str:
    """Validate one fresh latest public market-rule snapshot for PAPER review."""
    store = SQLiteMarketRulesStore(_store_path(private_data_dir))
    try:
        rule = store.validate(rule_id)
        return json.dumps(
            {
                "status": "VALIDATED",
                "rule": rule,
                "execution_authorized": False,
                "message": "Reglas verificadas y listas para revisión humana; todavía no están aprobadas ni autorizan reservas.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )
    except Exception as exc:
        return json.dumps(
            {
                "status": "ERROR",
                "rule": store.latest("BTCUSDT"),
                "error_code": type(exc).__name__,
                "execution_authorized": False,
                "message": "No se pudieron validar las reglas; no se modificó su estado.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )


def approve_paper_market_rules(
    private_data_dir: str,
    rule_id: str,
    approved_by: str,
    approval_reason: str,
) -> str:
    """Approve one validated latest market-rule snapshot with explicit audit fields."""
    store = SQLiteMarketRulesStore(_store_path(private_data_dir))
    try:
        rule = store.approve(
            rule_id, approved_by=approved_by, approval_reason=approval_reason
        )
        return json.dumps(
            {
                "status": rule["status"],
                "rule": rule,
                "execution_authorized": False,
                "message": "Reglas aprobadas y auditadas para PAPER; esto no autoriza reservas ni ejecución.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )
    except Exception as exc:
        return json.dumps(
            {
                "status": "ERROR",
                "rule": store.latest("BTCUSDT"),
                "error_code": type(exc).__name__,
                "execution_authorized": False,
                "message": "No se pudieron aprobar las reglas de mercado.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )



def approve_paper_cost_policy(
    private_data_dir: str,
    policy_id: str,
    approved_by: str,
    approval_reason: str,
) -> str:
    """Approve one local cost-policy draft only after an explicit user confirmation."""
    store = SQLiteCostPolicyStore(_store_path(private_data_dir))
    try:
        policy = store.approve(
            policy_id, approved_by=approved_by, approval_reason=approval_reason
        )
        return json.dumps(
            {
                "status": policy["status"],
                "policy": policy,
                "execution_authorized": False,
                "message": "Política aprobada y versionada para PAPER; esto todavía no autoriza reservas ni ejecución.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )
    except Exception as exc:
        return json.dumps(
            {
                "status": "ERROR",
                "policy": store.latest("BTCUSDT"),
                "error_code": type(exc).__name__,
                "execution_authorized": False,
                "message": "No se pudo aprobar la política de costes.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )


def create_paper_cost_policy_draft(
    private_data_dir: str,
    symbol: str,
    fee_rate: str,
    slippage_buffer_rate: str,
) -> str:
    """Persist user-entered fractional cost rates as a DRAFT; never approve."""
    store = SQLiteCostPolicyStore(_store_path(private_data_dir))
    try:
        policy = store.create_draft(symbol, Decimal(fee_rate), Decimal(slippage_buffer_rate))
        return json.dumps(
            {
                "status": "DRAFT",
                "policy": policy,
                "execution_authorized": False,
                "message": "Política de costes guardada como borrador; todavía no está aprobada.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )
    except Exception as exc:
        previous = store.latest(symbol) if isinstance(symbol, str) and symbol.endswith("USDT") else None
        return json.dumps(
            {
                "status": "ERROR",
                "policy": previous,
                "error_code": type(exc).__name__,
                "execution_authorized": False,
                "message": "No se pudo guardar el borrador de costes.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )
