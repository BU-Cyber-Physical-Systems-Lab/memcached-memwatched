#!/usr/bin/env python3

import argparse
import re
from pathlib import Path

import matplotlib as mpl
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import pandas as pd
import seaborn as sns


# Colorblind-friendly colors.
COLORS = {
    "PS-DRAM": "#0173B2",
    "PL-DRAM": "#DE8F05",
}
BW_COLOR = "#DE8F05"
MIGRATION_COLOR = "#CC78BC"
BAND_COLOR = "#E9E9E9"
INK = "#222222"


def read_csv(path):
    df = pd.read_csv(path, skipinitialspace=True)
    df.columns = [
        re.sub(r"\s+", "", str(column))
        for column in df.columns
    ]
    return df


def numeric_column(df, *names):
    for name in names:
        if name in df.columns:
            return pd.to_numeric(df[name], errors="raise")

    raise ValueError(
        f"Expected one of {names}; found {list(df.columns)}"
    )


def read_timestamps(path):
    values = []
    for line in path.read_text().splitlines():
        value = line.split("#", 1)[0].strip()
        if value:
            values.append(float(value))
    return values


def load_data(folder, initial_location,application,migration_target):
    folder = Path(folder)
    df = read_csv(folder / f"{application}_migrate-{migration_target}.csv")

    jobs = pd.DataFrame({
        "start": numeric_column(
            df, "period_start(seconds)", "period_start(second)"
        ),
        "end": numeric_column(
            df, "job_end(seconds)", "job_end(second)"
        ),
        "runtime": numeric_column(
            df, "job_elapsed(seconds)", "job_elapsed(second)"
        ),
    }).sort_values("start").reset_index(drop=True)

    if jobs.empty:
        raise ValueError("canny.csv contains no jobs.")

    if jobs.isna().any().any():
        raise ValueError("Job data contains missing values.")

    if (jobs["end"] <= jobs["start"]).any():
        raise ValueError("Each job must end after it starts.")

    bw_starts = read_timestamps(folder / f"bw_start_migrate-{migration_target}.log")

    bw_ends = read_timestamps(folder / f"bw_stop_migrate-{migration_target}.log")

    if len(bw_starts) != len(bw_ends):
        raise ValueError(
            "Bandwidth start/end logs must contain the same number "
            "of timestamps."
        )

    # Pair each start with the corresponding end in the logs.
    windows = sorted(zip(bw_starts, bw_ends))
    if any(end < start for start, end in windows):
        raise ValueError("A bandwidth window ends before it starts.")

    migration_df = read_csv(folder / f"migration_timestamp_migrate-{migration_target}.csv")
    migration_times = sorted(numeric_column(
        migration_df,
        "start_timestamp(s)",
        "start_timestamp(seconds)",
    ).tolist())

    # Ignore the initial migration if it starts during the first job.
    first_job = jobs.iloc[0]
    if migration_times and first_job["start"] <= migration_times[0] <= first_job["end"]:
            migration_times = migration_times[1:]

    # Assumption: retained migrations alternate between the two locations.
    # The initial migration removed above does not change this sequence.
    location = initial_location
    migrations = []
    for timestamp in migration_times:
        location = "PL-DRAM" if location == "PS-DRAM" else "PS-DRAM"
        migrations.append((timestamp, location))

    return jobs, windows, migrations


def shift_data(jobs, windows, migrations, offset):
    jobs = jobs.copy()
    jobs["start"] -= offset
    jobs["end"] -= offset
    windows = [(start - offset, end - offset) for start, end in windows]
    migrations = [(time - offset, dest) for time, dest in migrations]
    return jobs, windows, migrations


def time_limits(jobs, windows, migrations):
    values = (
        jobs["start"].tolist()
        + jobs["end"].tolist()
        + [t for window in windows for t in window]
        + [t for t, _ in migrations]
    )
    low, high = min(values), max(values)
    padding = 0.02 * (high - low) if high > low else 1.0
    return low - padding, high + padding


def plot_timeline(jobs, windows, migrations, relative_time, width, height,application,engine,migration_target):
    if relative_time:
        jobs, windows, migrations = shift_data(
            jobs, windows, migrations, jobs["start"].iloc[0]
        )

    fig, ax = plt.subplots(figsize=(width, height))
    job_color = COLORS["PS-DRAM"]

    ax.hlines(
        jobs["runtime"], jobs["start"], jobs["end"],
        color=job_color, linewidth=3, zorder=3,
    )
    ax.scatter(
        jobs["start"], jobs["runtime"],
        color=job_color, s=20, zorder=4,
    )
    ax.scatter(
        jobs["end"], jobs["runtime"],
        color=job_color, s=20, zorder=4,
    )

    for start, end in windows:
        for timestamp in (start, end):
            ax.axvline(
                timestamp, color=BW_COLOR, linestyle="--", linewidth=1.5
            )

    for timestamp, destination in migrations:
        ax.axvline(
            timestamp, color=MIGRATION_COLOR,
            linestyle=":", linewidth=2,
        )
        ax.annotate(
            f"-> {destination}",
            xy=(timestamp, 0.03),
            xycoords=ax.get_xaxis_transform(),
            xytext=(6, 0),
            textcoords="offset points",
            ha="left",
            va="bottom",
            color=MIGRATION_COLOR,
            fontsize=9,
            bbox={
                "facecolor":"white", "edgecolor":"none", "alpha":0.8, "pad":2
            },
        )

    ax.set_xlim(*time_limits(jobs, windows, migrations))

    low, high = jobs["runtime"].min(), jobs["runtime"].max()
    padding = 0.1 * (high - low) if high > low else 0.1
    ax.set_ylim(max(0, low - padding), high + padding)

    ax.set_xlabel(
        "Time since first job start (s)" if relative_time else "Time (s)"
    )
    ax.set_ylabel("Job runtime (s)")
    if migration_target == "application":
        ax.set_title(f"{application} execution timeline, {engine} migration of {application}")
    else:
        ax.set_title(f"{application} execution timeline, {engine} migration of interfering workload")
    ax.ticklabel_format(axis="x", style="plain", useOffset=False)

    handles = [
        Line2D(
            [0], [0], color=job_color, linewidth=3, marker="o",
            label=f"{application} job",
        ),
        Line2D(
            [0], [0], color=BW_COLOR, linestyle="--",
            label="Interference start/end",
        ),
        Line2D(
            [0], [0], color=MIGRATION_COLOR, linestyle=":",
            label="Migration start",
        ),
    ]
    ax.legend(
        handles=handles, loc="upper center",
        bbox_to_anchor=(0.5, -0.20),
        ncol=3, frameon=False, fontsize=9,
    )

    sns.despine(ax=ax)
    fig.tight_layout()
    fig.subplots_adjust(bottom=0.28)
    return fig


def plot_bars(jobs, windows, migrations, initial_location, width, height,application,engine,migration_target):
    # Bar plots always use relative time.
    jobs, windows, migrations = shift_data(
        jobs, windows, migrations, jobs["start"].iloc[0]
    )

    fig, ax = plt.subplots(figsize=(width, height))
    ymax = jobs["runtime"].max() * 1.25

    for start, end in windows:
        ax.axvspan(start, end, color=BAND_COLOR, linewidth=0, zorder=0)

    def location_at(timestamp):
        location = initial_location
        for migration_time, destination in migrations:
            if timestamp >= migration_time:
                location = destination
        return location

    # Draw one bar per job. Cap the gap to avoid negative bar widths.
    for job in jobs.itertuples(index=False):
        duration = job.end - job.start
        gap = min(0.06, duration * 0.1)
        migrating = any(
            job.start <= timestamp < job.end
            for timestamp, _ in migrations
        )
        location = location_at(job.end)

        ax.bar(
            job.start + gap / 2,
            job.runtime,
            width=duration - gap,
            align="edge",
            color="white" if migrating else COLORS[location],
            edgecolor=COLORS[location],
            linewidth=0.6 if migrating else 0,
            hatch="//////" if migrating else None,
            zorder=2,
        )

    # Baseline from jobs finishing before the first interference window.
    base = None
    if windows:
        baseline_jobs = jobs.loc[
            jobs["end"] <= windows[0][0], "runtime"
        ]
        if not baseline_jobs.empty:
            base = baseline_jobs.median()
            ax.axhline(
                base, color=INK, linewidth=0.8,
                linestyle=(0, (3, 2)), zorder=3,
            )
            ax.annotate(
                f"solo: {base:.2f} s",
                xy=(0.99, base),
                xycoords=ax.get_yaxis_transform(),
                xytext=(0, 4),
                textcoords="offset points",
                ha="right", va="bottom", fontsize=8,
            )

    # Migration arrows above the axes.
    for timestamp, destination in migrations:
        ax.annotate(
            "",
            xy=(timestamp, 1.0),
            xytext=(timestamp, 1.09),
            xycoords=ax.get_xaxis_transform(),
            arrowprops={
                "arrowstyle": "-|>", "color": INK, "linewidth": 0.8,
                "mutation_scale": 8,
            },
            annotation_clip=False,
        )
        ax.annotate(
            f"migrate to {destination}",
            xy=(timestamp, 1.09),
            xycoords=ax.get_xaxis_transform(),
            xytext=(5, 0),
            textcoords="offset points",
            ha="left", va="center", fontsize=8,
            annotation_clip=False,
        )

    # Phase medians and slowdown relative to the solo baseline.
    if base is not None and base > 0:
        first = jobs["start"].min()
        last = jobs["end"].max()
        event_times = (
            [t for window in windows for t in window]
            + [t for t, _ in migrations]
        )
        edges = sorted({
            first, last,
            *(t for t in event_times if first < t < last),
        })

        for low, high in zip(edges[:-1], edges[1:]):
            inside = jobs.loc[
                (jobs["start"] >= low - 1e-6)
                & (jobs["end"] <= high + 1e-6),
                "runtime",
            ]

            if len(inside) < 3:
                continue

            steady = inside.iloc[1:] if low > first else inside
            median = steady.median()

            if abs(median - base) / base < 0.02:
                continue

            ax.text(
                (low + high) / 2,
                steady.max() + ymax * 0.025,
                f"{median:.2f} s ({median / base:.2f}×)",
                ha="center", va="bottom", fontsize=8,
            )

    ax.set_xlim(*time_limits(jobs, windows, migrations))
    # Bars must start at zero to represent runtime heights faithfully.
    ax.set_ylim(0, ymax)
    ax.set_xlabel("Time since first job start (s)")
    ax.set_ylabel("Job runtime (s)")
    if migration_target == "application":
        ax.set_title(f"{application} execution timeline, {engine} migration of {application}")
    else:
        ax.set_title(f"{application} execution timeline, {engine} migration of interfering workload")
    ax.grid(axis="x", visible=False)
    ax.grid(axis="y", color="#D9D9D9", linewidth=0.5)
    ax.set_axisbelow(True)
    sns.despine(ax=ax)

    handles = [
        Patch(facecolor=COLORS["PS-DRAM"], label="Data in PS-DRAM"),
        Patch(facecolor=COLORS["PL-DRAM"], label="Data in PL-DRAM"),
        Patch(
            facecolor="white", edgecolor=INK, hatch="//////",
            label="Migration started during job",
        ),
        Patch(facecolor=BAND_COLOR, label="Interference"),
    ]
    fig.legend(
        handles=handles,
        loc="lower center",
        bbox_to_anchor=(0.5, 0.01),
        ncol=2 if width < 9 else 4,
        frameon=False,
        fontsize=8,
    )

    fig.tight_layout(rect=(0, 0.16, 1, 0.92))
    return fig


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--plot", choices=["timeline", "bars", "both"], default="both"
    )
    parser.add_argument(
        "-m", "--migration_target",
        type=str,
        help="What to migrate",
        choices=["application", "interf"],
        default="application",
    )
    parser.add_argument("-r","--relative-time", action="store_true")
    parser.add_argument(
        "--initial-location",
        choices=["PS-DRAM", "PL-DRAM"],
        default="PS-DRAM",
        help="Data location before the first retained migration",
    )
    parser.add_argument("--width", type=float, default=12)
    parser.add_argument("--height", type=float, default=5)
    parser.add_argument(
        "--out", type=Path,
        help="Output filename prefix; saves PNG and PDF",
    )
    args = parser.parse_args()

    sns.set_theme(style="whitegrid", context="paper", palette="colorblind")
    mpl.rcParams.update({
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "hatch.linewidth": 0.6,
    })

    engine= args.folder.name
    suite= args.folder.parent.parent.name
    application= args.folder.parent.name

    jobs, windows, migrations = load_data(
        args.folder, args.initial_location,application,args.migration_target
    )

    modes = ["timeline", "bars"] if args.plot == "both" else [args.plot]

    for mode in modes:
        if mode == "timeline":
            fig = plot_timeline(
                jobs, windows, migrations,
                args.relative_time, args.width, args.height, application, engine,args.migration_target
            )
        else:
            fig = plot_bars(
                jobs, windows, migrations,
                args.initial_location, args.width, args.height, application,engine, args.migration_target
            )

        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            output=args.out
        else:
            output= args.folder
        filename = output / f"{mode}_{application}_{engine}_migrate-{args.migration_target}.pdf"
        fig.savefig(
                    filename, dpi=300, bbox_inches="tight", pad_inches=0.05
                )
        print(f"Saved {filename}")
        plt.close(fig)



if __name__ == "__main__":
    main()
