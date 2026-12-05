from app.schemas.system import SystemStatus


def get_system_status() -> SystemStatus:
    """Devuelve un estado conservador hasta conectar el motor real."""
    return SystemStatus(
        status="STOPPED",
        mode="PAPER",
        live_trading_enabled=False,
        engine_connected=False,
        message="Sistema inicializado. El motor todavía no está conectado.",
    )
