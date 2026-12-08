# Android compatibility notes for the Python engine

Status: candidate dependency configuration; **not yet device-validated**.

## Current findings

- The engine package requires Python 3.11 or newer and currently depends on
  `cryptography>=42,<47`.
- The engine uses Ed25519 for trusted-source signatures and authenticated
  dataset verification. Do not remove or weaken this verification to make an
  Android build succeed.
- Chaquopy 17.2 supports CPython 3.11 and Android API level 24 or newer.
- Chaquopy's Android package index currently lists
  `cryptography 42.0.8` wheels for CPython 3.11, Android API 24, including
  `arm64-v8a` and `armeabi-v7a`.
- The same index lists `cffi 1.17.1` wheels for CPython 3.11 and those ABIs.
- This provides a plausible compatible dependency set, not proof that the
  complete app will build or that Ed25519 works correctly on the target phone.

## Android-only pins

The file `engine/requirements-android.txt` pins the Android candidate versions.
It must only be used by the embedded Android build. Do not replace the normal
server dependency range in `engine/pyproject.toml` with these pins.

Initial target for a future Android build:
- Chaquopy: 17.2.x
- Embedded Python: 3.11
- Android minimum SDK: 24
- First ABI to validate: `arm64-v8a`
- Crypto package: `cryptography==42.0.8`
- Native binding: `cffi==1.17.1`

## Required validation before adoption

1. Build the Android debug APK with the pinned requirements.
2. Install it on the actual target device and verify that the native modules load.
3. Run Ed25519 sign/verify tests, including rejection of a modified message and
   an invalid signature.
4. Run the trusted-key and replay-protection SQLite tests against app-private
   persistent storage.
5. Confirm that app restart preserves the security registries and that no
   secret/private signing key is bundled in the APK.
6. Measure startup time, memory use, APK size and background battery use.

Until these checks pass, Android embedded Python remains a candidate path.
The backend/PAPER runtime remains the authoritative operating implementation.
No live trading, exchange credentials, or real orders are enabled by this note.

## References

- Chaquopy Android setup and supported Python versions:
  https://chaquo.com/chaquopy/doc/current/android.html
- Chaquopy version and minimum SDK matrix:
  https://chaquo.com/chaquopy/doc/current/versions.html
- Chaquopy Android cryptography wheels:
  https://chaquo.com/pypi-13.1/cryptography/
- Chaquopy Android cffi wheels:
  https://chaquo.com/pypi-13.1/cffi/
