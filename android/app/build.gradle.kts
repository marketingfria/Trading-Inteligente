import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

android {
    namespace = "com.marketingfria.tradinginteligente"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.marketingfria.tradinginteligente"
        minSdk = 24
        targetSdk = 35
        versionCode = 2
        versionName = "0.1.1-test"
        ndk {
            abiFilters += setOf("arm64-v8a", "armeabi-v7a")
        }
    }

    // New parallel diagnostic package: does not replace either installed app.
    // CI caches the debug keystore so later APKs keep the same signing identity.
    buildTypes {
        getByName("debug") {
            applicationIdSuffix = ".test2"
            versionNameSuffix = "-stable"
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_17)
    }
}

chaquopy {
    defaultConfig {
        version = "3.11"
        pip {
            install("-r", "../../engine/requirements-android.txt")
        }
    }
    sourceSets {
        getByName("main") {
            srcDir("../../engine")
            exclude("tests/**")
        }
    }
}
