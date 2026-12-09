# Trading Inteligente — Android prototype

This is a minimal native Kotlin host for the existing Python engine. It is
intentionally a compatibility prototype, not a trading application.

## Toolchain

- Android Gradle Plugin 8.13.0
- Gradle 8.13
- Kotlin 2.3.0
- Chaquopy 17.2.0
- Embedded CPython 3.11
- Android minSdk 24, targetSdk 35, compileSdk 36
- ABIs: `arm64-v8a` and `armeabi-v7a`

The versions are selected from the current compatibility tables:
Chaquopy 17.2 supports AGP 7.3–9.5 and requires API 24 or newer. Kotlin 2.3.0
supports AGP through 8.13.0. Gradle 8.13 is the minimum for AGP 8.13.

## Build

From this directory, with JDK 17 and Android SDK platform 36 installed:

```bash
gradle :app:assembleDebug
```

The GitHub Actions workflow uses Android SDK setup v4.0.2, builds the debug APK and publishes it as an
artifact. A successful cloud build is not proof of on-device compatibility.

## On-device check

Install the debug APK on an ARM64 Android device. Open the app and press
**Comprobar motor Python**. The probe checks:

- import of the existing `trading_engine` package;
- safe initial engine state;
- Ed25519 sign/verify;
- persistence and reload of a public trusted key in app-private SQLite;
- anti-replay rejection using a second store instance.

The signing key is generated ephemerally for the probe and is not stored.
No Binance connection, API credentials, network permission, order placement,
or trading cycle is included.

## Important limits

- This prototype does not implement a Foreground Service.
- It does not connect the portfolio, risk or PAPER order services to Android.
- The smoke probe is not a substitute for testing process death and actual
  device reboot.
- No APK is considered device-validated until installed and exercised on the
  target phone.
- PAPER remains stopped by default; live trading is not implemented here.
