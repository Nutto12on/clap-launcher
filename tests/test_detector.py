"""Synthetic-signal tests for the clap detector and the pattern grouper.

Run:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from detector import ClapDetector, ClapPatternGrouper, DetectorSettings  # noqa: E402

SR = 16000
BLOCK = 320  # 20 ms


# --------------------------------------------------------------- generators
def ambient(seconds: float, rms: float = 0.005, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return (rng.standard_normal(int(SR * seconds)) * rms).astype(np.float32)


def clap_burst(amp: float = 0.5, length: float = 0.12, seed: int = 3) -> np.ndarray:
    """Broadband noise with a ~2 ms attack and ~25 ms exponential decay."""
    rng = np.random.default_rng(seed)
    n = int(SR * length)
    t = np.arange(n) / SR
    attack = np.minimum(1.0, t / 0.002)
    decay = np.exp(-t / 0.025)
    return (rng.standard_normal(n) * attack * decay * amp).astype(np.float32)


def speech_like(seconds: float, amp: float = 0.35) -> np.ndarray:
    """Voiced 'speech': 180 Hz harmonic stack with syllable-rate amplitude
    modulation and a little fricative noise -- the classic false trigger."""
    rng = np.random.default_rng(11)
    n = int(SR * seconds)
    t = np.arange(n) / SR
    voice = np.zeros(n)
    for harmonic in range(1, 41):
        voice += np.sin(2 * np.pi * 180 * harmonic * t) / harmonic
    voice *= amp * 0.5
    syllables = 0.35 + 0.65 * (0.5 + 0.5 * np.sin(2 * np.pi * 4.0 * t))
    hiss = rng.standard_normal(n) * amp * 0.05
    return ((voice * syllables) + hiss).astype(np.float32)


def build(track: list[tuple[float, np.ndarray]], total: float, bed: np.ndarray | None = None) -> np.ndarray:
    """Place bursts on a timeline (seconds, samples)."""
    n = int(SR * total)
    out = bed.copy() if bed is not None else np.zeros(n, dtype=np.float32)
    if len(out) < n:
        out = np.pad(out, (0, n - len(out)))
    for at, samples in track:
        start = int(at * SR)
        end = min(n, start + len(samples))
        out[start:end] += samples[: end - start]
    return out


def run_detector(samples: np.ndarray, eager: bool = True, window_ms: float = 700.0) -> list[int]:
    """Feed an array block by block, return the fired pattern lengths."""
    det = ClapDetector(SR, block_ms=BLOCK / SR * 1000, settings=DetectorSettings())
    grouper = ClapPatternGrouper(window_ms=window_ms, known_counts=(1, 2, 3), eager=eager)
    fired: list[int] = []
    for start in range(0, len(samples) - BLOCK, BLOCK):
        block = samples[start : start + BLOCK]
        t = start / SR
        if det.process(block):
            fired.extend(grouper.on_clap(t))
        fired.extend(grouper.tick(t))
    fired.extend(grouper.tick(len(samples) / SR + 1.0))
    return fired


# --------------------------------------------------------------- test cases
class TestClapDetection(unittest.TestCase):
    def test_single_clap(self) -> None:
        self.assertEqual(run_detector(build([(0.5, clap_burst())], 1.6)), [1])

    def test_two_claps(self) -> None:
        track = [(0.4, clap_burst()), (0.75, clap_burst(amp=0.45))]
        self.assertEqual(run_detector(build(track, 2.0)), [2])

    def test_three_claps(self) -> None:
        track = [(0.3, clap_burst()), (0.6, clap_burst()), (0.9, clap_burst())]
        self.assertEqual(run_detector(build(track, 2.4)), [3])

    def test_separate_patterns(self) -> None:
        track = [(0.3, clap_burst()), (1.9, clap_burst())]
        self.assertEqual(run_detector(build(track, 3.0)), [1, 1])

    def test_triple_after_pair_is_two_patterns(self) -> None:
        track = [(0.3, clap_burst()), (0.6, clap_burst()), (1.8, clap_burst()), (2.1, clap_burst())]
        self.assertEqual(run_detector(build(track, 3.0)), [2, 2])

    def test_soft_clap_below_absolute_floor_ignored(self) -> None:
        quiet = clap_burst(amp=0.0015)
        self.assertEqual(run_detector(build([(0.6, quiet)], 1.6)), [])

    def test_low_bass_rejected(self) -> None:
        t = np.arange(int(SR * 2.0)) / SR
        bass = (0.9 * np.sin(2 * np.pi * 70 * t)).astype(np.float32)
        self.assertEqual(run_detector(bass), [])

    def test_sustained_noise_rejected(self) -> None:
        noise = (np.random.default_rng(5).standard_normal(int(SR * 3.0)) * 0.15).astype(np.float32)
        self.assertEqual(run_detector(noise), [])

    def test_speech_rejected(self) -> None:
        bed = ambient(0.3)
        voice = speech_like(2.2)
        samples = np.concatenate([bed, voice, ambient(0.5)])
        self.assertEqual(run_detector(samples), [])

    def test_silence_is_silent(self) -> None:
        self.assertEqual(run_detector(ambient(2.0, rms=0.0005)), [])

    def test_clap_over_bass_still_detected(self) -> None:
        t = np.arange(int(SR * 2.0)) / SR
        bass = (0.5 * np.sin(2 * np.pi * 90 * t)).astype(np.float32)
        track = [(0.8, clap_burst(amp=0.45))]
        self.assertEqual(run_detector(build(track, 2.0, bed=bass)), [1])

    def test_dead_microphone_never_triggers(self) -> None:
        self.assertEqual(run_detector(np.zeros(SR * 2, dtype=np.float32)), [])


class TestGrouper(unittest.TestCase):
    def test_eager_fire_on_final_count(self) -> None:
        g = ClapPatternGrouper(window_ms=500, known_counts=(1, 2), eager=True)
        self.assertEqual(g.on_clap(0.0), [])
        self.assertEqual(g.on_clap(0.3), [2])

    def test_waits_when_longer_pattern_exists(self) -> None:
        g = ClapPatternGrouper(window_ms=500, known_counts=(1, 2, 3), eager=True)
        self.assertEqual(g.on_clap(0.0), [])
        self.assertEqual(g.on_clap(0.3), [])
        self.assertEqual(g.on_clap(0.6), [3])

    def test_window_flush_emits_last_count(self) -> None:
        g = ClapPatternGrouper(window_ms=500, known_counts=(1, 2, 3), eager=True)
        self.assertEqual(g.on_clap(0.0), [])
        self.assertEqual(g.on_clap(0.3), [])
        self.assertEqual(g.tick(0.79), [])
        self.assertEqual(g.tick(0.80), [2])

    def test_gap_restarts_pattern(self) -> None:
        g = ClapPatternGrouper(window_ms=500, known_counts=(1,), eager=True)
        self.assertEqual(g.on_clap(0.0), [1])
        self.assertEqual(g.on_clap(1.2), [1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
