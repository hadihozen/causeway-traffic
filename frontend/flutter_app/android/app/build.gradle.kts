import java.util.Properties

plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// Release signing (Phase 12, contract A1).
//
// The key file is a Java properties file with the keys storeFile,
// storePassword, keyAlias and keyPassword (see android/key.properties.example).
// It is the file named by the environment variable CAUSEWAY_KEY_PROPERTIES
// (a full path) when that is set, otherwise android/key.properties (ignored
// by Git). A relative storeFile is read from the folder of the key file.
// Without a usable key file a release build FAILS (task checkReleaseSigning).
// Debug and profile builds do not need a key. No value of the key file is
// ever printed: a problem names the key, never its value or a path.
val releaseSigningMessage =
    "Release signing is not configured. Create android/key.properties " +
        "(see android/key.properties.example) or set CAUSEWAY_KEY_PROPERTIES " +
        "to its full path. The debug key is never used for a release build."
val releaseKeyNames = listOf("storeFile", "storePassword", "keyAlias", "keyPassword")
val releaseKeyPath: String? =
    providers.environmentVariable("CAUSEWAY_KEY_PROPERTIES").orNull?.takeIf { it.isNotBlank() }
val releaseKeyFile: File =
    if (releaseKeyPath != null) file(releaseKeyPath) else rootProject.file("key.properties")
val releaseKey = Properties()
var releaseStoreFile: File? = null
val releaseKeyProblem: String? =
    run {
        if (!releaseKeyFile.isFile) {
            return@run "the key file does not exist."
        }
        releaseKeyFile.inputStream().use { releaseKey.load(it) }
        val missing = releaseKeyNames.filter { releaseKey.getProperty(it).isNullOrBlank() }
        if (missing.isNotEmpty()) {
            return@run "the key file has no value for: ${missing.joinToString(", ")}."
        }
        val named = File(releaseKey.getProperty("storeFile").trim())
        val store = if (named.isAbsolute) named else File(releaseKeyFile.absoluteFile.parentFile, named.path)
        if (!store.isFile) {
            return@run "the file named by the key storeFile does not exist."
        }
        releaseStoreFile = store
        null
    }

android {
    namespace = "fyp.causeway.causeway_traffic"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
        isCoreLibraryDesugaringEnabled = true
    }

    defaultConfig {
        // The application id of the Causeway Traffic app (contract SC9-3).
        applicationId = "fyp.causeway.causeway_traffic"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        // Uses the version code from pubspec.yaml. When using split APKs, 1000 * ABI_VERSION
        // is added automatically by Flutter. (https://developer.android.com/studio/build/configure-apk-splits#configure-APK-versions)
        // You can force using the value of versionCode by specifying the `-P force-version-code-ignoring-abi=true`
        // flag during build.
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    signingConfigs {
        if (releaseKeyProblem == null) {
            create("release") {
                storeFile = releaseStoreFile
                storePassword = releaseKey.getProperty("storePassword")
                keyAlias = releaseKey.getProperty("keyAlias").trim()
                keyPassword = releaseKey.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            // Signed only with the key of the key file (contract A1). Without
            // one, checkReleaseSigning stops the build before anything is built.
            if (releaseKeyProblem == null) {
                signingConfig = signingConfigs.getByName("release")
            }
        }
    }
}

// Fails a release build that has no usable key file. Only plain values are
// captured, so the task also works with Gradle's configuration cache.
val checkReleaseSigning =
    tasks.register("checkReleaseSigning") {
        group = "verification"
        description = "Fails when release signing is not configured (contract A1)."
        val problem = releaseKeyProblem
        val message = releaseSigningMessage
        doLast {
            if (problem != null) {
                throw GradleException("$message Problem: $problem")
            }
        }
    }

tasks.matching { it.name == "preReleaseBuild" }.configureEach {
    dependsOn(checkReleaseSigning)
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}

dependencies {
    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.1.4")
}
