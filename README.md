<p align="center">
  <img src="assets/icon.svg" width="128" height="128" alt="WhatsRunning icon">
</p>

<h1 align="center">📈 WhatsRunning</h1>

<p align="center">
  <b>An activity monitor that knows what your computer has been doing, for macOS and Windows.</b><br>
  Live CPU, GPU, memory, GPU memory, disks and network, per-app history, sudden-spike detection, alerts,
  startup items and a 24-hour timeline of what loaded the computer, with CSV and JSON reports.
</p>

<p align="center">
  <a href="https://github.com/SmileyyPK/WhatsRunning/releases/latest"><img src="https://img.shields.io/github/v/release/SmileyyPK/WhatsRunning?label=release&color=ff2a3d" alt="Latest release"></a>
  <img src="https://img.shields.io/badge/macOS-12%2B-111?logo=apple" alt="macOS 12+">
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?logo=windows&logoColor=white" alt="Windows 10 and 11">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white" alt="Python 3.12">
  <img src="https://img.shields.io/badge/PySide6-Qt%206.8-41CD52?logo=qt&logoColor=white" alt="PySide6">
  <img src="https://img.shields.io/badge/psutil-%E2%9C%93-555" alt="psutil">
  <img src="https://img.shields.io/badge/SQLite-history-003B57?logo=sqlite&logoColor=white" alt="SQLite">
  <img src="https://img.shields.io/badge/internet-not%20needed-2ea043" alt="Works offline">
  <a href="https://github.com/SmileyyPK/WhatsRunning/actions/workflows/tests.yml"><img src="https://github.com/SmileyyPK/WhatsRunning/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license"></a>
</p>

<p align="center">
  <a href="https://smileyypk.github.io/"><b>smileyypk.github.io</b></a> · all my apps in one place
</p>

<p align="center">
  <img src="docs/overview.jpg" width="860" alt="WhatsRunning overview: six live cards and the busiest processes">
</p>

---

## At a glance

| macOS | Windows | What it does |
|:---:|:---:|---|
| **⌘1** – **⌘5** | **Ctrl+1** – **Ctrl+5** | Overview · Processes · Timeline · Alerts · Startup |
| **⌘,** | **Ctrl+,** | Settings |
| **⌘F** | **Ctrl+F** | Search processes by name or PID |
| **⌘E** / **⇧⌘E** | **Ctrl+E** / **Ctrl+Shift+E** | Export the timeline period as JSON / CSV |

WhatsRunning samples the computer every 2 seconds (1, 2 or 5 s in Settings), keeps a week of history in a
local SQLite database and keeps watching from the menu bar (macOS) or the tray (Windows) when the window is
closed. Nothing leaves the computer except one optional update check. The interface is in English by
default; Polish is one click away in Settings.

## Contents

- [Features](#-features)
- [What each system can tell](#-what-each-system-can-tell)
- [Download](#-download)
- [First launch](#first-launch)
- [How to use](#how-to-use)
- [Alerts and spikes](#alerts-and-spikes)
- [Reports (CSV and JSON)](#reports-csv-and-json)
- [Settings](#settings)
- [Privacy](#privacy)
- [Troubleshooting](#troubleshooting)
- [Build from source](#build-from-source)
- [Architecture](#architecture)
- [Releasing a new version](#releasing-a-new-version)
- [Uninstall](#uninstall)
- [License](#license)

## ✨ Features

| | Feature | What it means |
|:---:|---|---|
| 📊 | **Live monitoring** | CPU (with every core), GPU, memory and swap, GPU memory, disk read/write and free space, network up/down per interface. Each card has a live chart of the last two minutes. |
| 🧾 | **Every process** | A sortable, searchable table with CPU, memory, GPU, GPU memory (Windows), disk activity, PID and user. **Apps** view adds up helpers (all *Google Chrome Helper* processes become *Google Chrome*). |
| 🕰️ | **Per-app history** | Every minute the apps that did something are written to the database. Pick a process to see its live CPU and memory charts and the last 24 hours of its app. |
| ⚡ | **Sudden spikes** | An app that suddenly uses far more CPU than its usual (5-minute baseline) or grows by 1 GB of memory in a minute is reported, once per 10 minutes. Starting a program is not a spike. |
| 🔔 | **Alerts** | Rules like *a process uses ≥ 90% CPU for 30 s*, *memory ≥ 90% for 60 s*, *a process uses ≥ 4 GB*, *a disk is 95% full*. Add, change or switch them off; optional process name filter. |
| 🚀 | **Startup items** | Lists what starts with the computer, whether it is on, and marks items that **appeared since the last scan** (with a notification). Scanned at start and every 10 minutes. |
| 🗓️ | **Timeline** | 1 h, 6 h, 24 h or 7 days: CPU, memory and GPU of the whole computer with alerts and spikes marked, plus one lane per heavy app that shows *when* it was busy. Hover for the top apps at that moment. |
| 📤 | **Reports** | Export the chosen period as one JSON file or four CSV files (computer, apps per minute, events, startup items). |
| 🪶 | **Light on the computer** | One background thread; a sample of ~750 processes takes about 60 ms. Pages that are not visible are not redrawn. |
| 🛑 | **Actions** | Show the program in Finder or Explorer, copy its path, end it (with a confirmation). |
| 🔄 | **One-click updates** | When a new version is out, a banner offers **Update now**: the app downloads it, checks its SHA-256, replaces itself and opens again. |

<p align="center">
  <img src="docs/timeline.jpg" width="860" alt="Timeline: the whole computer over an hour and the apps that loaded it">
</p>

## 🧭 What each system can tell

Both versions have the same features and look the same. Where a system does not give a number without
administrator rights, WhatsRunning shows "–" instead of guessing:

| | macOS | Windows |
|---|---|---|
| CPU, memory per process | ✅ all processes (system daemons via `/bin/ps`, marked *basic numbers only*) | ✅ all processes |
| GPU load | ✅ IOKit (`IOAccelerator`), like Activity Monitor | ✅ PDH counters, like Task Manager |
| GPU per process | ✅ from each app's accumulated GPU time | ✅ `GPU Engine` counters |
| GPU memory | ✅ dedicated VRAM on Intel Macs with AMD GPUs; **Apple Silicon shares memory**, so the card shows what the GPU uses, not a separate total | ✅ dedicated memory, also per process |
| Disk activity per process | ⚠️ your own processes only (`proc_pid_rusage`) | ✅ all processes |
| Network | ✅ whole computer and per interface | ✅ whole computer and per interface |
| Network per process | ❌ needs root (`nettop`) | ❌ needs administrator rights (ETW) |
| Startup items | ✅ launch agents and daemons; ❌ Login Items from System Settings (macOS 13+ keeps them where only the system can read) | ✅ Run/RunOnce keys, Startup folders, automatic third-party services, on/off state from Task Manager |

## 📥 Download

| System | File |
|---|---|
| macOS with Apple Silicon (M1–M4) | [WhatsRunning-macOS-AppleSilicon.zip](https://github.com/SmileyyPK/WhatsRunning/releases/latest/download/WhatsRunning-macOS-AppleSilicon.zip) |
| macOS with Intel | [WhatsRunning-macOS-Intel.zip](https://github.com/SmileyyPK/WhatsRunning/releases/latest/download/WhatsRunning-macOS-Intel.zip) |
| Windows 10 / 11 | [WhatsRunning-Windows.exe](https://github.com/SmileyyPK/WhatsRunning/releases/latest/download/WhatsRunning-Windows.exe) |

All versions: [Releases](https://github.com/SmileyyPK/WhatsRunning/releases).
WhatsRunning is also available as a module in [SmileyyHub](https://github.com/SmileyyPK/SmileyyHub).

## First launch

1. **System warning.** The app isn't signed with a paid certificate, so the first time:
   on macOS **System Settings → Privacy & Security → Open Anyway**, on Windows **More info → Run anyway**.
2. **macOS:** unzip and drag `WhatsRunning.app` to **Applications**. **Windows:** run `WhatsRunning-Windows.exe`
   (a single file, no installer).
3. The Overview fills in within two seconds. **History starts now:** the Timeline and the per-app history
   show data after the first minute and grow from there.
4. Optional: **Settings → Launch at login**, so history is recorded from the moment you log in.

**Started from [SmileyyHub](https://github.com/SmileyyPK/SmileyyHub).** The hub passes `--language en|pl`
(saved like the switch in Settings) and, for **Settings**, `--settings`: the window opens on Settings and the
panel flashes red. `--background` starts without a window (used by *Launch at login*).

## How to use

1. **Overview** shows the computer right now. Click a process under *Busiest right now* to open it in Processes.
2. **Processes**: click a column header to sort (CPU by default), type in the search field to filter by name or
   PID, switch to **Apps** to add helpers together. Pick a row for its charts and history; right-click for
   **Show in Finder / Explorer**, **Copy path** and **End process**.
3. **Timeline**: pick 1 h, 6 h, 24 h or 7 days. Hover the chart to see which apps were busiest at that moment;
   red dots are alerts, amber dots spikes. Lanes below show each heavy app's CPU over time.
4. **Alerts**: change the rules at the top, read everything that happened in the log below (filter by alerts,
   spikes or startup changes).
5. **Startup**: what starts with the computer. A violet dot and *New* mark items that appeared after
   WhatsRunning's first scan. Double-click to show the file.

<p align="center">
  <img src="docs/processes.jpg" width="860" alt="Processes: sortable table and the details panel">
</p>

## Alerts and spikes

A rule fires **once** when its value stays at or above the limit for the whole duration. It can fire again
for the same process only after the value has dropped below the limit and then stayed above it for the full
duration again, and never more often than every 5 minutes. Rules come with sensible defaults:

| Rule | Default |
|---|---|
| A process: CPU ≥ 90% for 30 s | on |
| Computer: memory ≥ 90% for 60 s | on |
| A process: memory ≥ 4 GB for 60 s | off |
| Computer: disk full ≥ 95% for 10 s | on |

Also available: a process's GPU, the computer's CPU, GPU and GPU memory. Leave the name field empty to watch
every process, or type part of a name (`chrome`, `python`) to watch only those.

**CPU %** follows the setting *CPU per process*: **One core** (Activity Monitor: 100% = one core, a busy
program can show several hundred percent) or **Whole computer** (Task Manager: 100% = every core).
The default is the one each system's own monitor uses.

**Spikes** are found per app: a fast 10-second average compared with a slow 5-minute baseline. A CPU spike
needs at least 50% of a core and three times the baseline plus 25 points; a memory spike needs +1 GB and +50%
within a minute. Apps get two minutes to settle after they start.

Notifications appear as system notifications (at most one every 8 seconds, with *and N more*).

<p align="center">
  <img src="docs/alerts.jpg" width="860" alt="Alerts: rules and the event log">
</p>

## Reports (CSV and JSON)

**Timeline → Export JSON / Export CSV** writes the period that is shown:

| File | Contents |
|---|---|
| `….json` | everything below plus a summary (averages, peak, top 10 apps, number of alerts and spikes) and the computer (system, cores, memory) |
| `….csv` | the computer every 10 s: CPU average and peak, memory %, GPU %, GPU memory, disk and network rates |
| `…-apps.csv` | every app per minute: CPU (average and peak, % of one core), memory, GPU, bytes read+written, processes |
| `…-events.csv` | alerts, spikes and startup changes with details |
| `…-startup.csv` | the current startup items |

Times are written as a Unix timestamp and as local time. CSV files use UTF-8 with a BOM, so Excel opens
Polish letters correctly.

## Settings

| Setting | Default | Meaning |
|---|---|---|
| Language | English | English or Polish |
| Sample every | 2 s | 1 s is smoother, 5 s uses less power |
| CPU per process | One core (macOS), Whole computer (Windows) | How 100% is counted |
| Keep history for | 7 days | 1, 7 or 30 days; older rows are deleted every hour |
| History | – | Database size, since when, where it is, **Clear history** |
| Notifications | on | Alerts, spikes and new startup items |
| Detect sudden spikes | on | |
| Keep watching when the window is closed | on | Off = closing the window quits |
| Launch at login | off | Starts without a window (`--background`) |

Settings are saved right away in `~/Library/Application Support/WhatsRunning/settings.json` (macOS) or
`%APPDATA%\WhatsRunning\settings.json` (Windows).

## Privacy

- Everything stays on the computer. History lives in `history.sqlite3`
  (`~/Library/Application Support/WhatsRunning/` on macOS, `%LOCALAPPDATA%\WhatsRunning\` on Windows).
- The only network request is the update check: one request to `api.github.com` (or the GitHub releases page
  when the API limit is used up) about this repository, a few seconds after start. It sends no data about you
  or your computer. Set `SMILEYY_NO_UPDATE_CHECK=1` to turn it off.
- WhatsRunning reads; it changes nothing on its own. **End process** always asks first; startup items are
  shown, never edited.

## Troubleshooting

| Problem | Fix |
|---|---|
| macOS: "WhatsRunning can't be opened" | **System Settings → Privacy & Security → Open Anyway** (once). |
| Windows: SmartScreen | **More info → Run anyway**. |
| A system process shows "–" for disk or threads | macOS gives these numbers for other users' processes only to administrators; CPU and memory are still correct. |
| GPU card says "This system does not report a GPU" | Windows: GPU counters need Windows 10 1709 or newer and a WDDM 2 driver; virtual machines often have none. |
| Timeline is empty | History is written once a minute; leave WhatsRunning running (it can stay in the tray / menu bar). |
| No notifications on macOS | **System Settings → Notifications → WhatsRunning** → allow. |
| Too many alerts | Raise the limit or the time in Alerts, add a name filter, or switch the rule off. |
| The window disappeared | It is still running: click the menu bar icon (macOS) or the tray icon (Windows) → **Open WhatsRunning**. |

## Build from source

Python 3.12 on macOS or Windows:

```bash
git clone https://github.com/SmileyyPK/WhatsRunning.git
cd WhatsRunning
python3 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest                                        # 70 tests: engine, parsers for both systems, window
python -m whatsrunning                                  # run it
```

On macOS keep the virtual environment **outside** `~/Desktop` and `~/Documents`: Qt cannot load its platform
plugin from folders protected by macOS privacy settings.

Build the downloadable app (the result lands in `dist/upload/`):

```bash
pip install "pyinstaller>=6.10" pillow
python packaging/build.py                 # or: python packaging/build.py macOS-Intel
```

The build runs the packaged app once in test mode (`SMOKE_TEST=1`): it must find its fonts, icon and
certificates, take a real system and process sample, scan startup items and build the window.
After changing `assets/icon.svg`, run `python scripts/make_icons.py`.

## Architecture

```
whatsrunning/
├── collect/              what the computer says
│   ├── system.py         CPU, memory, swap, disks, network, GPU in one SystemSample
│   ├── procs.py          every process; /bin/ps and libproc fill in what psutil may not read on macOS
│   ├── gpu.py            GPU load and memory: IOKit (macOS), PDH counters (Windows)
│   ├── cf.py             IOKit + CoreFoundation through ctypes (macOS)
│   ├── pdh.py            Performance Data Helper through ctypes (Windows)
│   └── startup.py        launchd plists (macOS); Run keys, Startup folders, services (Windows)
├── engine/               what it means
│   ├── alerts.py         rules and the alert engine (duration, re-arm, cooldown)
│   ├── detect.py         spike detector (fast vs. slow average per app, memory growth)
│   ├── aggregate.py      samples → 10-second computer rows and per-minute app rows
│   ├── history.py        SQLite (WAL): system, apps, events, known startup items
│   └── export.py         reports as JSON or CSV
├── monitor.py            the collector thread: sample → alerts/spikes → history, emits snapshots
├── ui/                   PySide6 window: overview, processes, timeline, alerts, startup, settings,
│   ├── charts.py         QPainter charts (sparklines, timeline with hover, app lanes, meters)
│   └── state.py          live buffers on the UI thread (last minutes of every number and process)
├── app.py                single instance, tray / menu bar, notifications, update check, start options
├── hub.py                SmileyyHub contract (--settings, --language)
├── updates.py            update check against GitHub Releases
├── selfupdate.py         one-click update: verified download, swap after quitting, restart
├── settings.py · i18n.py · theme.py · paths.py · autostart.py · fmt.py
packaging/                PyInstaller build and smoke test
tests/                    pytest (runs on macOS and Windows in GitHub Actions)
```

**Data flow.** A `QTimer` on the collector thread takes a `SystemSample` and a process list, feeds the alert
engine, the spike detector and the aggregator, writes finished rows once a minute and hands a `Snapshot` to the
window through a queued Qt signal. The window keeps the last minutes in memory for live charts and reads
older history from SQLite only when the Timeline or a process's details are open.

**Why sampling is cheap.** `psutil.process_iter` with a fixed attribute list reads each process once per
sample; executable paths are cached per (PID, start time); CPU % is computed from CPU-time deltas, so no
sleeping; `/bin/ps` runs only when some processes are denied to psutil; disk space is read every 30 s.

## Releasing a new version

The [`release.yml`](.github/workflows/release.yml) workflow builds macOS (Apple Silicon and Intel) and
Windows versions, tests the packaged app and publishes the files in Releases:

```bash
git tag v1.0.1
git push origin v1.0.1
```

The Apple Silicon zip is built locally from the same tag when GitHub's ARM machines are busy:
`git worktree add --detach /tmp/wr v1.0.1`, then `GITHUB_REF_NAME=v1.0.1 python packaging/build.py
macOS-AppleSilicon` and `gh release upload v1.0.1 dist/upload/WhatsRunning-macOS-AppleSilicon.zip`.

## Uninstall

**macOS:**

1. Menu bar icon → **Quit WhatsRunning** (turn off *Launch at login* first if it was on).
2. Delete `WhatsRunning.app` from **Applications**.
3. Delete settings and history: `rm -rf ~/Library/Application\ Support/WhatsRunning`
   and, if present, `~/Library/LaunchAgents/pl.smileyy.whatsrunning.plist`.

**Windows:**

1. Tray icon → **Quit WhatsRunning** (turn off *Launch at login* first if it was on).
2. Delete `WhatsRunning-Windows.exe`.
3. Delete `%APPDATA%\WhatsRunning` and `%LOCALAPPDATA%\WhatsRunning`.

## License

[MIT](LICENSE): you may use, change and distribute this code as long as you keep the author notice.

The fonts [Space Grotesk](https://github.com/floriankarsten/space-grotesk) and
[JetBrains Mono](https://github.com/JetBrains/JetBrainsMono) are under the SIL Open Font License
(license files in `whatsrunning/assets/fonts`).

---

<p align="center">Made by <a href="https://smileyypk.github.io">Smileyy</a> · more apps at <a href="https://smileyypk.github.io">smileyypk.github.io</a></p>
