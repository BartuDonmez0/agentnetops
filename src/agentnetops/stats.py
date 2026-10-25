"""Küçük örneklem istatistikleri. 16/16 gibi oranlar tek başına yanıltıcıdır; güven aralığıyla raporlanır."""

from __future__ import annotations

import math


def wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson skor aralığı (varsayılan %95). n=0 için (0, 1)."""
    if n <= 0:
        return 0.0, 1.0
    if not 0 <= successes <= n:
        raise ValueError("başarı sayısı 0..n aralığında olmalı")
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def fmt_rate(successes: int, n: int) -> str:
    """'16/16 (%100, GA %81–100)' biçimi."""
    if n <= 0:
        return "–"
    lo, hi = wilson(successes, n)
    return f"{successes}/{n} (%{round(100 * successes / n)}, GA %{round(100 * lo)}–{round(100 * hi)})"
