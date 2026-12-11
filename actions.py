"""Configuration + action dispatch (opening apps, URLs, windows, media keys)."""

from __future__ import annotations

import copy
import csv
import json
import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Callable

try:  # pywin32 is optional: everything still works without it
    import win32api
    import win32con
    import win32gui
    import win32process
except ImportError:  # pragma: no cover - depends on the machine
    win32api = win32con = win32gui = win32process = None  # type: ignore[assignment]


DEFAULT_CONFIG: dict = {
    "settings": {
        "device": None,          # null = default mic, or index, or part of a name
        "samplerate": 16000,     # 0/absent = pick automatically
        "sensitivity_db": 18.0,  # clap must be this far above the noise floor
        "min_peak_db": -45.0,    # ... and at least this loud in absolute terms
        "rise_db": 8.0,
        "brightness_min": 0.45,
        "min_clap_ms": 12.0,
        "max_clap_ms": 250.0,
        "refractory_ms": 150.0,
        "pattern_window_ms": 700.0,
        "cooldown_ms": 1200.0,
        "eager": True,
        "beep": True,
        "log_level": "INFO",
    },
    "actions": {
        "1": [{"type": "url", "target": "https://www.youtube.com"}],
        "2": [{"type": "app", "target": "calc.exe"}],
        "3": [{"type": "app", "target": "explorer.exe"}],
    },
}

ACTION_TYPES = ("app", "url", "cmd", "path", "focus", "key", "close")

_VK: dict[str, int] = {
    "playpause": 0xB3,
    "next": 0xB0,
    "prev": 0xB1,
    "mute": 0xAD,
    "volup": 0xAF,
    "voldown": 0xAE,
    "enter": 0x0D,
    "space": 0x20,
    "esc": 0x1B,
    "tab": 0x09,
    "winkey": 0x5B,
    "win": 0x5B,
}


class ConfigError(ValueError):
    """Raised when config.json is structurally wrong."""


def default_config_path() -> Path:
    return Path(__file__).resolve().parent / "config.json"


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: str | os.PathLike | None = None) -> dict:
    """Read config.json, filling in defaults for anything missing."""
    cfg_path = Path(path) if path else default_config_path()
    if cfg_path.exists():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ConfigError(f"config.json ไม่ถูกต้อง (JSON ผิดพลาด): {exc}") from exc
    else:
        raw = {}
    cfg = deep_merge(DEFAULT_CONFIG, raw)
    # "actions" is replaced wholesale (not merged): deleting "1" from the file
    # must really delete it, not resurrect the default.
    if isinstance(raw.get("actions"), dict):
        cfg["actions"] = copy.deepcopy(raw["actions"])
    cfg["actions"] = _validate_actions(cfg.get("actions") or {})
    return cfg


def save_config(cfg: dict, path: str | os.PathLike | None = None) -> Path:
    cfg_path = Path(path) if path else default_config_path()
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return cfg_path


def _validate_actions(actions: dict) -> dict:
    """Keep only well-formed actions: {"2": [{"type": "app", "target": "..."}]}."""
    clean: dict[str, list[dict]] = {}
    for key, steps in actions.items():
        try:
            count = int(key)
        except (TypeError, ValueError):
            raise ConfigError(f'คีย์ของ actions ต้องเป็นจำนวนครั้งที่ปรบมือ (เลข) แต่พบ "{key}"')
        if count < 1:
            raise ConfigError(f"actions ต้องเริ่มที่ 1 ครั้งขึ้นไป แต่พบ {count}")
        if not isinstance(steps, list):
            raise ConfigError(f'actions["{key}"] ต้องเป็น list ของ action')
        kept: list[dict] = []
        for step in steps:
            if not isinstance(step, dict):
                raise ConfigError(f'actions["{key}"] มีค่าที่ไม่ใช่ object')
            kind = str(step.get("type", "")).lower().strip()
            target = str(step.get("target", "")).strip()
            if kind not in ACTION_TYPES:
                raise ConfigError(
                    f'actions["{key}"]: type "{kind}" ไม่รองรับ (ใช้ได้: {", ".join(ACTION_TYPES)})'
                )
            if not target:
                raise ConfigError(f'actions["{key}"]: ต้องมี "target"')
            entry = {"type": kind, "target": target}
            if "args" in step:
                entry["args"] = [str(a) for a in step.get("args") or []]
            if "wait" in step:
                entry["wait"] = float(step["wait"])
            kept.append(entry)
        if kept:
            clean[str(count)] = kept
    if not clean:
        raise ConfigError("config.json ยังไม่มี actions เลย -- ตั้งอย่างน้อย 1 รายการ")
    return clean


def describe(action: dict) -> str:
    kind = action["type"]
    target = action["target"]
    if kind == "focus":
        return f'โฟกัสหน้าต่าง "{target}"'
    if kind == "close":
        return f'ปิดโปรแกรม "{target}"'
    return f"{kind}: {target}"


class ActionRunner:
    """Executes the list of actions configured for a clap count."""

    def __init__(self, config: dict, dry_run: bool = False, log: Callable[[str], None] = print) -> None:
        self.config = config
        self.dry_run = dry_run
        self.log = log
        self.actions: dict[int, list[dict]] = {
            int(k): v for k, v in (config.get("actions") or {}).items()
        }

    def known_counts(self) -> list[int]:
        return sorted(self.actions)

    def has(self, count: int) -> bool:
        return count in self.actions

    def run(self, count: int) -> bool:
        steps = self.actions.get(count)
        if not steps:
            self.log(f"ปรบมือ {count} ครั้ง แต่ยังไม่ได้ตั้งค่า action ไว้ (ดู config.json)")
            return False
        ok = True
        for step in steps:
            label = describe(step)
            if self.dry_run:
                self.log(f"[dry-run] ปรบมือ {count} ครั้ง -> {label}")
                continue
            self.log(f"ปรบมือ {count} ครั้ง -> {label}")
            try:
                proc = self._execute(step)
                if proc is not None:
                    self._watch_exit(proc, label)
            except Exception as exc:  # one broken action must not kill the process
                ok = False
                self.log(f"เปิดไม่สำเร็จ ({label}): {exc}")
            if step.get("wait"):
                time.sleep(max(0.0, float(step["wait"])))
        return ok

    def _watch_exit(self, proc: subprocess.Popen, label: str) -> None:
        """Warn when the app dies right after launch (broken Store app, bad path)."""

        def _wait() -> None:
            try:
                code = proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                return  # still running: the normal, happy case
            except Exception:
                return
            if code:
                unsigned = code & 0xFFFFFFFF
                self.log(
                    f"แอปปิดทันทีหลังเปิด (exit 0x{unsigned:08X}) -> {label} "
                    "-- แอปนี้อาจเสียหาย หรือถูก Windows บล็อก ลองเปิดเองด้วยมือดู"
                )

        threading.Thread(target=_wait, daemon=True).start()

    # ------------------------------------------------------------- internal
    def _execute(self, action: dict) -> subprocess.Popen | None:
        kind = action["type"]
        if kind == "app":
            return self._spawn_app(action["target"], action.get("args") or [])
        if kind == "cmd":
            return subprocess.Popen(action["target"], shell=True, close_fds=True)
        if kind == "url":
            webbrowser.open(action["target"])
            return None
        if kind == "path":
            target = _expand(action["target"])
            if not os.path.exists(target):
                raise FileNotFoundError(target)
            os.startfile(target)  # type: ignore[attr-defined]
            return None
        if kind == "focus":
            if not self._focus_window(action["target"]):
                raise LookupError(f'ไม่พบหน้าต่างที่มีคำว่า "{action["target"]}"')
            return None
        if kind == "key":
            self._press_key(action["target"])
            return None
        if kind == "close":
            image = action["target"].strip()
            if image.lower() in ("all", "*", "everything"):
                self._close_all_apps()
                return None
            if not image.lower().endswith(".exe"):
                image += ".exe"
            if not self._close_process(image):
                raise LookupError(f'ไม่มีโปรแกรม "{image}" ทำงานอยู่')
            return None
        raise ValueError(f"unknown action type: {kind}")

    @staticmethod
    def _close_process(image: str, force: bool = True) -> bool:
        """taskkill by image name; True when at least one process was closed."""
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        cmd = ["taskkill"] + (["/f"] if force else []) + ["/im", image]
        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, errors="ignore", creationflags=flags
            )
        except OSError:
            return False
        return result.returncode == 0

    def _close_all_apps(self) -> None:
        """Close every user app that has a visible window (nice, not forced).

        Windows' own shell, this launcher, and the terminal it runs in are kept
        alive -- killing those would take the desktop or the launcher down.
        """
        protected = _PROTECTED_IMAGES | {_own_image_name()}
        processes = _process_map()
        targets = sorted(
            {
                processes[pid]
                for pid in _visible_window_pids()
                if pid in processes and processes[pid].lower() not in protected
            }
        )
        if not targets:
            self.log("ไม่มีโปรแกรมที่เปิดอยู่ให้ปิด")
            return
        closed: list[str] = []
        for image in targets:
            if self._close_process(image, force=False):
                closed.append(image)
        self.log(f"ปิด {len(closed)} โปรแกรม: {', '.join(closed)}")

    def _spawn_app(self, target: str, args: list[str]) -> subprocess.Popen | None:
        """Open a program the same way Explorer does, with a CreateProcess fallback.

        ShellExecute is the path Explorer uses; some Microsoft Store apps
        (Calculator, Notepad on Windows 11) only activate through it.
        """
        exe = _expand(target)
        params = subprocess.list2cmdline(args) if args else None

        if win32api is not None:
            try:
                rc = win32api.ShellExecute(0, "open", exe, params, None, 1)
                self.log(f"[launch] ShellExecute('{exe}') -> rc={rc}")
                if rc > 32:  # ShellExecute returns >32 on success
                    return None
            except Exception as exc:
                self.log(f"[launch] ShellExecute('{exe}') error: {exc}")
        elif not args:
            try:
                os.startfile(exe)  # type: ignore[attr-defined]
                self.log(f"[launch] startfile('{exe}') ok")
                return None
            except OSError as exc:
                self.log(f"[launch] startfile('{exe}') error: {exc}")

        proc = subprocess.Popen(
            [exe, *args],  # Windows resolves a bare name such as "calc.exe" via PATH
            close_fds=True,
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) if os.path.isabs(exe) else 0,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.log(f"[launch] Popen('{exe}') -> pid={proc.pid}")
        return proc

    @staticmethod
    def _focus_window(title_part: str) -> bool:
        if win32gui is None:
            raise RuntimeError("ต้องติดตั้ง pywin32 สำหรับ action ชนิด focus")
        needle = title_part.lower()
        found: list[int] = []

        def _collect(hwnd: int, _extra) -> bool:
            if win32gui.IsWindowVisible(hwnd):
                text = win32gui.GetWindowText(hwnd)
                if text and needle in text.lower():
                    found.append(hwnd)
            return True

        win32gui.EnumWindows(_collect, None)
        if not found:
            return False
        hwnd = found[0]
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE if win32con else 9)
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            # Windows refuses focus stealing from background processes; a
            # flashing taskbar button is the best fallback.
            try:
                win32gui.FlashWindow(hwnd, True)
            except Exception:
                pass
        return True

    @staticmethod
    def _press_key(name: str) -> None:
        if win32api is None or win32con is None:
            raise RuntimeError("ต้องติดตั้ง pywin32 สำหรับ action ชนิด key")
        key = name.lower().strip()
        vk = _VK.get(key)
        if vk is None:
            raise ValueError(f'ไม่รู้จักปุ่ม "{name}" (ใช้ได้: {", ".join(sorted(_VK))})')
        if key in ("winkey", "win"):
            win32api.keybd_event(0x5B, 0, 0, 0)
            win32api.keybd_event(ord("D"), 0, 0, 0)
            win32api.keybd_event(ord("D"), 0, win32con.KEYEVENTF_KEYUP, 0)
            win32api.keybd_event(0x5B, 0, win32con.KEYEVENTF_KEYUP, 0)
            return
        win32api.keybd_event(vk, 0, 0, 0)
        win32api.keybd_event(vk, 0, win32con.KEYEVENTF_KEYUP, 0)


def _expand(path: str) -> str:
    return os.path.expanduser(os.path.expandvars(path))


# Windows shell / terminal processes that must survive "close all", otherwise the
# desktop, the console, or this launcher itself would disappear.
_PROTECTED_IMAGES = {
    "explorer.exe",
    "cmd.exe",
    "conhost.exe",
    "openconsole.exe",
    "windowsterminal.exe",
    "wt.exe",
    "powershell.exe",
    "pwsh.exe",
    "python.exe",
    "pythonw.exe",
    "deepseek harness.exe",
    "textinputhost.exe",
    "shellexperiencehost.exe",
    "startmenuexperiencehost.exe",
    "searchhost.exe",
    "runtimebroker.exe",
    "applicationframehost.exe",
    "sihost.exe",
    "ctfmon.exe",
    "dwm.exe",
    "taskmgr.exe",
    "securityhealthsystray.exe",
    "nvidia overlay.exe",
}


def _own_image_name() -> str:
    try:
        return os.path.basename(sys.executable).lower()
    except Exception:  # pragma: no cover - defensive
        return "python.exe"


def _process_map() -> dict[int, str]:
    """PID -> image name, via tasklist (no extra dependencies)."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        output = subprocess.run(
            ["tasklist", "/fo", "csv", "/nh"],
            capture_output=True,
            text=True,
            errors="ignore",
            creationflags=flags,
        ).stdout
    except OSError:  # pragma: no cover - tasklist always exists on Windows
        return {}
    mapping: dict[int, str] = {}
    for row in csv.reader(output.splitlines()):
        if len(row) >= 2 and row[1].strip().isdigit():
            mapping[int(row[1])] = row[0]
    return mapping


def _visible_window_pids() -> set[int]:
    """PIDs that own at least one visible window with a title."""
    if win32gui is None or win32process is None:
        raise RuntimeError("ต้องติดตั้ง pywin32 สำหรับ action ชนิด close all")
    pids: set[int] = set()

    def _collect(hwnd: int, _extra) -> bool:
        if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd):
            _thread, pid = win32process.GetWindowThreadProcessId(hwnd)
            pids.add(int(pid))
        return True

    win32gui.EnumWindows(_collect, None)
    return pids
