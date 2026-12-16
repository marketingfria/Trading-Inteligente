import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

val releaseKeystorePath = System.getenv("ANDROID_RELEASE_KEYSTORE_PATH")

android {
    namespace = "com.marketingfria.tradinginteligente"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.marketingfria.tradinginteligente"
        minSdk = 24
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.2"

        // Python 3.11 supports both ARM ABIs. Include both so the APK can
        // install on 64-bit and 32-bit Android userspace devices.
        ndk {
            abiFilters += setOf("arm64-v8a", "armeabi-v7a")
        }
    }

    signingConfigs {
        if (!releaseKeystorePath.isNullOrBlank()) {
            create("release") {
                storeFile = file(releaseKeystorePath)
                storePassword = System.getenv("ANDROID_RELEASE_STORE_PASSWORD")
                keyAlias = System.getenv("ANDROID_RELEASE_KEY_ALIAS")
                keyPassword = System.getenv("ANDROID_RELEASE_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        getByName("debug") {
            // Keep the diagnostic app separate from the stable release app.
            applicationIdSuffix = ".test3"
            versionNameSuffix = "-diagnostic"
        }
        getByName("release") {
            // A permanent, distinct package lets users install Release beside
            // older diagnostic builds and migrate verified SQLite backups.
            applicationIdSuffix = ".release"
            versionNameSuffix = "-release"
            isMinifyEnabled = false
            isShrinkResources = false
            if (!releaseKeystorePath.isNullOrBlank()) {
                signingConfig = signingConfigs.getByName("release")
            }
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
