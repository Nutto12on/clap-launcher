"""Clap detection core (numpy only -- no audio device access, easy to unit-test).

A clap is treated as a sound that is:

* loud compared with the adaptive noise floor (``sensitivity_db``),
* a *sharp* transient (jumps by ``rise_db`` within one 20 ms block),
* bright (high-frequency dominated, see ``brightness_min``),
* short (12-250 ms).  Sustained loud sounds -- music, speech, a fan --
  fail the duration test, so the detector stays quiet in a noisy room.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

_EPS = 1e-12
_DB_FLOOR = -100.0


@dataclass
class DetectorSettings:
    """Tunable knobs.  All levels are dBFS RMS of the high-passed signal."""

    sensitivity_db: float = 18.0
    """How far above the adaptive noise floor a clap must be."""

    min_peak_db: float = -45.0
    """Absolute peak level required; stops a silent/muted microphone from
    triggering on nothing but the noise floor."""

    rise_db: float = 8.0
    """Minimum jump between two consecutive analysis blocks."""

    brightness_min: float = 0.45
    """Minimum high-passed/broadband RMS ratio at 16 kHz (a clap is noisy,
    a bass drum or a voice is not).  Scaled automatically for other rates."""

    min_clap_ms: float = 12.0
    max_clap_ms: float = 250.0

    refractory_ms: float = 150.0
    """Minimum gap before another clap may be detected."""

    floor_start_db: float = -60.0
    floor_min_db: float = -90.0
    floor_max_db: float = -20.0

    def to_dict(self) -> dict:
        return {
            "sensitivity_db": self.sensitivity_db,
            "min_peak_db": self.min_peak_db,
            "rise_db": self.rise_db,
            "brightness_min": self.brightness_min,
            "min_clap_ms": self.min_clap_ms,
            "max_clap_ms": self.max_clap_ms,
            "refractory_ms": self.refractory_ms,
        }

    @classmethod
    def from_config(cls, cfg: dict) -> "DetectorSettings":
        """Build from a config mapping, ignoring unknown keys."""
        fields = cls.__dataclass_fields__
        kwargs = {k: v for k, v in (cfg or {}).items() if k in fields and v is not None}
        return cls(**kwargs)


class ClapDetector:
    """Feed 20 ms blocks; ``process()`` returns True for every accepted clap."""

    def __init__(
        self,
        samplerate: int = 16000,
        block_ms: float = 20.0,
        settings: DetectorSettings | None = None,
    ) -> None:
        self.settings = settings or DetectorSettings()
        self.samplerate = int(samplerate)
        self.block_ms = float(block_ms)
        self.block_size = max(32, int(round(self.samplerate * self.block_ms / 1000.0)))

        # The diff "high-pass" gets weaker as sample rate grows, so normalise
        # the brightness threshold back to its 16 kHz meaning.
        self._brightness_gate = self.settings.brightness_min * (16000.0 / self.samplerate)
        self._release_db = max(6.0, self.settings.sensitivity_db * 0.35)

        self._prev_sample = np.float32(0.0)
        self._prev_db = _DB_FLOOR
        self._smooth_db = self.settings.floor_start_db
        self._floor_db = self.settings.floor_start_db
        self._state = "idle"  # "idle" | "cand"
        self._cand_blocks = 0
        self._cand_peak_db = _DB_FLOOR
        self._last_clap_t = -1e9
        self._t = 0.0
        self._blocks = 0
        self._last_db = _DB_FLOOR
        self._last_brightness = 0.0
        self.clap_count = 0

    # ------------------------------------------------------------------ API
    @property
    def last_db(self) -> float:
        return self._last_db

    @property
    def floor_db(self) -> float:
        return self._floor_db

    @property
    def threshold_db(self) -> float:
        return self._floor_db + self.settings.sensitivity_db

    @property
    def state(self) -> str:
        return self._state

    def process(self, block: np.ndarray) -> bool:
        """Analyse one block.  Returns True when a clap was accepted."""
        x = np.asarray(block, dtype=np.float32).reshape(-1)
        if x.size == self.block_size:
            return self._process_block(x)
        # Be forgiving with odd block sizes (tests, odd devices).
        accepted = False
        for start in range(0, max(x.size, 1), self.block_size):
            chunk = x[start : start + self.block_size]
            if chunk.size < self.block_size:
                chunk = np.pad(chunk, (0, self.block_size - chunk.size))
            accepted = self._process_block(chunk) or accepted
        return accepted

    def reset_floor(self, db: float | None = None) -> None:
        """Pin the noise floor (e.g. after a calibration measurement)."""
        if db is not None:
            self._floor_db = float(np.clip(db, self.settings.floor_min_db, self.settings.floor_max_db))
            self._smooth_db = self._floor_db

    # ------------------------------------------------------------- internal
    def _process_block(self, x: np.ndarray) -> bool:
        cfg = self.settings
        self._t += self.block_ms / 1000.0
        self._blocks += 1

        diff = np.diff(x, prepend=self._prev_sample)
        self._prev_sample = np.float32(x[-1])

        rms_diff = math.sqrt(float(np.mean(diff * diff)) + _EPS)
        rms_raw = math.sqrt(float(np.mean(x * x)) + _EPS)
        db = max(_DB_FLOOR, 20.0 * math.log10(rms_diff + 1e-10))
        brightness = rms_diff / (rms_raw + 1e-9)

        self._last_db = db
        self._last_brightness = brightness
        self._update_floor(db)

        rise = db - max(self._prev_db, self._smooth_db)
        self._prev_db = db
        self._smooth_db += 0.35 * (db - self._smooth_db)

        threshold = self.threshold_db

        if self._state == "idle":
            loud_enough = db >= threshold and db >= cfg.min_peak_db
            sharp = rise >= cfg.rise_db
            bright = brightness >= self._brightness_gate
            cooldown = (self._t - self._last_clap_t) * 1000.0 >= cfg.refractory_ms
            if loud_enough and sharp and bright and cooldown:
                self._state = "cand"
                self._cand_blocks = 1
                self._cand_peak_db = db
            return False

        # state == "cand"
        self._cand_blocks += 1
        if db > self._cand_peak_db:
            self._cand_peak_db = db
        duration_ms = self._cand_blocks * self.block_ms

        # The burst ends when it has decayed relative to its own peak, so a
        # constant background (music, bass, a fan) cannot keep a clap "open"
        # forever the way an absolute threshold would.
        quiet_again = db <= self._cand_peak_db - self._release_db

        if duration_ms > cfg.max_clap_ms:
            # Something loud that never stopped: music, a shout, a fan.
            self._state = "idle"
            self._last_clap_t = self._t
            return False

        if quiet_again and duration_ms >= cfg.min_clap_ms and self._cand_peak_db >= cfg.min_peak_db:
            self._state = "idle"
            self._last_clap_t = self._t
            self.clap_count += 1
            return True

        return False

    def _update_floor(self, db: float) -> None:
        """Track the ambient level: drop fast, rise in about a second.

        Rising quickly matters in practice: when music or a fan starts, the
        threshold has to follow it, otherwise the detector keeps "seeing"
        claps in the background.  A clap itself only lasts a few blocks, so
        it barely moves the floor.
        """
        if db < self._floor_db:
            self._floor_db += (db - self._floor_db) * 0.08
        else:
            self._floor_db += (db - self._floor_db) * 0.02
        self._floor_db = float(
            np.clip(self._floor_db, self.settings.floor_min_db, self.settings.floor_max_db)
        )


class ClapPatternGrouper:
    """Turns a stream of clap timestamps into a pattern length (1, 2, 3 ...).

    Claps separated by less than ``window_ms`` belong to the same pattern.
    With ``eager`` enabled, a pattern fires as soon as its length matches a
    configured action and no longer pattern is configured.
    """

    def __init__(self, window_ms: float = 700.0, known_counts=(), eager: bool = True) -> None:
        self.window = window_ms / 1000.0
        self.known = tuple(sorted(known_counts))
        self.eager = eager
        self.count = 0
        self.last_t: float | None = None
        self.fired = False
        self._max_known = max(self.known) if self.known else 0

    def on_clap(self, now: float) -> list[int]:
        out: list[int] = []
        if self.last_t is not None and now - self.last_t > self.window:
            out.extend(self._flush())
        self.count += 1
        self.last_t = now
        self.fired = False
        if self.eager and self.count in self.known and self.count >= self._max_known:
            out.append(self.count)
            self._reset()
        return out

    def tick(self, now: float) -> list[int]:
        if self.count and not self.fired and self.last_t is not None and now - self.last_t >= self.window:
            return self._flush()
        return []

    def pending(self, now: float) -> int:
        return self.count if self.count and not self.fired else 0

    # ------------------------------------------------------------- internal
    def _flush(self) -> list[int]:
        out: list[int] = []
        if self.count and not self.fired:
            out.append(self.count)
        self._reset()
        return out

    def _reset(self) -> None:
        self.count = 0
        self.last_t = None
        self.fired = False
