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
        // Previous .test2 APK used versionCode 2; increment to allow an update.
        versionCode = 3
        versionName = "0.1.2"
        // Keep this diagnostic build separate from any installed stable app.
        applicationIdSuffix = ".test2"
        versionNameSuffix = "-diagnostic"

        // Python 3.11 supports both ARM ABIs. Include both so the APK can
        // install on 64-bit and 32-bit Android userspace devices.
        ndk {
            abiFilters += setOf("arm64-v8a", "armeabi-v7a")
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
