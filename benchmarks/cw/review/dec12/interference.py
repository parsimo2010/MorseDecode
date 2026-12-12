"""Independent narrow-line diagnostic for low in-band SINR, with no effect on the copy."""

import numpy as np
from scipy import fft

RATE = 8000


def assess(samples, pitch, width):
    """Measure the strongest other narrow peak relative to the selected Morse carrier.

    Hann spectra span up to 512 ms, at half-hop. Ratios use a common receiver
    passband. A narrow peak does not by itself imply that the neighbour sends CW.
    """
    x = np.asarray(samples, dtype="f")
    n = min(len(x), 4096)
    if n < 1600:
        return dict(method="neighbour-v1", status="short")
    parts = np.lib.stride_tricks.sliding_window_view(x, n)[:: n // 2]
    window = np.hanning(n).astype("f")
    lower, upper = 210, 510
    bands = fft.rfft(parts * window, n=4096, axis=-1)[:, lower:upper]
    power = np.mean(abs(bands) ** 2, axis=0)
    if not np.max(power) > 0:
        return dict(method="neighbour-v1", status="empty")
    freqs = np.arange(lower, upper) * (RATE / 4096) - pitch
    off = abs(freqs)
    main = off <= 10
    far = (off >= 37) & (off <= min(205, width * 0.43))
    farbins = np.flatnonzero(far)
    if len(farbins) < 10 or not np.any(main):
        return dict(method="neighbour-v1", status="limited")
    strongest = int(farbins[power[far].argmax()])
    edge = float(freqs[strongest])
    peak = float(power[strongest])
    target = float(np.max(power[main]))
    floor = float(np.median(power[far & (abs(freqs - edge) > 8)]))
    db = 10 * np.log10((peak + 1e-15) / (target + 1e-15))
    db_floor = 10 * np.log10((peak + 1e-15) / (floor + 1e-15))
    candidate = bool(db >= -16 and db_floor >= 12)
    return dict(
        method="neighbour-v1",
        status="peak" if candidate else "below-threshold",
        offset_hz=round(edge, 2),
        db_relative=round(float(db), 2),
        above_floor_db=round(float(db_floor), 2),
        segments=len(parts),
    )
