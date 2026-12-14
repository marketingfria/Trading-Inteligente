# Trading Inteligente — Android prototype

This is a minimal native Kotlin host for the Python engine. It is a compatibility
prototype, not a complete trading application.

## Toolchain

- Android Gradle Plugin 8.13.0; Gradle 8.13
- Kotlin 2.3.0; Chaquopy 17.2.0
- Embedded CPython 3.11
- Android minSdk 24, targetSdk 35, compileSdk 36
- ABIs: `arm64-v8a` and `armeabi-v7a`

## Build and artifact

GitHub Actions builds a debug APK and publishes it as an artifact. The current
diagnostic package uses application ID
`com.marketingfria.tradinginteligente.test3`, so it installs alongside the
older `.test2` app. Do not uninstall `.test2` or clear its data.
A successful cloud build is not proof of on-device compatibility.

## On-device compatibility probe

Open the diagnostic app and press **Comprobar motor Python**. The probe runs
off the UI thread and checks:

- CPython import and safe initial engine state;
- portable domain contracts without Pydantic/FastAPI;
- SQLAlchemy + SQLite create/write/close/reopen/read;
- Ed25519 sign/verify and trusted-key persistence;
- anti-replay rejection, including a receipt persisted by a previous app process;
- process-restart marker and persisted security-store records.

The first run seeds the persistent test records and may report
`PENDING_RESTART`. Force-stop the diagnostic app, reopen it, and run the
check again. A later process must observe the existing records and reject
re-use of a previously stored anti-replay identity.

The probe does not run the shared backend application services because their
current DTO imports still depend on Pydantic/FastAPI. It creates no cash
reservation, fill, position, network connection, exchange order or trading
cycle.

## Explicit limitations

- No Foreground Service or autonomous trading loop.
- No live Binance feed or private exchange credentials.
- No order matching, fills, P&L, or real trading.
- The smoke probe does not replace process-death and actual device-reboot tests.
- No APK is considered device-validated until installed and exercised on the
  target phone.
- PAPER remains stopped by default; live trading is not implemented.
