#!/usr/bin/env python3
"""Clap Launcher -- ปรบมือเพื่อสั่ง Windows เปิดแอป / เว็บ / สลับหน้าต่าง.

Usage:
    python clap_launcher.py              # เริ่มฟังไมโครโฟน
    python clap_launcher.py --monitor    # ดูมาตรวัดเสียงเพื่อปรับความไว
    python clap_launcher.py --dry-run    # ลองเฉย ๆ ไม่เปิดแอปจริง
"""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import queue
import signal
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "ClapLauncher"
VERSION = "1.0.0"

from actions import (  # noqa: E402  (local module)
    ActionRunner,
    ConfigError,
    describe,
    load_config,
    save_config,
)
from detector import ClapDetector, ClapPatternGrouper, DetectorSettings  # noqa: E402


# --------------------------------------------------------------------- utils
def setup_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


class _MeterSafeHandler(logging.StreamHandler):
    """Console handler that wipes the live meter line before a log record,
    so ``--monitor`` output does not eat the messages."""

    WIDTH = 130

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.stream.write("\r" + " " * self.WIDTH + "\r" + self.format(record) + "\n")
            self.stream.flush()
        except Exception:  # pragma: no cover - broken pipe / closed console
            self.handleError(record)


def setup_logging(
    level: str = "INFO", quiet: bool = False, log_to_file: bool = True, meter: bool = False
) -> logging.Logger:
    logger = logging.getLogger(APP_NAME)
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()
    logger.propagate = False
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")

    if log_to_file:
        try:
            LOG_DIR.mkdir(exist_ok=True)
            handler = logging.handlers.RotatingFileHandler(
                LOG_DIR / "clap-launcher.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
            )
            handler.setLevel(logging.DEBUG)
            handler.setFormatter(fmt)
            logger.addHandler(handler)
        except OSError:
            pass  # read-only folder: console logging still works

    if not quiet and sys.stdout is not None:
        console = (_MeterSafeHandler if meter else logging.StreamHandler)(sys.stdout)
        console.setLevel(getattr(logging, str(level).upper(), logging.INFO))
        console.setFormatter(fmt)
        logger.addHandler(console)
    elif not logger.handlers:
        logger.addHandler(logging.NullHandler())
    return logger


def is_elevated() -> bool:
    """True when running as Administrator (Store apps then refuse to open)."""
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def load_sounddevice():
    try:
        import sounddevice as sd
    except Exception as exc:  # ImportError or missing PortAudio DLL
        raise SystemExit(
            f"โหลดไลบรารีเสียงไม่สำเร็จ: {exc}\n"
            "แก้ด้วย:  python -m pip install sounddevice numpy"
        ) from exc
    return sd


def list_input_devices(sd) -> list[tuple[int, str, int, float]]:
    rows = []
    for idx, info in enumerate(sd.query_devices()):
        channels = int(info["max_input_channels"])
        if channels > 0:
            rows.append((idx, info["name"], channels, float(info["default_samplerate"])))
    return rows


def print_devices(sd) -> None:
    rows = list_input_devices(sd)
    if not rows:
        print("ไม่พบอุปกรณ์รับเสียง (ไมโครโฟน) เลย")
        return
    try:
        default_in = sd.default.device[0]
    except (TypeError, IndexError):
        default_in = -1
    print("อุปกรณ์รับเสียงที่ใช้ได้:")
    for idx, name, channels, rate in rows:
        mark = "*" if idx == default_in else " "
        print(f" {mark} [{idx:2d}] {name}  ({channels} ch, {rate/1000:.1f} kHz)")
    print("\n* = ค่าเริ่มต้น ใช้ --device <เลข> เพื่อเลือกเอง")


class DeviceNotFound(LookupError):
    """The requested microphone is not plugged in / misnamed."""


def resolve_device(sd, value) -> int | None:
    """Accept an index, a name fragment, or None (system default)."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.lstrip("-").isdigit():
        return int(text)
    needle = text.lower()
    rows = list_input_devices(sd)
    for idx, name, _ch, _rate in rows:
        if needle in name.lower():
            return idx
    raise DeviceNotFound(f'ไม่พบไมโครโฟนที่มีคำว่า "{text}"')


def choose_samplerate(sd, device: int | None, preferred: int = 16000) -> int:
    candidates = []
    for rate in (preferred, 16000, 32000, 44100, 48000):
        if rate and rate not in candidates:
            candidates.append(rate)
    if device is not None:
        try:
            default_rate = int(round(float(sd.query_devices(device, "input")["default_samplerate"])))
            if default_rate not in candidates:
                candidates.append(default_rate)
        except Exception:
            pass
    for rate in candidates:
        try:
            sd.check_input_settings(device=device, channels=1, samplerate=rate, dtype="float32")
            return rate
        except Exception:
            continue
    raise SystemExit("ไมโครโฟนไม่รองรับ samplerate ที่โปรแกรมต้องการ -- ลองอัปเดตไดรเวอร์เสียง")


def single_instance_mutex():
    """Return a handle that keeps this the only instance, or None if one runs."""
    try:
        import win32api
        import win32event

        handle = win32event.CreateMutex(None, False, APP_NAME)
        if win32api.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return None
        return handle
    except ImportError:
        pass  # pywin32 missing: fall through to the lock file
    except Exception:
        # Some policies/sandboxes refuse named mutexes; running is better than
        # dying silently at login, so fall back to a lock file.
        pass
    return _file_lock()


def _file_lock():
    """Exclusive lock on logs\\.instance.lock -- released when the process ends."""
    try:
        import msvcrt

        path = LOG_DIR / ".instance.lock"
        path.parent.mkdir(exist_ok=True)
        handle = open(path, "a+", encoding="utf-8")  # noqa: SIM115 - kept open on purpose
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            handle.close()
            return None
        return handle
    except Exception:
        return object()


def startup_command() -> str:
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    exe = pythonw if pythonw.exists() else Path(sys.executable)
    return f'"{exe}" "{BASE_DIR / "clap_launcher.py"}" --quiet'


def install_startup() -> int:
    import winreg

    command = startup_command()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, command)
    except PermissionError:
        print("เขียน registry ไม่ได้ (ถูกบล็อกสิทธิ์) -- ลองรันด้วยสิทธิ์ผู้ใช้ปกติ")
        return 1
    except OSError as exc:
        print(f"ตั้งค่าไม่สำเร็จ: {exc}")
        return 1
    print("เปิดโปรแกรมอัตโนมัติทุกครั้งที่ล็อกอิน Windows แล้ว")
    print(f"  {command}")
    print("ยกเลิกได้ด้วย remove-startup.bat")
    return 0


def remove_startup() -> int:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, APP_NAME)
        print("ยกเลิกการเปิดโปรแกรมอัตโนมัติแล้ว")
        return 0
    except FileNotFoundError:
        print("ยังไม่ได้ตั้งให้เปิดอัตโนมัติอยู่แล้ว")
        return 0
    except OSError as exc:
        print(f"ลบไม่สำเร็จ: {exc}")
        return 1


# -------------------------------------------------------------------- listener
class ClapListener:
    """Owns the microphone stream, the detector and the pattern logic."""

    def __init__(
        self,
        config: dict,
        runner: ActionRunner,
        logger: logging.Logger,
        device=None,
        monitor: bool = False,
        once: bool = False,
        quiet: bool = False,
    ) -> None:
        self.config = config
        self.settings = config.get("settings", {})
        self.runner = runner
        self.logger = logger
        # --device wins, then "device" from config.json, then the OS default.
        self.device_arg = device if device is not None else self.settings.get("device")
        self.monitor = monitor
        self.once = once
        self.quiet = quiet

        self.detector_settings = DetectorSettings.from_config(self.settings)
        self.preferred_rate = int(self.settings.get("samplerate") or 16000)
        self.pattern_window = float(self.settings.get("pattern_window_ms", 700.0))
        self.cooldown = float(self.settings.get("cooldown_ms", 1200.0)) / 1000.0
        self.eager = bool(self.settings.get("eager", True))
        self.beep = bool(self.settings.get("beep", True))

        self.grouper = ClapPatternGrouper(
            window_ms=self.pattern_window, known_counts=runner.known_counts(), eager=self.eager
        )
        self._stop = threading.Event()
        self._last_fire = -1e9
        self._block_ms = 20.0

    # ------------------------------------------------------------------ control
    def stop(self) -> None:
        self._stop.set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    # ------------------------------------------------------------------ audio
    def _select_audio(self, sd) -> tuple[int | None, int]:
        """Resolve device + sample rate, tolerating a just-booted audio stack."""
        last_error: Exception | None = None
        for attempt in range(12):
            try:
                try:
                    device = resolve_device(sd, self.device_arg)
                except DeviceNotFound as exc:
                    self.logger.warning("%s -- ใช้ไมโครโฟนตัวหลักของระบบแทน", exc)
                    device = None
                return device, choose_samplerate(sd, device, self.preferred_rate)
            except SystemExit as exc:  # choose_samplerate() reports this way
                last_error = exc
            except Exception as exc:  # PortAudio not ready yet, device busy ...
                last_error = exc
            self.logger.warning("ยังเปิดไมโครโฟนไม่ได้ (%s) -- ลองใหม่ใน 3 วินาที", last_error)
            if self._stop.wait(3.0):
                break
        raise SystemExit(str(last_error) if last_error else "เปิดไมโครโฟนไม่ได้")

    def run(self, sd) -> int:
        device, samplerate = self._select_audio(sd)
        detector = ClapDetector(samplerate, self._block_ms, self.detector_settings)
        block = detector.block_size

        info = sd.query_devices(device, "input")
        self.logger.info("ไมโครโฟน: %s", info["name"])
        self.logger.info("ฟังที่ %.0f Hz, บล็อกละ %.0f ms", samplerate, self._block_ms)
        self.logger.info("ความไว: floor + %.0f dB | pattern window %.0f ms", self.detector_settings.sensitivity_db,
                         self.pattern_window)
        if not self.quiet:
            self.logger.info("พร้อมแล้ว -- ลองปรบมือ! (Ctrl+C เพื่อออก)")

        audio_queue: queue.Queue = queue.Queue(maxsize=64)
        overflows = 0

        def callback(indata, frames, time_info, status) -> None:
            nonlocal overflows
            if status:
                self.logger.debug("สถานะสตรีม: %s", status)
            try:
                audio_queue.put_nowait(indata[:, 0].copy())
            except queue.Full:
                overflows += 1
                if overflows % 100 == 1:
                    self.logger.debug("audio queue เต็ม (ทิ้ง %d บล็อก)", overflows)

        first = True
        while not self._stop.is_set():
            try:
                with sd.InputStream(
                    device=device,
                    channels=1,
                    samplerate=samplerate,
                    blocksize=block,
                    dtype="float32",
                    callback=callback,
                ):
                    if not first:
                        self.logger.info("เชื่อมต่อไมโครโฟนใหม่แล้ว")
                    first = False
                    self._loop(detector, audio_queue)
                    return 0
            except (KeyboardInterrupt, SystemExit):
                raise
            except Exception as exc:  # device unplugged, driver reset, ...
                if self._stop.is_set():
                    break
                self.logger.warning("สตรีมเสียงขาด: %s -- ลองเชื่อมต่อใหม่ใน 3 วินาที", exc)
                time.sleep(3)
        return 0

    def _loop(self, detector: ClapDetector, audio_queue: queue.Queue) -> None:
        last_meter = 0.0
        while not self._stop.is_set():
            try:
                block = audio_queue.get(timeout=0.2)
            except queue.Empty:
                now = time.monotonic()
                self._flush_pattern(now)
                if self.monitor and now - last_meter > 0.1:
                    self._render_meter(detector)
                    last_meter = now
                continue

            now = time.monotonic()
            if detector.process(block):
                self._on_clap(now, detector)
            self._flush_pattern(now)

            if self.monitor and now - last_meter > 0.1:
                self._render_meter(detector)
                last_meter = now

    # --------------------------------------------------------------- patterns
    def _on_clap(self, now: float, detector: ClapDetector) -> None:
        self.logger.debug("พบเสียงปรบมือ (%.1f dB, floor %.1f dB)", detector.last_db, detector.floor_db)
        for count in self.grouper.on_clap(now):
            self._fire(count, now)
        if self.monitor:
            self._render_meter(detector)

    def _flush_pattern(self, now: float) -> None:
        for count in self.grouper.tick(now):
            self._fire(count, now)

    def _fire(self, count: int, now: float) -> None:
        if not self.runner.has(count):
            # e.g. a single clap when only 2/3/4 claps are configured: ignore it
            self.logger.debug("ปรบมือ %d ครั้ง แต่ไม่ได้ตั้งค่า action ไว้ -- ข้าม", count)
            return
        if now - self._last_fire < self.cooldown:
            self.logger.debug("ข้ามการสั่งงาน (cooldown %.1f วิ หลังคำสั่งล่าสุด)", self.cooldown)
            return
        self._last_fire = now
        if self.beep:
            threading.Thread(target=_beep, daemon=True).start()
        self.runner.run(count)
        if self.once:
            self.logger.info("โหมด --once: หยุดหลังสั่งงานครั้งแรก")
            self.stop()

    # ------------------------------------------------------------------- meter
    def _render_meter(self, detector: ClapDetector) -> None:
        """One-line live level meter (only with --monitor)."""
        if sys.stdout is None or not sys.stdout.isatty():
            return
        floor, thr, db = detector.floor_db, detector.threshold_db, detector.last_db
        low, high = floor - 15.0, thr + 15.0
        span = max(10.0, high - low)
        width = 40

        def cell(value: float) -> int:
            return max(0, min(width - 1, int(round((value - low) / span * (width - 1)))))

        pos, thr_pos = cell(db), cell(thr)
        cells = ["-"] * width
        for i in range(pos):
            cells[i] = "#"
        cells[thr_pos] = "|" if cells[thr_pos] != "#" else "!"
        bar = "".join(cells)

        state = "CLAP!" if db >= thr else "     "
        line = (
            f"[{bar}] {db:6.1f} dB  floor {floor:6.1f}  thr {thr:6.1f}  {state}"
            f"  claps={detector.clap_count}  pending={self.grouper.count}"
        )
        sys.stdout.write("\r" + line[:130].ljust(130))
        sys.stdout.flush()


def _beep() -> None:
    try:
        import winsound

        winsound.Beep(1600, 60)
    except Exception:
        pass


# ----------------------------------------------------------------- calibration
def _record_levels(
    sd, device, detector: ClapDetector, seconds: float, label: str
) -> tuple[list[float], list]:
    """Capture for ``seconds``; return per-block dB levels plus the raw blocks."""
    block = detector.block_size
    total = max(1, int(seconds * detector.samplerate / block))
    levels: list[float] = []
    blocks: list = []
    with sd.InputStream(
        device=device, channels=1, samplerate=detector.samplerate, blocksize=block, dtype="float32"
    ) as stream:
        for i in range(total):
            data, _overflow = stream.read(block)
            samples = data[:, 0]
            detector.process(samples)
            levels.append(detector.last_db)
            blocks.append(samples.copy())
            if sys.stdout is not None and sys.stdout.isatty():
                sys.stdout.write(f"\r  {label} {i + 1}/{total}  {detector.last_db:6.1f} dB   ")
                sys.stdout.flush()
    if sys.stdout is not None and sys.stdout.isatty():
        sys.stdout.write("\n")
    return levels, blocks


def run_calibration(sd, device_arg, seconds: float, save: bool, config_path: str | None) -> int:
    """Two-step calibration: measure the room, then measure the user's claps."""
    import numpy as np

    config = load_config(config_path)
    wanted = device_arg if device_arg is not None else config["settings"].get("device")
    try:
        device = resolve_device(sd, wanted)
    except DeviceNotFound as exc:
        print(f"{exc} -- ใช้ไมโครโฟนตัวหลักของระบบแทน")
        device = None
    samplerate = choose_samplerate(sd, device, int(config["settings"].get("samplerate") or 16000))
    base = DetectorSettings.from_config(config["settings"])
    detector = ClapDetector(samplerate, 20.0, base)

    quiet_secs = max(2.0, float(seconds))
    print(f"ขั้นที่ 1/2: วัดเสียงห้อง {quiet_secs:.0f} วินาที -- กรุณาเงียบ ๆ (อย่าปรบมือ)")
    quiet_levels, _ = _record_levels(sd, device, detector, quiet_secs, "วัดเสียงห้อง")
    ambient = float(np.percentile(quiet_levels, 85.0))

    clap_secs = max(4.0, quiet_secs)
    print(f"ขั้นที่ 2/2: ปรบมือ 3 ครั้ง ห่างกันประมาณครึ่งวินาที ({clap_secs:.0f} วินาที)")
    detector.reset_floor(ambient)
    clap_levels, clap_blocks = _record_levels(sd, device, detector, clap_secs, "ฟังเสียงปรบมือ")
    clap_peak = float(np.percentile(clap_levels, 99.0))
    gap = clap_peak - ambient
    detected = detector.clap_count

    print(f"\nเสียงรบกวนพื้นฐาน (floor) : {ambient:6.1f} dB")
    print(f"เสียงปรบมือที่ดังสุด      : {clap_peak:6.1f} dB  (ห่างจากพื้น {gap:+.1f} dB)")
    print(f"ตัวตรวจจับได้ระหว่างวัด   : {detected} ครั้ง")

    if gap < 8.0:
        print("\n[!] ได้ยินเสียงปรบมือเบามาก หรือไมโครโฟนไม่ได้รับเสียงเลย")
        print("    ลองขยับปาก/มือให้ใกล้ไมค์ขึ้น เพิ่ม gain ใน Windows แล้วรัน --calibrate ใหม่")
        return 1

    sensitivity = float(np.clip(round(gap * 0.55), 10.0, 28.0))
    min_peak = float(np.clip(round(clap_peak - gap * 0.55), -75.0, -10.0))

    # Replay the claps we just recorded with the proposed settings, as proof.
    trial = replace(base, sensitivity_db=sensitivity, min_peak_db=min_peak)
    probe = ClapDetector(samplerate, 20.0, trial)
    probe.reset_floor(ambient)
    replay = sum(1 for block in clap_blocks if probe.process(block))

    print("\nค่าแนะนำ:")
    print(f'  "sensitivity_db": {sensitivity:.0f}')
    print(f'  "min_peak_db": {min_peak:.0f}')
    print(f"  ทดลองย้อนหลังกับเสียงที่อัดไว้: ตรวจได้ {replay} ครั้ง")
    if replay == 0:
        print("  [i] ตัวเลขนี้ยังจับไม่ได้ -- ลองลด sensitivity_db เองใน config.json (เช่น 12)")

    if save:
        settings = config.setdefault("settings", {})
        settings["sensitivity_db"] = sensitivity
        settings["min_peak_db"] = min_peak
        path = save_config(config, config_path)
        print(f"\nบันทึกลง {path} แล้ว -- รันโปรแกรมใหม่เพื่อใช้ค่านี้")
    else:
        print("\n(เพิ่ม --save เพื่อเขียนค่านี้ลง config.json ให้อัตโนมัติ)")
    return 0


# --------------------------------------------------------------------- main
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="clap_launcher",
        description="ปรบมือเพื่อสั่ง Windows เปิดแอป (Clap Launcher)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "ตัวอย่าง:\n"
            "  python clap_launcher.py               เริ่มฟัง\n"
            "  python clap_launcher.py --monitor     ดูมาตรวัดเสียง (ปรับความไว)\n"
            "  python clap_launcher.py --dry-run     ลองโดยไม่เปิดแอปจริง\n"
            "  python clap_launcher.py --list-devices\n"
            "  python clap_launcher.py --calibrate --save\n"
            "  python clap_launcher.py --install-startup\n"
        ),
    )
    parser.add_argument("--config", help="path ของ config.json (ค่าเริ่มต้น: ข้าง ๆ ไฟล์นี้)")
    parser.add_argument("--device", help="เลขหรือชื่อบางส่วนของไมโครโฟน")
    parser.add_argument("--list-devices", action="store_true", help="แสดงไมโครโฟนทั้งหมดแล้วจบ")
    parser.add_argument("--monitor", "-m", action="store_true", help="แสดงมาตรวัดเสียงแบบเรียลไทม์")
    parser.add_argument("--dry-run", action="store_true", help="ไม่เปิดแอปจริง แค่บันทึกว่าจะทำอะไร")
    parser.add_argument("--once", action="store_true", help="สั่งงานครั้งเดียวแล้วจบ")
    parser.add_argument("--quiet", "-q", action="store_true", help="ไม่พิมพ์ออกหน้าจอ (ใช้กับ startup)")
    parser.add_argument("--verbose", "-v", action="store_true", help="log ละเอียด")
    parser.add_argument("--calibrate", nargs="?", const=4.0, type=float, metavar="SECONDS",
                        help="วัดเสียงห้องแล้วให้ผู้ใช้ปรบมือ จากนั้นแนะนำค่าความไว")
    parser.add_argument("--save", action="store_true", help="บันทึกผล --calibrate ลง config.json")
    parser.add_argument("--install-startup", action="store_true", help="ให้เปิดอัตโนมัติเมื่อล็อกอิน")
    parser.add_argument("--remove-startup", action="store_true", help="ยกเลิกการเปิดอัตโนมัติ")
    parser.add_argument("--no-mutex", action="store_true", help="อนุญาตให้รันซ้อนกันหลายตัว (สำหรับทดสอบ)")
    parser.add_argument("--test-action", type=int, metavar="N",
                        help="ลองสั่งงานของ 'ปรบมือ N ครั้ง' ทันที โดยไม่ต้องปรบมือ (ไว้ทดสอบ)")
    parser.add_argument("--version", action="version", version=f"Clap Launcher {VERSION}")
    return parser


def main(argv: list[str] | None = None) -> int:
    setup_console()
    args = build_parser().parse_args(argv)

    if args.list_devices:
        print_devices(load_sounddevice())
        return 0
    if args.install_startup:
        return install_startup()
    if args.remove_startup:
        return remove_startup()

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"ตั้งค่าไม่ถูกต้อง: {exc}")
        return 2

    sd = load_sounddevice()
    if args.calibrate is not None:
        return run_calibration(sd, args.device, float(args.calibrate), args.save, args.config)

    logger = setup_logging(
        level="DEBUG" if args.verbose else str(config["settings"].get("log_level", "INFO")),
        quiet=args.quiet,
        meter=args.monitor,
    )
    if args.dry_run:
        logger.info("โหมด dry-run: จะไม่เปิดแอปจริง")

    runner = ActionRunner(config, dry_run=args.dry_run, log=logger.info)
    configured = ", ".join(
        f"{n} ครั้ง → " + " + ".join(describe(step) for step in runner.actions[n])
        for n in runner.known_counts()
    )
    logger.info("ตั้งค่าไว้: %s", configured)
    if is_elevated():
        logger.warning(
            "กำลังรันในสิทธิ์ Administrator -- แอปจาก Microsoft Store "
            "(Calculator, Notepad ฯลฯ) จะเปิดไม่ขึ้น ให้รันแบบผู้ใช้ปกติ"
        )

    if args.test_action is not None:
        count = int(args.test_action)
        if not runner.has(count):
            print(f"ยังไม่ได้ตั้ง action สำหรับ {count} ครั้ง (ที่ตั้งไว้: {runner.known_counts()})")
            return 2
        ok = runner.run(count)
        time.sleep(2.2)  # ให้ watchdog รายงานได้ว่าแอปเปิดแล้วปิดทันทีหรือไม่
        return 0 if ok else 1

    mutex = None
    if not args.no_mutex:
        mutex = single_instance_mutex()
        if mutex is None:
            logger.warning("มี Clap Launcher อีกตัวทำงานอยู่แล้ว -- ออก")
            return 0

    listener = ClapListener(
        config,
        runner,
        logger,
        device=args.device,
        monitor=args.monitor,
        once=args.once,
        quiet=args.quiet,
    )

    def _on_sigterm(_signum, _frame):
        listener.stop()

    try:
        signal.signal(signal.SIGTERM, _on_sigterm)
    except (ValueError, OSError):
        pass

    try:
        return listener.run(sd)
    except KeyboardInterrupt:
        logger.info("ผู้ใช้กด Ctrl+C -- จบการทำงาน")
        return 0
    finally:
        listener.stop()


def _log_crash() -> None:
    """Write an unexpected crash to logs\\crash.log (pythonw hides stdout)."""
    import traceback

    try:
        LOG_DIR.mkdir(exist_ok=True)
        with open(LOG_DIR / "crash.log", "a", encoding="utf-8") as handle:
            handle.write(time.strftime("===== %Y-%m-%d %H:%M:%S =====\n"))
            traceback.print_exc(file=handle)
    except Exception:
        pass


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:
        _log_crash()
        raise
