allprojects {
    repositories {
        google()
        mavenCentral()
    }
}

val newBuildDir: Directory =
    rootProject.layout.buildDirectory
        .dir("../../build")
        .get()
rootProject.layout.buildDirectory.value(newBuildDir)

// Use the installed Android SDK Build-Tools 35.0.1 (contract F9-1).
subprojects {
    pluginManager.withPlugin("com.android.base") {
        (extensions.getByName("android") as com.android.build.gradle.BaseExtension)
            .buildToolsVersion("35.0.1")
    }
}

subprojects {
    val newSubprojectBuildDir: Directory = newBuildDir.dir(project.name)
    project.layout.buildDirectory.value(newSubprojectBuildDir)
}
subprojects {
    project.evaluationDependsOn(":app")
}

tasks.register<Delete>("clean") {
    delete(rootProject.layout.buildDirectory)
}
