from __future__ import annotations

import json
from pathlib import Path

import numpy as np


def _plain(o):
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return round(float(o), 5)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o))


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, default=_plain, ensure_ascii=False) + "\n")


def boot_ci(values, n: int = 2000, seed: int = 7) -> tuple[float, float]:
    """95% bootstrap interval for a mean, resampling players."""
    v = np.asarray(values, float)
    idx = np.random.default_rng(seed).integers(0, len(v), (n, len(v)))
    lo, hi = np.percentile(v[idx].mean(1), [2.5, 97.5])
    return float(lo), float(hi)
