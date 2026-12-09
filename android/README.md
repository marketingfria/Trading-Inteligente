# Trading Inteligente — Android compatibility prototype

This is a diagnostic Android host, not yet a trading application.

## Toolchain

- Android Gradle Plugin 8.13.0; Gradle 8.13
- Kotlin 2.3.0; Chaquopy 17.2.0
- Embedded CPython 3.11
- Android minSdk 24, targetSdk 35, compileSdk 36
- ABIs: arm64-v8a and armeabi-v7a

## Build and artifact

GitHub Actions builds a debug APK and publishes it as an artifact. The
diagnostic package uses application ID
`com.marketingfria.tradinginteligente.test2`, so it installs alongside the
existing application without replacing its package or app-private data.
A successful cloud build is not proof of on-device compatibility.

## Compatibility probe

Open **Trading Inteligente - Prueba** and press **Comprobar motor Python**.
The probe checks:

- CPython and the existing `trading_engine` package;
- Ed25519 sign/verify and SQLite trusted-key persistence;
- persistent anti-replay behavior and security-store fingerprints across
  separate app processes;
- SQLAlchemy + SQLite create/write/close/reopen/read;
- imports and basic service calls for the shared backend application runtime:
  portfolio creation, informational risk assessment, and creation of a
  non-executable PAPER order intent.

The application-runtime probe uses an isolated in-memory SQLite database. It
creates no cash reservation, fill, position, network connection, or exchange
order. It must not be interpreted as a complete PAPER trading cycle.

If persistence reports pending, force-stop the diagnostic app, reopen it, and
run the check again. A persistence PASS requires a new process to observe the
same trusted-key and anti-replay records.

## Explicit limitations

- No Foreground Service or autonomous trading loop.
- No live Binance feed or private exchange credentials.
- No order matching, fills, P&L, or real trading.
- The smoke probe does not replace process-death and actual device-reboot tests.
- No APK is considered device-validated until installed and exercised on the
  target phone.
- PAPER remains stopped by default; live trading is not implemented.
