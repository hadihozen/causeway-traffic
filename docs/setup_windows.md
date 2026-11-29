# Windows Setup Guide (Phase 1)

This guide installs every tool the stack needs on the development PC and checks each one, ending with a script. The backend side is proven by a real package install and a database start. The mobile side is checked with `flutter doctor`; a first real build is the optional smoke test in section 9.9. `DEVELOPMENT_STATUS.md`, the progress log this guide tells you to write in, is at the project root. It is written for one PC, as it was scanned on 11 November 2026. Names and versions come from [architecture.md](architecture.md); if this guide and that file disagree, `architecture.md` wins.

**Every install is your action.** Nothing in this repository installs software. Each `winget install`, each download, each licence you accept and each Windows setting you change is something you do yourself, after reading what it does. `scripts/check_env.ps1` only reads the system.

**Nothing below has been run yet.** The tools are not installed, so the commands could not be tested on this PC. That is why every step ends with a check. If a check does not give the expected kind of output, stop and read section 14.

| Label used in this guide | Meaning |
|---|---|
| Verified | Checked against a primary source on 2026-11-11 (versions, winget IDs, download pages, requirements). Sources are in `docs/research_notes.md`. |
| Measured | Read from this PC on 2026-11-11, by the scan or by running `scripts/check_env.ps1`. |
| Unverified | Not established by the research and not run on this PC. The step says how you will find out. |

Everyday commands of the tools (`git`, `py`, `pip`, `docker`, `wsl`, `flutter`, `adb`, `code`) and menu names inside the applications are written from general knowledge of those tools. Treat them as unverified until the check after them passes.

## 1. This PC today

Status column: measured on 2026-11-11.

| Tool | Need | Status on this PC | Action | Section |
|---|---|---|---|---|
| winget | Helper | Available | Use it for the installs | 2 |
| Git | Compulsory | Not installed | Install | 3 |
| VS Code | Compulsory | Not installed | Install, then add the extensions | 4 |
| Python 3.13 | Compulsory | Not installed. `python` is only the Microsoft Store placeholder (0 bytes). The `py` launcher exists but reports "No installed Pythons found!" | Install 3.13, create `.venv`, install the requirement files | 5 |
| WSL 2 | Compulsory (Docker needs it) | Present. WSL 2.5.7, default version 2, hypervisor present | Nothing | 6 |
| Docker Desktop | Compulsory | Not installed | Install with the WSL 2 backend | 6 |
| PostgreSQL 18 | Compulsory, as a container | No native server, `psql` or pgAdmin installed | No native install. It runs from `docker-compose.yml` | 7 |
| pgAdmin 4 | Recommended | Not installed | Install | 7 |
| Flutter SDK | Compulsory | 3.27.2 at `C:\Flutter\src\flutter`, on PATH, a Git checkout on branch `stable`. Outdated: the project is pinned to 3.47.9 | Upgrade, after Git is installed | 8 |
| Dart SDK | Compulsory | 3.6.1, bundled with Flutter | Updated by the Flutter upgrade. Never installed separately | 8 |
| Android Studio | Compulsory | 2024.2 at `C:\Program Files\Android\Android Studio`, bundled JBR 21 | Update to the current stable release | 9 |
| Android SDK | Compulsory | At `%LOCALAPPDATA%\Android\Sdk`: platform `android-35`, build-tools 35.0.1, command-line tools. Licences not accepted. `adb` not on PATH. `ANDROID_HOME` not set | Add API 36 and the SDK tools, accept the licences, put `platform-tools` on PATH | 9 |
| Android emulator | Compulsory unless you test on a phone | No virtual device created | Create one, or connect a phone | 9 |
| Jupyter | Recommended | Not installed (no Python) | Arrives with `backend/requirements-dev.txt` | 10 |
| Bruno or Postman | Optional | Not installed | Install Bruno if you want it | 11 |
| Java | Not a project tool | Oracle Java 23 on PATH | Nothing. Do not set `JAVA_HOME` (section 9.3) | 9 |
| Node.js | Not needed | Not installed | Nothing | - |

Hardware (measured): Intel Core i5-13500H (12 cores, 16 threads), 15.7 GB RAM, Intel Iris Xe graphics, no NVIDIA GPU. PyTorch is therefore the CPU build. Disk: C: has 254.8 GB free and D: has 6.4 GB. Keep the project, Docker's data and the Android SDK on C:.

## 2. Before you start

- **Terminal.** Use Windows PowerShell 5.1, not as administrator unless a step says so. "Project root" means the folder that contains `docker-compose.yml`.
- **Open a new terminal after every install.** A terminal reads PATH once, when it starts. A tool installed afterwards is "not recognised" until you open a new one.
- **Order.** Follow the sections in order. Git comes before Flutter because `flutter upgrade` needs Git on PATH. WSL 2 comes before Docker Desktop because Docker runs inside it. Python comes before Jupyter because Jupyter is a Python package.
- **winget.** Every winget ID in this guide is verified. The pattern is always the same: look first, then install.

```powershell
winget show -e --id Git.Git
winget install -e --id Git.Git
```

`-e` means "this exact ID", so a similarly named package cannot be installed by mistake. The first use asks you to accept winget's source agreements, and an installer may show a Windows permission prompt. The version numbers quoted here are what winget returned on 2026-11-11. A newer version later is fine, except where a section says the version is pinned. Each tool also has a manual route: its official download page.

## 3. Git

**Purpose:** version control for the project. Flutter also uses Git to upgrade itself and to run `dart`. **Need:** compulsory. **Download page:** https://git-scm.com/install/windows (verified). **winget ID:** `Git.Git` (2.56.0.4 on 2026-11-11, verified).

```powershell
winget install -e --id Git.Git
```

Manual route: download the installer from the page above and accept its defaults. Then, in a new terminal, check it and tell Git who you are. Git writes the name and e-mail into every commit, and anyone who can read the repository can see them, so use an address you are content to show. Replace both placeholders:

```powershell
git --version
git config --global user.name "Your Name"
git config --global user.email "you@example.com"
git config --global --list
```

Expected: a line starting `git version 2.`, then a list containing your two values. Creating the repository and the first commit comes in section 13, after `.env` exists, so that you can confirm it stays out of Git.

## 4. VS Code

**Purpose:** the editor for the backend, the ML scripts, the notebooks and the Flutter app. **Need:** compulsory. **Download page:** https://code.visualstudio.com (taken from the winget manifest; the page itself was not fetched in the research). **winget ID:** `Microsoft.VisualStudioCode` (1.145.2 on 2026-11-11, verified).

```powershell
winget install -e --id Microsoft.VisualStudioCode
```

Manual route: download the Windows installer from the page above and accept its defaults. Check, in a new terminal: `code --version` prints three lines (version, commit, architecture).

**Open the project.** Always open the project root, not a subfolder, because the workspace settings live in `.vscode\` at the root:

```powershell
code .
```

VS Code asks whether you trust the folder. The Python and Flutter extensions only work fully in a trusted folder.

**Extensions.** `.vscode/extensions.json` already lists the recommended extensions, so VS Code offers to install them when the folder opens. You can also type `@recommended` in the Extensions view. The IDs below are copied from that file. They were not checked in the research; an ID that does not exist fails with a clear error when you install it.

| Extension ID | Used for | Need |
|---|---|---|
| `ms-python.python` | Python support: interpreter selection, running, debugging, pytest | Compulsory |
| `charliermarsh.ruff` | Lint and format. The workspace settings name it as the Python formatter | Compulsory |
| `Dart-Code.dart-code`, `Dart-Code.flutter` | Dart and Flutter support, device selection, hot reload (Phase 9) | Compulsory |
| `ms-python.vscode-pylance` | Type checking and completion for Python | Recommended |
| `ms-toolsai.jupyter` | Opening and running notebooks in `ml/notebooks` | Recommended |
| `bierner.markdown-mermaid` | Shows the diagrams in `docs/` in the Markdown preview | Recommended |
| `ms-ossdata.vscode-pgsql` | Browsing PostgreSQL from VS Code (pgAdmin does the same job) | Optional |
| `ms-azuretools.vscode-containers` | A view of Docker containers and volumes. It is a Microsoft container extension (believed to be named "Container Tools"), recommended here in place of the "Docker" extension named in the project brief. Neither the name nor the substitution was checked in the research: if this ID does not install, install the Docker extension from the Extensions view instead and record it | Optional |
| `eamodio.gitlens` | Git history and blame in the editor | Optional |
| `humao.rest-client` | Sending HTTP requests from `.http` files (an alternative to Bruno) | Optional |

Command-line route: `code --install-extension <ID>` for each ID. Check: `code --list-extensions` prints the installed IDs. Because none of the IDs was checked in the research, note any ID that fails to install in `DEVELOPMENT_STATUS.md`.

**Workspace settings.** `.vscode/settings.json` already exists. It points VS Code at `.venv\Scripts\python.exe`, activates the environment in new terminals, runs pytest on `backend/tests`, formats Python with Ruff and Dart on save, and saves files with `\n` line endings. You do not edit it in Phase 1.

**Select the interpreter** (after section 5 has created `.venv`): press `Ctrl+Shift+P`, run "Python: Select Interpreter", choose the entry that ends in `.venv\Scripts\python.exe`. Check: with a Python file open, the status bar shows Python 3.13.x and the name `.venv`.

## 5. Python 3.13 and the virtual environment

**Purpose:** runs the FastAPI backend, the worker, the tests and all ML code. **Need:** compulsory, version 3.13 (`architecture.md` section 4.1). **Download page:** https://www.python.org/downloads/windows/ (verified). **winget ID:** `Python.Python.3.13` (3.13.17 on 2026-11-11, verified).

Why 3.13 and not the newest Python: every pinned package the research checked has a Python 3.13 Windows wheel (verified from package metadata), and 3.13 is the newest version that also supports TensorFlow, the alternative LSTM framework in decision 4 of `architecture.md`. Several pinned packages (torch, scikit-learn, psycopg) publish 3.14 wheels too, but the full set was not checked on 3.14, so 3.13 is the conservative choice. Its cost: Python 3.13 now receives security fixes only, and 3.13.17 is the latest 3.13 release that has a Windows installer (verified).

### 5.1 Install

```powershell
winget install -e --id Python.Python.3.13
```

Manual route: on the page above choose the 64-bit Windows installer for 3.13.17 and keep the option that installs the `py` launcher. Check, in a new terminal:

```powershell
py -0p
py -3.13 --version
```

Expected: a list that includes 3.13 with the path of its `python.exe`, then `Python 3.13.17` (or a later 3.13.x).

### 5.2 `python`, `py`, and the Microsoft Store placeholder

Windows 11 ships a file named `python.exe` in `%LOCALAPPDATA%\Microsoft\WindowsApps`. It is 0 bytes on this PC (measured). It is not Python: it is a shortcut that opens the Microsoft Store. Typing `python` before Python is installed therefore opens the Store or prints nothing.

The `py` launcher is a small program that finds installed Pythons and starts the version you name. `py -3.13` always means "Python 3.13", whatever else is installed. The rule for this project:

- Outside the virtual environment, type `py -3.13`. You need this only once, to create the environment.
- Inside the activated environment, type `python`. It is then the environment's own Python.

Whether the installer also puts `python` on PATH is unverified. The rule above does not depend on it.

### 5.3 Create and activate `.venv`

A virtual environment is a private folder of packages for one project, so this project's pinned versions cannot collide with any other Python work on the PC. The project uses exactly one, at the project root (`architecture.md` section 5).

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**The execution-policy error.** On this PC the second line will fail with "running scripts is disabled on this system". The execution policy is `Restricted` for the machine and not set for your user (measured). `Restricted` stops PowerShell from running any script file, and `Activate.ps1` is a script file. The fix changes the policy for your Windows account only:

```powershell
Get-ExecutionPolicy -List
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

`RemoteSigned` lets scripts created on this PC run and still requires a digital signature on scripts downloaded from the internet. `-Scope CurrentUser` needs no administrator rights and does not touch other accounts. If you prefer to change nothing, skip activation and call the environment's Python by its path: `.\.venv\Scripts\python.exe -m pip ...`.

Check: the prompt starts with `(.venv)`, `python --version` prints `Python 3.13.x`, and `(Get-Command python).Source` ends in `.venv\Scripts\python.exe`.

### 5.4 Install the packages

Three files in `backend/` hold the pins. Refer to them by path; do not copy version numbers out of them.

| File | Contents |
|---|---|
| `backend/requirements.txt` | API runtime: FastAPI, SQLAlchemy, psycopg and the rest. No PyTorch, on purpose |
| `backend/requirements-ml.txt` | The file above plus PyTorch, torchvision, Ultralytics, OpenCV, psutil and scikit-learn. Since Phase 5 the worker (`python -m app.workers.scheduler`) needs this file even with `DETECTION_ENABLED=false`, because it imports OpenCV at start |
| `backend/requirements-dev.txt` | The first file plus pytest, respx, ruff, JupyterLab and ipykernel |

```powershell
python -m pip install --upgrade pip
python -m pip install -r backend\requirements.txt
python -m pip install -r backend\requirements-ml.txt -r backend\requirements-dev.txt
python -m pip check
```

`python -m pip` runs the pip that belongs to the active environment. The small API set is installed first so that a problem in it shows up before the large download. The ML and development sets are then installed in one command so that pip resolves them together.

**PyTorch and the CPU build.** This PC has no NVIDIA GPU, so the CUDA build would be dead weight. `requirements-ml.txt` contains the line `--extra-index-url https://download.pytorch.org/whl/cpu`, which lets pip take the CPU-only build from PyTorch's own index. You do not type that URL yourself. The Windows `torch` wheels on PyPI are about 120 MB (verified) and appear to be CPU-only as well (inferred from the wheel size and dependency markers, not from an install; the check below confirms it). The size of the whole download was not measured. Confirm what arrived:

```powershell
python -c "import fastapi, sqlalchemy, psycopg, ultralytics, torch; print(torch.__version__, torch.cuda.is_available())"
```

Expected: a version starting with `2.14.1` (it may end in `+cpu`), then `False`. `python -m pip check` should print "No broken requirements found". This proves that the packages install and import together. It does not prove that detection works; that is tested in Phase 5.

### 5.5 This install is the compatibility test

The pinned versions were assembled from package metadata on 2026-11-11. Nobody has installed them together. Your first install is the real test, and a failure here is a finding, not a mistake of yours. Two packages (`fastapi` and `ultralytics`) were published one day before the pin date, and `ultralytics` will pull in a new major version of OpenCV whose compatibility is unverified.

If pip stops with "No matching distribution found" or "ResolutionImpossible":

1. Read the last lines of the error. They name the package and the versions in conflict.
2. Confirm the environment is Python 3.13 with `python --version`. A wrong Python is the most common cause.
3. Look up the package on pypi.org and choose the nearest version that fits.
4. Change the pin in `architecture.md` section 4 first, with one line saying why. Then change the requirement file.
5. Record what happened in `DEVELOPMENT_STATUS.md`.

Do not make the error go away with `--no-deps`, by deleting a pin, or by installing outside `.venv`.

Three packages are deliberately unpinned because the research did not cover them: `python-multipart`, `jupyterlab` and `ipykernel`. After a successful install, read their versions with `python -m pip show python-multipart jupyterlab ipykernel` and pin them in the requirement files, as the comments in those files say.

## 6. WSL 2 and Docker Desktop

**Purpose:** runs PostgreSQL 18 in a container now, and the `api` and `worker` containers in later phases. **Need:** compulsory. **Download page:** https://docs.docker.com/desktop/setup/install/windows-install/ (verified). **winget ID:** `Docker.DockerDesktop` (4.99.0 on 2026-11-11, verified).

**WSL 2 first.** Docker Desktop on Windows 11 Home runs Linux containers inside the Windows Subsystem for Linux, version 2. It needs WSL 2.1.5 or later, the Windows features "Virtual Machine Platform" and "Windows Subsystem for Linux", a 64-bit CPU, 8 GB RAM and virtualisation enabled in the firmware (all verified). This PC has WSL 2.5.7 and a hypervisor (measured), so nothing needs installing. Check:

```powershell
wsl --version
wsl --status
```

Expected: a WSL version of 2.1.5 or higher, and "Default Version: 2".

**The Windows Home question, stated honestly.** Docker's requirements list for the WSL 2 backend names Windows 11 "Enterprise, Pro, or Education" 23H2 (build 22631) or higher. It does not name Home. The same page says Home editions "only allow you to run Linux containers", and Microsoft confirms that WSL 2 works on Windows 11 Home (verified). So Docker's documentation is ambiguous about whether Home is formally supported. Linux containers are all this project needs, and this PC is build 26300 (measured). The install itself is the test. If Docker Desktop cannot be made to work, the fallback is a native PostgreSQL 18 (section 7); that would be a change to `architecture.md`, written there first.

**Licence.** Docker Desktop is free for personal use and education (verified). You accept its agreement yourself when it first starts.

```powershell
winget install -e --id Docker.DockerDesktop
```

Manual route: download the installer from the page above. Keep the WSL 2 option selected if the installer offers a choice. Restart or sign out if it asks. Then start Docker Desktop from the Start menu and wait until it reports that the engine is running. Leave its data on C:.

Check, in a new terminal:

```powershell
docker --version
docker compose version
docker info --format "{{.ServerVersion}}"
```

Expected: two version lines, then one bare version number. If the third command prints an error about connecting to the engine, Docker Desktop is installed but not running. Docker Desktop must be running whenever the database is needed.

Memory (estimate, not measured): Docker Desktop asks for 8 GB RAM and Android Studio recommends 16 GB when the emulator runs (both verified). With 15.7 GB, running Docker, the emulator and VS Code together may be tight. A physical phone avoids the emulator's share.

## 7. PostgreSQL 18 and pgAdmin

### 7.1 PostgreSQL runs in Docker

**Purpose:** the single persistent store: collected data, features, predictions, users. **Need:** compulsory as a service; a native Windows install is not needed. **How it is provided:** `docker-compose.yml`, service `db`, image `postgres:18`, named volume `causeway_pgdata`, port `5432`. **Fallback only, not part of the plan:** the native installer from https://www.postgresql.org/download/windows/ or `winget install -e --id PostgreSQL.PostgreSQL.18` (18.6-5, verified).

Why Docker and not a Windows service:

- **Same server everywhere.** The image `postgres:18` is the same PostgreSQL on this PC and in any container host later.
- **One command to start, one to stop.** Nothing runs in the background when you are not working.
- **Repeatable first start.** The image creates the role `causeway` and the database `causeway_traffic` from `.env`, and runs `database/init.sql` once to create `causeway_traffic_test`.
- **Data is kept apart from the container.** Rows live in the volume `causeway_pgdata`, which survives removing the container.
- **Nothing else to maintain.** A native PostgreSQL would be a second server on the PC, and it would also listen on port 5432 and block the container.

`psql`, the command-line client, is already inside the container. You reach it with `docker compose exec` (section 12), so no client is installed on Windows.

### 7.2 Create `.env`

Docker Compose reads the database name, role and password from a file named `.env` in the project root. It refuses to start without it. The line below copies the template only if `.env` does not exist, so it can never overwrite your values:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
code .env
```

In `.env`, replace `change-me` in `POSTGRES_PASSWORD` (letters and digits only), put the same password into `DATABASE_URL` and `TEST_DATABASE_URL`, and replace `JWT_SECRET_KEY` using the command in the comment above it. Do this before the first start: the image applies the password only when it initialises an empty volume. `scripts/check_env.ps1` reports the name of any of these four settings that still contains `change-me`; it never prints a value. `.env` is ignored by Git and must stay that way.

### 7.3 pgAdmin 4

**Purpose:** a graphical client for looking at tables and running SQL. **Need:** recommended. **Download page:** https://www.pgadmin.org/download/pgadmin-4-windows/ (verified). **winget ID:** `PostgreSQL.pgAdmin` (9.19 on 2026-11-11, verified).

```powershell
winget install -e --id PostgreSQL.pgAdmin
winget list --id PostgreSQL.pgAdmin
```

Manual route: download the installer from the page above. Expected from the second line: one row showing pgAdmin 4 and its version. An alternative that installs nothing on Windows is the optional `pgadmin` Compose service described in `README.md`.

**Register the server** (after section 12 has started the database). In pgAdmin, right-click "Servers", choose "Register", then "Server". Menu names may differ slightly in your version.

| Field | Value |
|---|---|
| Name (General tab) | Anything, for example `Causeway local` |
| Host name/address | `127.0.0.1` (not `localhost`: on this PC a connection through the name `localhost` took about 130 seconds, measured on 14 November 2026) |
| Port | `5432` (or your `POSTGRES_PORT` from `.env`) |
| Maintenance database | `causeway_traffic` |
| Username | `causeway` |
| Password | The value of `POSTGRES_PASSWORD` in `.env` |

Check: the server opens and shows `causeway_traffic` and `causeway_traffic_test`. PostgreSQL's built-in `postgres` database is expected to be listed as well; that is normal. Neither project database has tables yet; Alembic creates them in Phase 2.

## 8. Flutter and Dart

**Purpose:** Flutter builds the mobile app (Phase 9). Dart is its language and ships inside the Flutter SDK. **Need:** both compulsory, pinned to Flutter 3.47.9 / Dart 3.13.7. **Download page:** https://docs.flutter.dev/install/manual (verified); the file for this version is `flutter_windows_3.47.9-stable.zip` (verified). **winget ID:** none. The research found no Flutter SDK package in winget. Do not install `Google.DartSDK`: a second Dart on PATH would conflict with the bundled one.

**Why pin.** Flutter 3.47.9 was the current stable release on 2026-11-11 (released 2026-10-29, verified). Flutter 3.50 is already in beta and deprecates the Material library inside the framework (verified), so it could become stable in the middle of the project. The package versions in `architecture.md` section 4.3 were chosen for 3.47.9. An unplanned jump to 3.50 would change what compiles.

**You upgrade the existing install; you do not install a second one.** The SDK at `C:\Flutter\src\flutter` is a Git checkout on branch `stable` and your account can write to it (measured). Git must be installed first (section 3).

Method A, while stable is still 3.47.9:

```powershell
git --version
flutter upgrade
flutter --version
```

Expected from the last line: `Flutter 3.47.9`, channel `stable`, and `Dart 3.13.7`. If it shows 3.50 or any other version, stable has moved on; use method B.

Method B, the exact version by its Git tag:

```powershell
git -C C:\Flutter\src\flutter fetch --tags
git -C C:\Flutter\src\flutter checkout 3.47.9
flutter --version
```

The first `flutter` command after a checkout rebuilds the tool and downloads the matching Dart SDK. `git checkout` refuses to run if files in the SDK folder were modified; it deletes nothing. On a tag the channel shown may no longer be `stable` (unverified); the version number is what matters. `git -C C:\Flutter\src\flutter checkout stable` returns to the branch.

Method C, last resort: the manual install on the page above, with the 3.47.9 zip extracted to a new folder and PATH pointed at its `bin` folder.

What is and is not verified: none of the three was run on this PC. Method C is the documented manual install (verified). Method A is Flutter's normal upgrade command, but the research did not check its behaviour. For method B, the research read files from the Flutter repository at the reference `3.47.9`, so the tag exists; the checkout procedure itself is unverified. In every case the check is the same: `flutter --version` must print 3.47.9.

**Dart.** Check with `dart --version`. Expected: `Dart SDK version: 3.13.7`. Before Git is installed, `dart` prints "Unable to find git in your PATH" (measured); that is the Flutter wrapper speaking, not a broken Dart.

Run `flutter doctor` only after section 9; until then it will still complain about Android.

## 9. Android Studio, Android SDK, emulator and phone

### 9.1 Android Studio

**Purpose:** supplies the Android SDK, the SDK Manager, the emulator and the JDK that Flutter builds with. You write code in VS Code, not here. **Need:** compulsory. **Download page:** https://developer.android.com/studio (verified; the current stable release is "Rabbit 2 | 2026.2.2 Patch 1", a 1.5 GB installer). **winget ID:** `Google.AndroidStudio` (2026.2.2.8 on 2026-11-11, one build behind the website; verified).

Flutter's Android setup page asks for the latest stable Android Studio (verified). This PC has 2024.2. Whether Flutter 3.47.9 would still build with 2024.2 is unverified, so update it. Three routes: inside Android Studio, "Help" then "Check for Updates"; the installer from the page above; or `winget install -e --id Google.AndroidStudio`. How winget treats an Android Studio that it did not install is unverified; if it refuses, use one of the other two.

### 9.2 SDK components

**Purpose:** the Android platform the app is compiled against, the build tools, `adb` and the emulator. **Need:** compulsory. **Download:** through the SDK Manager inside Android Studio ("More Actions", then "SDK Manager"). winget has `Google.PlatformTools` (verified), but use the SDK Manager so that there is only one SDK folder.

Tick these (the list is from Flutter's Android setup page, verified):

- "SDK Platforms" tab: **Android API 36**. If several API 36 entries are listed, choose the one that is exactly API level 36.
- "SDK Tools" tab: **Android SDK Build-Tools**, **Android SDK Command-line Tools (latest)**, **Android Emulator**, **Android SDK Platform-Tools**, **CMake**, **NDK (Side by side)**.

Why API 36: the Flutter 3.47.9 project template compiles against API 36, targets 36 and supports API 24 upward (verified). API 37 is not needed, because `flutter_local_notifications` is pinned below the version that requires it (`architecture.md` section 4.3). Check: `Test-Path "$env:LOCALAPPDATA\Android\Sdk\platforms\android-36"` prints `True`.

### 9.3 PATH, `ANDROID_HOME` and `JAVA_HOME`

`adb` is the tool that talks to a phone or an emulator. It is installed but not on PATH (measured). The block below adds its folder to your user PATH only. It changes nothing if the folder is already there or if `adb.exe` is missing, and it never touches the system PATH:

```powershell
$dir = Join-Path $env:LOCALAPPDATA 'Android\Sdk\platform-tools'
$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
if (-not (Test-Path (Join-Path $dir 'adb.exe'))) {
    Write-Host "adb.exe is not in $dir. Install Platform-Tools first (section 9.2). Nothing changed."
} elseif (($userPath -split ';') -contains $dir) {
    Write-Host 'Already on your user PATH. Nothing changed.'
} else {
    [Environment]::SetEnvironmentVariable('Path', ($userPath.TrimEnd(';') + ';' + $dir), 'User')
    Write-Host 'Added. Open a new terminal.'
}
```

One side effect to know about: if your user PATH contains an entry written with a variable such as `%USERPROFILE%`, this method saves it back with the variable already replaced by its value. The entry keeps working. The same change can be made by hand, without that side effect: Start menu, "Edit environment variables for your account", select "Path", "Edit", "New". Check, in a new terminal: `adb version` prints "Android Debug Bridge version ...".

- **`ANDROID_HOME`: leave it unset.** The SDK is in the default location and Flutter already finds it there (measured: `flutter doctor` reported on the Android toolchain).
- **`JAVA_HOME`: do not set it.** Flutter builds with the JDK bundled inside Android Studio and needs Java 17 or later (verified). The bundled JDK on this PC is JBR 21 (measured); which JDK the updated Android Studio bundles is unverified. Oracle Java 23 on PATH is not used by Flutter, so it is harmless. Setting `JAVA_HOME` would give other tools a second, different JDK to pick up, and build errors caused by that are hard to trace. If the JDK ever has to be changed, the supported way is `flutter config --jdk-dir=<path>` (verified). `flutter doctor -v` shows which Java is in use.

### 9.4 Licences and `flutter doctor`

```powershell
flutter doctor --android-licenses
flutter doctor
```

The first command shows each Android SDK licence and asks you to accept it. Accepting is your decision. Expected from the second: check marks for "Flutter" and "Android toolchain". Ignore the Visual Studio line; it is only for building Windows desktop apps.

### 9.5 Emulator

An emulator is a virtual phone. It needs hardware acceleration to be usable. On Windows the recommended accelerator is the Windows Hypervisor Platform (verified). Do not use AEHD (it is withdrawn on 2026-12-31) or HAXM (removed), both verified.

1. Open "Turn Windows features on or off", tick **Windows Hypervisor Platform**, confirm, and restart (verified procedure). This is a Windows setting that you change. The scan did not record whether it is already on; the `-accel-check` line below tells you.
2. In Android Studio open "More Actions", then "Virtual Device Manager". Create a device: choose a phone model, then an **API 36** system image, then finish.
3. Start it with the play button.

```powershell
& "$env:LOCALAPPDATA\Android\Sdk\emulator\emulator.exe" -accel-check
& "$env:LOCALAPPDATA\Android\Sdk\emulator\emulator.exe" -list-avds
flutter devices
```

Expected: a line saying the accelerator is installed and usable; the name of your virtual device; and, while the emulator is running, a device whose ID starts with `emulator-`.

### 9.6 Physical Android phone

A phone can replace the emulator, and is needed anyway for Phases 11 and 12.

1. On the phone, enable Developer options (usually by tapping "Build number" seven times under "About phone"; the wording varies by maker), then turn on **USB debugging**.
2. Install the phone maker's USB driver on Windows (verified requirement). Get it from the maker's own site.
3. Connect the cable and accept the "Allow USB debugging" prompt on the phone.

Check: `adb devices` lists the phone as `device` (not `unauthorized`), and `flutter devices` lists it. Wireless debugging needs Android 11 or later: in Developer options open "Wireless debugging", choose to pair with a code, and run `adb pair <ip>:<port>` with the address and code shown (verified).

### 9.7 How the app will reach the API (preview of Phase 9)

- **Emulator.** Inside the emulator, `localhost` is the emulator itself. The address `10.0.2.2` is a special alias for the PC's own `127.0.0.1` (verified), so the app will use `http://10.0.2.2:8000`.
- **Phone.** The phone must use the PC's Wi-Fi address (shown by `ipconfig`). The API must then listen on `0.0.0.0` instead of `127.0.0.1`, and Windows Firewall needs an inbound rule for TCP port 8000 on the private network. A university network may also block device-to-device traffic (unverified).

Nothing is configured for this in Phase 1. The commands and the Android cleartext-HTTP setting come in Phase 9.

### 9.8 iOS

Building and signing an iOS app needs a Mac with Xcode; Flutter's iOS setup is Mac-only (verified). Without a Mac, the build has to run on a rented one:

| Option | Cost (verified 2026-11-11) |
|---|---|
| Codemagic cloud build | 500 free macOS build minutes a month on a personal account |
| GitHub Actions macOS runner | 0.062 USD a minute; standard runners are free for public repositories |
| Apple Developer Program, needed to distribute an app | 99 USD a year |
| Free Apple account | Installs on your own devices only, with profiles that expire after 7 days. Still needs a Mac with Xcode |

Recommendation: Android first. Android is the demonstrated platform and the code stays iOS-compatible (`architecture.md` section 8, decision 10). No iOS tool is installed in Phase 1.

### 9.9 Optional smoke test: one real Android build

**Purpose:** `flutter doctor` shows that the tools are present. It does not show that an app builds. Flutter jumps from 3.27.2 to 3.47.9 on this PC, with a newer Gradle and Android Gradle Plugin, and the real app is not created until Phase 9. Without this test a toolchain fault would only appear then. **Need:** optional, recommended. **Status:** unverified. These are ordinary Flutter commands written from general knowledge; none was run on this PC.

The test app is created in the Windows temporary folder, outside the repository. The first Android build downloads Gradle and can take several minutes.

```powershell
$demo = Join-Path $env:TEMP 'causeway_flutter_smoke'
flutter create --platforms android $demo
Push-Location $demo
flutter build apk --debug
Pop-Location
```

Expected: the build ends by naming a file called `app-debug.apk`. If an emulator is running or a phone is connected, `flutter run` in that folder also starts the app on it.

To try the package pins of `architecture.md` section 4.3 as well, add them inside the test app with `flutter pub add <name>:<version>` and then run `flutter pub get`. The form of the version argument is unverified: `flutter pub add --help` shows it. Any package that does not resolve is a finding for `architecture.md`, not something to work around.

Afterwards delete the test app. Run this in the same terminal, so that `$demo` still holds the folder name. It removes that one temporary folder and nothing else:

```powershell
Remove-Item -LiteralPath $demo -Recurse -Force
```

Record the result, pass or fail, in `DEVELOPMENT_STATUS.md`. If you skip this test, the mobile build and the mobile package pins stay unproven until Phase 9.

## 10. Jupyter

**Purpose:** notebooks for exploring data and results in `ml/notebooks`. Never used by the API or the worker. **Need:** recommended. **Download:** none. `jupyterlab` and `ipykernel` are Python packages, installed into `.venv` by `backend/requirements-dev.txt` (section 5.4). No winget package is used.

Use it from VS Code: with the `ms-toolsai.jupyter` extension installed, open or create an `.ipynb` file in `ml/notebooks`, click "Select Kernel", and choose the `.venv` Python environment. Using the same environment means a notebook imports exactly the packages the backend uses. Check:

```powershell
python -c "import ipykernel, jupyterlab; print(ipykernel.__version__, jupyterlab.__version__)"
```

Expected: two version numbers. A notebook cell containing `import sys; print(sys.executable)` should print a path inside `.venv`.

## 11. Bruno or Postman

**Purpose:** sending requests to the API by hand and saving them as a collection. **Need:** optional, because FastAPI serves Swagger UI at `/docs`, which can call every endpoint from the browser (from Phase 3). **Download pages:** Bruno at https://www.usebruno.com/downloads (verified); Postman at https://www.postman.com/downloads (from the winget manifest; not fetched). **winget IDs:** `Bruno.Bruno` (4.3.0) and `Postman.Postman` (12.36.1), both verified on 2026-11-11.

Recommendation: Bruno, if you want a client at all. The reason is general knowledge and was not part of the research: Bruno keeps a collection as plain files in a folder, so the requests can live in the repository beside the code they test. Confirm that when you create your first collection. Install one client, not both.

```powershell
winget install -e --id Bruno.Bruno
winget list --id Bruno.Bruno
```

Manual route: the Windows installer on the Bruno page above. Expected from the second line: one row showing Bruno and its version. Nothing can be tested with it in Phase 1: the API does not exist until Phase 3.

## 12. Run the Phase 1 checks

Run everything from the project root, with Docker Desktop running and `.env` created (section 7.2).

**1. The environment script.** It reads the system and prints one row per tool with the section of this guide to read. `-ExecutionPolicy Bypass` applies to this one run only and changes no setting.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\check_env.ps1
```

Expected at the end: "Phase 1 environment check PASSED" and exit code 0. Today it reports nine compulsory items and exits with code 1 (measured). The script does not check Android licences, package versions or VS Code extensions; `flutter doctor` and `python -m pip check` cover the first two.

**2. Start the database and wait for it to be healthy.**

```powershell
docker compose up -d db
docker compose ps
docker inspect --format "{{.State.Health.Status}}" causeway-db-1
```

The first start downloads the `postgres:18` image. Repeat the second command until the `db` row shows `healthy`; the third then prints `healthy`. If it does not, read `docker compose logs db`.

**3. Connect with `psql` inside the container.**

```powershell
docker compose exec db psql -U causeway -d causeway_traffic -c "SELECT version();"
docker compose exec db psql -U causeway -d causeway_traffic -c "\l"
```

Expected: a line starting `PostgreSQL 18`, then a list that includes `causeway_traffic` and `causeway_traffic_test`. For an interactive session leave out `-c "..."`; type `\q` to leave. If no password is asked for here, that is because the connection is made from inside the container (unverified for this image). The connection from pgAdmin (section 7.3) is the real test of the password.

**4. Stop it without losing data.**

```powershell
docker compose stop
docker compose down
docker volume ls --filter name=causeway_pgdata
```

| Command | Containers | Volume `causeway_pgdata` (your data) |
|---|---|---|
| `docker compose stop` | Stopped, kept | Kept |
| `docker compose down` | Removed | Kept |
| `docker compose down -v` | Removed | **Deleted, with every row in the database** |

`stop` or `down` is how you finish a working session; the third command above should still list the volume. `down -v` is not part of normal work. Later in the project it would destroy months of collected data that cannot be collected again.

## 13. Create the Git repository

Do this last, so that `.env` and `.venv` already exist and you can see Git ignore them.

```powershell
git init -b main
git config core.autocrlf input
git check-ignore -v .env .venv
git add .
git status --short
```

`core.autocrlf input` is set for this repository only. It keeps the `\n` line endings that the workspace settings use, so Git does not warn about converting them. The third command must print one ignore rule for each of the two names. Before committing, read the `git status --short` list: `.env` must not be in it. Then:

```powershell
git commit -m "Phase 1: repository skeleton, design documents and environment check"
git status
```

Expected: "nothing to commit, working tree clean".

**Optional: a private GitHub repository** as an off-PC copy. Create an empty private repository on github.com yourself (no README, no `.gitignore`), then:

```powershell
git remote add origin https://github.com/<your-username>/<repository-name>.git
git push -u origin main
```

Keep it private until the supervisor has answered the licence question (`architecture.md` section 8, decision 7). Camera images, datasets, models and `.env` are ignored by Git and are never pushed.

## 14. Common errors and fixes

| Symptom | Cause | Fix |
|---|---|---|
| `python` opens the Microsoft Store, or prints nothing | You ran the Store placeholder (section 5.2) | Outside `.venv` use `py -3.13`. Inside, activate first. Install Python if `py -0p` lists nothing |
| `Activate.ps1 cannot be loaded because running scripts is disabled on this system` | Execution policy `Restricted` | Section 5.3: `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`, or call `.\.venv\Scripts\python.exe` directly |
| A tool is "not recognized" straight after installing it | The terminal was opened before the install | Open a new terminal. In VS Code, close and reopen the window |
| `flutter upgrade` or `dart` prints "Unable to find git in your PATH" | Git is missing, or the terminal is old | Section 3, then a new terminal |
| pip prints "No matching distribution found" or "ResolutionImpossible" | A pin does not resolve, or the environment is not Python 3.13 | Section 5.5. Never work around it silently |
| Docker Desktop will not start and mentions WSL | WSL is missing or too old | Run `wsl --update`, then `wsl --status`. The Windows features "Virtual Machine Platform" and "Windows Subsystem for Linux" must be on |
| Docker Desktop reports that virtualisation is disabled | Virtualisation is off in the firmware | Task Manager, "Performance", "CPU" shows "Virtualization: Enabled" or "Disabled". If disabled, enable it in the UEFI settings; the steps depend on the PC maker |
| `docker` commands print an error about connecting to the engine | Docker Desktop is not running | Start it and wait until the engine is running |
| Compose stops with "Set POSTGRES_PASSWORD in .env" | `.env` is missing or the value is empty | Section 7.2 |
| `docker compose up` fails because port 5432 is in use | Another PostgreSQL is listening on this PC | Find it: `Get-NetTCPConnection -LocalPort 5432 -State Listen`, then `Get-Process -Id <OwningProcess>`. Or set `POSTGRES_PORT=5433` in `.env`, use 5433 in both database URLs and in pgAdmin, and start again |
| pgAdmin: "password authentication failed" | The password in `.env` was changed after the volume was first created | Use the original password. Resetting needs `docker compose down -v`, which deletes all data; acceptable only while the database is still empty |
| `adb` is not recognised | `platform-tools` is not on PATH | Section 9.3, then a new terminal |
| `flutter doctor`: Android licences not accepted | Licences were never accepted (measured today) | `flutter doctor --android-licenses` (section 9.4) |
| `flutter doctor`: command-line tools missing | The SDK component is absent | Section 9.2 |
| The emulator is very slow or will not start | No hardware acceleration, or too little free memory | Section 9.5: enable Windows Hypervisor Platform, restart, run `-accel-check`. Close other heavy programs, or use a phone |
| The phone is missing from `flutter devices` | Driver missing, or debugging not authorised | Section 9.6. `adb devices` showing `unauthorized` means the prompt on the phone was not accepted |

## 15. Phase 1 checklist

Tick an item only after you have seen the expected output yourself. Anything that does not work is written in `DEVELOPMENT_STATUS.md` with what was tried (the gate rule in `docs/roadmap.md`).

| # | Task | Expected output |
|---|---|---|
| 1 | Git installed, name and e-mail set | `git --version` prints a version; `git config --global --list` shows both values |
| 2 | VS Code installed with the compulsory extensions | `code --version` prints three lines; `code --list-extensions` includes the four compulsory IDs |
| 3 | Python 3.13 installed | `py -3.13 --version` prints `Python 3.13.x` |
| 4 | `.venv` created and selected in VS Code | Prompt shows `(.venv)`; the status bar shows Python 3.13.x and `.venv` |
| 5 | The three requirement files installed | `python -m pip check` reports no broken requirements; the import line prints a `2.14.1` version and `False` |
| 6 | Any pin that failed is recorded, and the three unpinned packages are pinned | Entries in `architecture.md` section 4 and `DEVELOPMENT_STATUS.md`; versions written into the requirement files |
| 7 | Docker Desktop installed and running | `docker info --format "{{.ServerVersion}}"` prints a version number |
| 8 | `.env` created, password and secret replaced | `.env` exists; `git check-ignore -v .env` prints a rule |
| 9 | Database starts and is healthy | `docker compose ps` shows `db` as `healthy` |
| 10 | Both databases exist | `\l` lists `causeway_traffic` and `causeway_traffic_test` |
| 11 | pgAdmin connects (recommended) | The registered server shows both databases |
| 12 | Data survives a stop | After `docker compose down`, `docker volume ls` still lists `causeway_pgdata` |
| 13 | Flutter upgraded to the pin | `flutter --version` prints `Flutter 3.47.9` and `Dart 3.13.7` |
| 14 | Android Studio updated; API 36 and SDK tools installed; licences accepted | `flutter doctor` shows check marks for Flutter and the Android toolchain |
| 15 | `adb` on PATH | `adb version` prints a version |
| 16 | A test device exists | `flutter devices` lists a running emulator or a connected phone |
| 17 | Environment script passes | `check_env.ps1` ends with "Phase 1 environment check PASSED", exit code 0 |
| 18 | Repository created and first commit made | `git status` reports a clean working tree; `.env` is not tracked |
| 19 | Result recorded | `DEVELOPMENT_STATUS.md` at the project root states what passed, what failed and which versions were installed |
| 20 | Optional: smoke-test Android build (section 9.9) | `flutter build apk --debug` names `app-debug.apk`; the result, or the fact that the test was skipped, is in `DEVELOPMENT_STATUS.md` |

When every row is ticked or written up, Phase 1 is finished and Phase 2 (the database schema) can start.
