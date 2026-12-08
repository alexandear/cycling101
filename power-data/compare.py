# /// script
# requires-python = ">=3.15"
# dependencies = ["fitdecode==0.11.0", "matplotlib==3.11.2", "numpy==2.5.5"]
# ///
"""Compare power and heart rate from two FIT recordings of the same ride.

Usage: uv run compare.py {Easy_Ride,VO2_Workout}
"""

import argparse
from pathlib import Path

import fitdecode
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).parent

# Each workout is recorded as <name>_Garmin_PowerHalo.fit and <name>_Zwift_Elite_Suito_T.fit.
# hr_locked_s: the optical sensor showed the real HR only from this second on (None: no such start-up).
# hr_zoom_min: minute where the HR chart zoom starts (None: same window as the power chart).
WORKOUTS = {
    "Easy_Ride": {"title": "Легка поїздка на станку", "hr_locked_s": 300, "hr_zoom_min": None},
    "VO2_Workout": {"title": "VO2max-тренування на станку", "hr_locked_s": None, "hr_zoom_min": 11},
}

# "Reference" is the device the other one is compared against.
POWER_REF = "Giant Power Halo"
POWER_CMP = "Elite Suito T"
HR_REF = "Garmin HRM-Pro"
HR_CMP = "Scosche Rhythm+"

MAX_LAG_S = 15
HR_WARMUP_S = 120
# Optical HR "cadence lock": the sensor reports cadence instead of HR, far below the strap.
LOCK_HR_GAP = 15
LOCK_CADENCE_TOLERANCE = 3
LOCK_MERGE_GAP_S = 5
INTERVAL_MIN_W = 200
INTERVAL_MIN_S = 120
ZOOM_S = 300
WINDOWS_S = (5, 15, 60, 120, 300, 600, 1200, 1800)

COLOR_REF = "#257de0"
COLOR_CMP = "#f47230"
STYLE_REF = {"color": COLOR_REF, "linestyle": "-"}
STYLE_CMP = {"color": COLOR_CMP, "linestyle": (0, (4, 2))}
TEXT = "#191919"
TEXT_SECONDARY = "#666666"
GRID = "#e6e6e6"


def read_fit(path: Path) -> dict[str, np.ndarray]:
    ts, power, hr, cadence = [], [], [], []
    with fitdecode.FitReader(path) as reader:
        for frame in reader:
            if not isinstance(frame, fitdecode.FitDataMessage) or frame.name != "record":
                continue
            ts.append(frame.get_value("timestamp").timestamp())
            power.append(frame.get_value("power", fallback=None) or 0)
            hr.append(frame.get_value("heart_rate", fallback=None) or np.nan)
            cadence.append(frame.get_value("cadence", fallback=None) or 0)
    return {
        "t": np.array(ts),
        "power": np.array(power, float),
        "hr": np.array(hr, float),
        "cadence": np.array(cadence, float),
    }


def resample(rec: dict[str, np.ndarray], t: np.ndarray) -> dict[str, np.ndarray]:
    """Put a recording on a 1 Hz timeline, interpolating any missing seconds."""
    return {k: np.interp(t, rec["t"], v) for k, v in rec.items() if k != "t"}


def best_lag(a: np.ndarray, b: np.ndarray, valid: np.ndarray | None = None) -> int:
    """Shift (seconds) to apply to b so it best matches a; positive means b lags a.

    Only seconds marked valid in both a and the shifted b take part in the correlation.
    """
    if valid is None:
        valid = np.ones(len(a), bool)

    def corr(lag: int) -> float:
        n = len(a) - abs(lag)
        i, j = (0, lag) if lag >= 0 else (-lag, 0)
        ok = valid[i : i + n] & valid[j : j + n]
        return float(np.corrcoef(a[i : i + n][ok], b[j : j + n][ok])[0, 1])

    return max(range(-MAX_LAG_S, MAX_LAG_S + 1), key=corr)


def shift(x: np.ndarray, lag: int) -> np.ndarray:
    """Return x advanced by lag seconds, edge-padded to keep its length."""
    if lag == 0:
        return x
    if lag > 0:
        return np.concatenate([x[lag:], np.full(lag, x[-1])])
    return np.concatenate([np.full(-lag, x[0]), x[:lag]])


def rolling(x: np.ndarray, window: int) -> np.ndarray:
    return np.convolve(x, np.ones(window) / window, mode="valid")


def smooth(x: np.ndarray, window: int) -> np.ndarray:
    return np.convolve(x, np.ones(window) / window, mode="same")


def power_stats(p: np.ndarray, cadence: np.ndarray) -> dict[str, float]:
    pedaling = p[(cadence > 0) & (p > 0)]
    stats = {
        "Мінімум (з педалюванням)": pedaling.min(),
        "Максимум (1 с)": p.max(),
        "Середня (з педалюванням)": pedaling.mean(),
        "Середня (з нулями)": p.mean(),
    }
    for w in WINDOWS_S:
        stats[f"Найкраща {label(w)}"] = rolling(p, w).max()
    return stats


def hr_stats(hr: np.ndarray, skip: int) -> dict[str, float]:
    """Stats for HR; the minimum ignores the first `skip` seconds of sensor start-up."""
    stats = {
        "Мінімум": hr[skip:].min(),
        "Максимум": hr.max(),
        "Середній": hr.mean(),
    }
    for w in WINDOWS_S:
        stats[f"Найвищий {label(w)}"] = rolling(hr, w).max()
    return stats


def label(seconds: int) -> str:
    return f"{seconds // 60} хв" if seconds >= 60 else f"{seconds} с"


def print_table(title: str, unit: str, ref: tuple[str, dict], cmp: tuple[str, dict]) -> None:
    print(f"\n### {title}\n")
    print(f"| Показник | {ref[0]}, {unit} | {cmp[0]}, {unit} | Різниця | Різниця, % |")
    print("|---|---:|---:|---:|---:|")
    for key, a in ref[1].items():
        b = cmp[1][key]
        print(f"| {key} | {a:.0f} | {b:.0f} | {b - a:+.0f} | {(b - a) / a * 100:+.1f}% |")


def segments(mask: np.ndarray, merge_gap: int = 0, min_len: int = 1) -> list[tuple[int, int]]:
    """Runs of True as [start, end) pairs; runs closer than merge_gap seconds are joined."""
    edges = np.diff(np.concatenate([[0], mask.astype(int), [0]]))
    runs = []
    for start, end in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
        if runs and start - runs[-1][1] <= merge_gap:
            runs[-1] = (runs[-1][0], int(end))
            continue
        runs.append((int(start), int(end)))
    return [(s, e) for s, e in runs if e - s >= min_len]


def mmss(seconds: int) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}"


def busiest_window(x: np.ndarray) -> int:
    """Start index of the ZOOM_S window with the largest power variation."""
    std = [x[i : i + ZOOM_S].std() for i in range(0, len(x) - ZOOM_S, 10)]
    return int(np.argmax(std)) * 10


def style(ax: plt.Axes) -> None:
    ax.set_facecolor("white")
    ax.grid(color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(TEXT_SECONDARY)
    ax.tick_params(colors=TEXT_SECONDARY, labelsize=9)
    ax.yaxis.label.set_color(TEXT_SECONDARY)
    ax.xaxis.label.set_color(TEXT_SECONDARY)


def plot(
    out: Path,
    title: str,
    unit: str,
    minutes: np.ndarray,
    ref: tuple[str, np.ndarray],
    cmp: tuple[str, np.ndarray],
    zoom_start: int,
    subtitle: str,
) -> None:
    fig, axes = plt.subplots(
        3, 1, figsize=(12, 10), height_ratios=(3, 1.4, 2.4), layout="constrained"
    )
    fig.patch.set_facecolor("white")
    fig.suptitle(title, x=0.01, ha="left", fontsize=15, fontweight="bold", color=TEXT)

    overlay, delta, zoom = axes
    for name, y, line in ((*ref, STYLE_REF), (*cmp, STYLE_CMP)):
        overlay.plot(minutes, y, linewidth=1.4, label=name, **line)
    overlay.axvspan(
        minutes[zoom_start], minutes[zoom_start + ZOOM_S - 1], color=GRID, alpha=0.6, lw=0
    )
    overlay.set_ylabel(unit)
    overlay.set_title(f"Уся поїздка. {subtitle}", loc="left", fontsize=11, color=TEXT)
    overlay.legend(loc="upper right", frameon=False, ncols=2, fontsize=10)

    diff = cmp[1] - ref[1]
    delta.plot(minutes, diff, color=TEXT_SECONDARY, linewidth=1)
    delta.axhline(0, color=TEXT, linewidth=0.8)
    delta.axhline(diff.mean(), color=TEXT, linewidth=1.2, linestyle=":")
    delta.set_ylabel(unit)
    delta.set_title(
        f"Різниця: {cmp[0]} − {ref[0]} (крапки — середня, {diff.mean():+.1f} {unit})",
        loc="left",
        fontsize=11,
        color=TEXT,
    )

    span = slice(zoom_start, zoom_start + ZOOM_S)
    for name, y, line in ((*ref, STYLE_REF), (*cmp, STYLE_CMP)):
        zoom.plot(minutes[span], y[span], linewidth=2.2, label=name, **line)
    zoom.set_ylabel(unit)
    zoom.set_xlabel("Час, хв")
    zoom.set_title(
        f"Збільшено: {minutes[zoom_start]:.0f}–{minutes[zoom_start] + ZOOM_S / 60:.0f} хв",
        loc="left",
        fontsize=11,
        color=TEXT,
    )

    for ax in axes:
        style(ax)
    fig.savefig(out, dpi=150)
    plt.close(fig)


def print_agreement(name: str, diff: np.ndarray) -> None:
    print(f"- {name}: середня різниця {diff.mean():+.1f} уд/хв, "
          f"середня абсолютна {np.abs(diff).mean():.1f} уд/хв, "
          f"у межах ±3 уд/хв: {(np.abs(diff) <= 3).mean() * 100:.0f}% часу")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workout", choices=WORKOUTS)
    workout = parser.parse_args().workout
    cfg = WORKOUTS[workout]

    ref_rec = read_fit(HERE / f"{workout}_Garmin_PowerHalo.fit")
    cmp_rec = read_fit(HERE / f"{workout}_Zwift_Elite_Suito_T.fit")
    start = max(ref_rec["t"][0], cmp_rec["t"][0])
    end = min(ref_rec["t"][-1], cmp_rec["t"][-1])
    t = np.arange(start, end + 1)
    halo, zwift = resample(ref_rec, t), resample(cmp_rec, t)

    # Align Zwift's stream to the Edge's clock using the power signal.
    lag = best_lag(halo["power"], zwift["power"])
    zwift = {k: shift(v, lag) for k, v in zwift.items()}

    minutes = (t - start) / 60
    p_ref, p_cmp = halo["power"], zwift["power"]
    hr_ref, hr_cmp = zwift["hr"], halo["hr"]

    # Scosche is paired with the Edge, so its HR is checked against the Halo cadence.
    lock_raw = (hr_ref - hr_cmp > LOCK_HR_GAP) & (
        np.abs(hr_cmp - halo["cadence"]) <= LOCK_CADENCE_TOLERANCE
    )
    lock_runs = segments(lock_raw, LOCK_MERGE_GAP_S, min_len=5)
    lock = np.zeros(len(t), bool)
    near_lock = np.zeros(len(t), bool)
    for s, e in lock_runs:
        lock[s:e] = True
        near_lock[max(0, s - MAX_LAG_S) : e + MAX_LAG_S] = True
    # Residual HR shift after clock alignment shows how much the optical sensor lags the strap.
    # Shifted by up to MAX_LAG_S, lock seconds would still pair with their neighbours, so skip those too.
    hr_lag = best_lag(hr_ref, hr_cmp, ~near_lock)

    print(f"Спільний відрізок: {len(t)} с ({len(t) / 60:.1f} хв)")
    print(f"Зсув годинника Zwift відносно Edge: {lag:+d} с (за потужністю)")
    print(f"Затримка {HR_CMP} відносно {HR_REF}: {hr_lag:+d} с")

    print_table(
        "Потужність",
        "Вт",
        (POWER_REF, power_stats(p_ref, halo["cadence"])),
        (POWER_CMP, power_stats(p_cmp, zwift["cadence"])),
    )
    print_table(
        f"Пульс — уся поїздка (мінімум після {HR_WARMUP_S // 60} хв)",
        "уд/хв",
        (HR_REF, hr_stats(hr_ref, HR_WARMUP_S)),
        (HR_CMP, hr_stats(hr_cmp, HR_WARMUP_S)),
    )
    locked_s = cfg["hr_locked_s"]
    if locked_s:
        print_table(
            f"Пульс — після {locked_s // 60} хв (оптичний датчик уже «захопив» пульс)",
            "уд/хв",
            (HR_REF, hr_stats(hr_ref[locked_s:], 0)),
            (HR_CMP, hr_stats(hr_cmp[locked_s:], 0)),
        )

    # Second-by-second agreement, compared on 3 s smoothed power as plotted.
    s_ref, s_cmp = smooth(p_ref, 3), smooth(p_cmp, 3)
    both = (s_ref > 50) & (s_cmp > 50)
    p_diff = (s_cmp[both] - s_ref[both]) / s_ref[both] * 100
    hr_diff = hr_cmp - hr_ref
    print("\n### Посекундна відповідність\n")
    print(f"- Потужність (3 с, обидва > 50 Вт): середня різниця {p_diff.mean():+.1f}%, "
          f"середня абсолютна {np.abs(p_diff).mean():.1f}%, "
          f"у межах ±5%: {(np.abs(p_diff) <= 5).mean() * 100:.0f}% часу")
    print_agreement("Пульс", hr_diff)
    if locked_s:
        print_agreement(f"Пульс після {locked_s // 60} хв", hr_diff[locked_s:])
    if lock_runs:
        print_agreement("Пульс без ділянок cadence lock", hr_diff[~lock])

    if lock_runs:
        cadence = halo["cadence"]
        print(f"\n### Cadence lock {HR_CMP}: {lock.sum()} с ({lock.mean() * 100:.1f}% поїздки)\n")
        print(f"Умова: {HR_CMP} нижче за {HR_REF} більш ніж на {LOCK_HR_GAP} уд/хв "
              f"і відрізняється від каденсу не більше ніж на {LOCK_CADENCE_TOLERANCE}.\n")
        print(f"| Відрізок | Тривалість, с | {HR_REF}, уд/хв | {HR_CMP}, уд/хв | Каденс, об/хв |")
        print("|---|---:|---:|---:|---:|")
        for s, e in lock_runs:
            print(f"| {mmss(s)}–{mmss(e)} | {e - s} | {hr_ref[s:e].mean():.0f} "
                  f"| {hr_cmp[s:e].mean():.0f} | {cadence[s:e].mean():.0f} |")

    work_runs = segments(smooth(p_ref, 10) >= INTERVAL_MIN_W, LOCK_MERGE_GAP_S, INTERVAL_MIN_S)
    if work_runs:
        work = np.zeros(len(t), bool)
        for s, e in work_runs:
            work[s:e] = True
        print("\n### Потужність: інтервали та відновлення\n")
        print(f"| Відрізок | {POWER_REF}, Вт | {POWER_CMP}, Вт | Різниця, Вт | Різниця, % |")
        print("|---|---:|---:|---:|---:|")
        rows = [(f"Інтервал {mmss(s)}–{mmss(e)}", slice(s, e)) for s, e in work_runs]
        rows += [("Усі інтервали", work), ("Поза інтервалами", ~work)]
        for name, sel in rows:
            ok = np.zeros(len(t), bool)
            ok[sel] = True
            ok &= both
            r, c = s_ref[ok].mean(), s_cmp[ok].mean()
            print(f"| {name} | {r:.0f} | {c:.0f} | {c - r:+.0f} | {(c - r) / r * 100:+.1f}% |")

    print("\n### Різниця потужності по 10-хвилинних відрізках\n")
    for start_s in range(0, len(t) - 599, 600):
        block = slice(start_s, start_s + 600)
        ok = both[block]
        r, c = s_ref[block][ok], s_cmp[block][ok]
        print(f"- {start_s // 60}–{(start_s + 600) // 60} хв: "
              f"{r.mean():.0f} vs {c.mean():.0f} Вт, {(c.sum() - r.sum()) / r.sum() * 100:+.1f}%")

    zoom_start = busiest_window(s_ref)
    hr_zoom_start = zoom_start if cfg["hr_zoom_min"] is None else cfg["hr_zoom_min"] * 60
    power_png, hr_png = f"{workout}_power.png", f"{workout}_hr.png"
    plot(
        HERE / power_png,
        "Порівняння потужності",
        "Вт",
        minutes,
        (POWER_REF, s_ref),
        (POWER_CMP, s_cmp),
        zoom_start,
        f"{cfg['title']}, згладжування 3 с. Зсув годинника Zwift {lag:+d} с.",
    )
    plot(
        HERE / hr_png,
        "Порівняння пульсу",
        "уд/хв",
        minutes,
        (HR_REF, hr_ref),
        (HR_CMP, hr_cmp),
        hr_zoom_start,
        f"{cfg['title']}, без згладжування. Затримка {HR_CMP}: {hr_lag:+d} с.",
    )
    print(f"\nЗбережено: {power_png}, {hr_png}")


if __name__ == "__main__":
    main()
