"""Programs that start together with the computer or the user session.

macOS:    launchd property lists in ~/Library/LaunchAgents (you), /Library/LaunchAgents (every user) and
          /Library/LaunchDaemons (system). Switched-off items come from `launchctl print-disabled`.
          Apple's own items in /System/Library are left out. Login Items added in System Settings
          (macOS 13+) are kept in a database only root can read, so they are not listed.
Windows:  the Run and RunOnce registry keys (you and every user, 32 and 64 bit), the two Startup folders and
          automatic services installed outside the Windows folder. Switched-off items come from
          Explorer's StartupApproved keys (what Task Manager's Startup tab changes).

Nothing is changed here: the list is read-only.
"""

from __future__ import annotations

import os
import plistlib
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional


@dataclass(frozen=True)
class StartupItem:
    key: str          # stable id, used to notice new items
    name: str
    command: str
    kind: str         # launch_agent | launch_daemon | registry | folder | service
    scope: str        # user | all | system
    enabled: bool
    automatic: bool   # True = starts at login/boot by itself, False = on demand
    path: str = ""    # file to show in Finder / Explorer ("" for registry values)


# --- macOS -------------------------------------------------------------------------------------------------

MAC_FOLDERS = (
    ("~/Library/LaunchAgents", "launch_agent", "user"),
    ("/Library/LaunchAgents", "launch_agent", "all"),
    ("/Library/LaunchDaemons", "launch_daemon", "system"),
)


def parse_disabled(output: str) -> set[str]:
    """`launchctl print-disabled` -> labels switched off ('"x" => disabled' or the older '"x" => true')."""
    result = set()
    for match in re.finditer(r'"([^"]+)"\s*=>\s*(\w+)', output):
        if match.group(2).lower() in ("disabled", "true"):
            result.add(match.group(1))
    return result


def launchd_item(data: dict, path: str, kind: str, scope: str, disabled: set[str]) -> Optional[StartupItem]:
    """One launchd property list -> StartupItem (pure: tested with sample dictionaries)."""
    if not isinstance(data, dict):
        return None
    label = str(data.get("Label") or Path(path).stem)
    arguments = data.get("ProgramArguments")
    program = data.get("Program")
    if isinstance(arguments, list) and arguments:
        command = " ".join(str(a) for a in arguments)
        program = program or arguments[0]
    else:
        command = str(program or "")
    keep_alive = data.get("KeepAlive")
    automatic = bool(data.get("RunAtLoad")) or keep_alive is True or (isinstance(keep_alive, dict) and bool(keep_alive))
    enabled = not data.get("Disabled", False) and label not in disabled
    name = _friendly_name(command or str(program or ""), label)
    return StartupItem(key=f"{kind}:{scope}:{label}", name=name, command=command, kind=kind, scope=scope,
                       enabled=enabled, automatic=automatic, path=path)


def _friendly_name(command: str, label: str) -> str:
    """The first .app bundle named in the command ('open -a /Applications/X.app' -> 'X'), else the label."""
    match = re.search(r"([^/]+)\.app(?:/|\s|$)", command)
    return match.group(1) if match else label


def _launchctl_disabled() -> set[str]:
    labels: set[str] = set()
    for domain in (f"gui/{os.getuid()}", "system"):
        try:
            out = subprocess.run(["/bin/launchctl", "print-disabled", domain], capture_output=True, text=True,
                                 timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        labels |= parse_disabled(out)
    return labels


def mac_items() -> list[StartupItem]:
    disabled = _launchctl_disabled()
    items = []
    for folder, kind, scope in MAC_FOLDERS:
        directory = Path(folder).expanduser()
        try:
            files = sorted(directory.glob("*.plist"))
        except OSError:
            continue
        for file in files:
            try:
                data = plistlib.loads(file.read_bytes())
            except Exception:
                continue
            item = launchd_item(data, str(file), kind, scope, disabled)
            if item:
                items.append(item)
    return items


# --- Windows -----------------------------------------------------------------------------------------------

RUN_KEYS = (
    ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run", "user", "Run"),
    ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\RunOnce", "user", None),
    ("HKLM", r"Software\Microsoft\Windows\CurrentVersion\Run", "all", "Run"),
    ("HKLM", r"Software\Microsoft\Windows\CurrentVersion\RunOnce", "all", None),
    ("HKLM", r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run", "all", "Run32"),
)
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved"


def approved_enabled(raw: Optional[bytes]) -> bool:
    """StartupApproved value -> enabled? Missing = enabled; first byte even (02, 06) = on, odd (03, 07) = off."""
    if not raw:
        return True
    return raw[0] % 2 == 0


def program_from_command(command: str) -> str:
    """'"C:\\Program Files\\App\\app.exe" --min' -> the program path."""
    command = command.strip()
    if command.startswith('"'):
        end = command.find('"', 1)
        return command[1:end] if end > 0 else command.strip('"')
    match = re.match(r"(.+?\.(?:exe|bat|cmd|com|lnk|vbs|ps1))(?:\s|$)", command, re.IGNORECASE)
    return match.group(1) if match else command.split(" ")[0]


def windows_service_visible(binpath: str, windir: str) -> bool:
    """Services worth listing: installed by programs, not part of Windows itself."""
    program = program_from_command(binpath or "").lower()
    return bool(program) and not program.startswith(windir.lower().rstrip("\\") + "\\")


def _approved_map(winreg, hive, subkey: str) -> dict[str, bytes]:
    result = {}
    try:
        with winreg.OpenKey(hive, APPROVED + "\\" + subkey) as key:
            index = 0
            while True:
                try:
                    name, value, _type = winreg.EnumValue(key, index)
                except OSError:
                    break
                if isinstance(value, bytes):
                    result[name.lower()] = value
                index += 1
    except OSError:
        pass
    return result


def windows_items() -> list[StartupItem]:
    import winreg
    hives = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}
    items: list[StartupItem] = []
    for hive_name, path, scope, approved_key in RUN_KEYS:
        approved = _approved_map(winreg, hives[hive_name], approved_key) if approved_key else {}
        try:
            key = winreg.OpenKey(hives[hive_name], path)
        except OSError:
            continue
        with key:
            index = 0
            while True:
                try:
                    name, value, _type = winreg.EnumValue(key, index)
                except OSError:
                    break
                index += 1
                if not name:
                    continue
                command = os.path.expandvars(str(value))
                items.append(StartupItem(
                    key=f"registry:{hive_name}\\{path}:{name}", name=name, command=command, kind="registry",
                    scope=scope, enabled=approved_enabled(approved.get(name.lower())), automatic=True,
                    path=program_from_command(command)))
    folders = (
        (Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\Startup", "user",
         winreg.HKEY_CURRENT_USER),
        (Path(os.environ.get("PROGRAMDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\StartUp", "all",
         winreg.HKEY_LOCAL_MACHINE),
    )
    for folder, scope, hive in folders:
        approved = _approved_map(winreg, hive, "StartupFolder")
        try:
            files = sorted(p for p in folder.iterdir() if p.name.lower() != "desktop.ini")
        except OSError:
            continue
        for file in files:
            items.append(StartupItem(
                key=f"folder:{scope}:{file.name}", name=file.stem, command=str(file), kind="folder", scope=scope,
                enabled=approved_enabled(approved.get(file.name.lower())), automatic=True, path=str(file)))
    items.extend(_windows_services())
    return items


def _windows_services() -> list[StartupItem]:
    import psutil
    windir = os.environ.get("SystemRoot", r"C:\Windows")
    result = []
    try:
        services = list(psutil.win_service_iter())
    except Exception:
        return result
    for service in services:
        try:
            info = service.as_dict()
        except Exception:
            continue
        if info.get("start_type") != "automatic" or not windows_service_visible(info.get("binpath") or "", windir):
            continue
        binpath = info.get("binpath") or ""
        result.append(StartupItem(
            key=f"service:{info.get('name')}", name=info.get("display_name") or info.get("name") or "?",
            command=binpath, kind="service", scope="system", enabled=True, automatic=True,
            path=program_from_command(binpath)))
    return result


def scan() -> list[StartupItem]:
    """Every startup item on this computer; automatic and switched-on items first."""
    try:
        if sys.platform == "darwin":
            items = mac_items()
        elif sys.platform.startswith("win"):
            items = windows_items()
        else:
            items = []
    except Exception:
        items = []
    return sort_items(items)


def sort_items(items: Iterable[StartupItem]) -> list[StartupItem]:
    return sorted(items, key=lambda i: (not i.automatic, not i.enabled, i.name.lower()))
