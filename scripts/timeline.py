#!/usr/bin/env python3

import argparse
import re
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import pandas as pd
import seaborn as sns
from matplotlib.patches import Patch
import matplotlib as mpl
import statistics

COLORS = {"PS-DRAM": "#2F6DB5", "PL-DRAM": "#E3912B"}   # colour-blind safe pair
BAND = "#E9E9E9"
INK = "#222222"
GRID = "#D9D9D9"
INITIAL_LOCATION = "PS-DRAM"
MIGRATION_LOCATIONS=["PL-DRAM","PS-DRAM"]



def location_at(t,migrations):
    loc = MIGRATION_LOCATIONS[0]
    for tm, dest in migrations:
        if t >= tm:
            loc = dest
    return loc

def plot_blocks(folder,engine,suite,application,migration_target, single_col=False,output=None, relative_time=False,show=False):
    folder = Path(folder)
    if output is None:
        output=folder / f"blocks_{application}_{engine}_migrate-{migration_target}.pdf"
    # Read Canny jobs.
    app_data = read_csv(folder / f"{application}_migrate-{migration_target}.csv")


    starts = numeric_column(
        app_data, "period_start(seconds)", "period_start(second)"
    )
    ends = numeric_column(
        app_data, "job_end(seconds)", "job_end(second)"
    )
    runtimes = numeric_column(
        app_data, "job_elapsed(seconds)", "job_elapsed(second)"
    )

    # Read bandwidth interference events.
    bw_starts = read_timestamps(folder / f"bw_start_migrate-{migration_target}.log")

    bw_ends = read_timestamps(folder / f"bw_stop_migrate-{migration_target}.log")

    # Read migration events.
    migrations = read_csv(folder / f"migration_timestamp_migrate-{migration_target}.csv")
    migration_starts = numeric_column(
        migrations,
        "start_timestamp(s)",
        "start_timestamp(seconds)",
    )

    # Drop the first migration if it occurs during the first job.
    if not migration_starts.empty:
        first_migration = migration_starts.iloc[0]
        first_job_end = ends.iloc[0]

    if first_migration <= first_job_end:
        migration_starts = migration_starts.iloc[1:].reset_index(drop=True)
    # Optionally express every timestamp relative to the first job.
    offset = float(starts.min()) if relative_time else 0.0
    starts = starts - offset
    ends = ends - offset
    migration_starts = migration_starts - offset
    bw_starts = [timestamp - offset for timestamp in bw_starts]
    bw_ends = [timestamp - offset for timestamp in bw_ends]

    migrations["destination"]=MIGRATION_LOCATIONS
    baseline = app_data[app_data["job_end(seconds)"] < bw_starts[0]]["job_elapsed(seconds)"].median()
    fig,ax = plt.subplots(figsize=(4.5,2.1))

    # get max and min values
    x_values = (
        starts.tolist()
        + ends.tolist()
        + bw_starts
        + bw_ends
        + migration_starts.tolist()
    )

    x_min, x_max = min(x_values), max(x_values)
    y_min, y_max = runtimes.min(), runtimes.max()

    # Padding: 2% horizontally and 15% vertically.
    # Fallbacks handle the case where all values are identical.
    x_pad = (x_max - x_min) * 0.02 if x_max > x_min else 1.0
    y_pad = (y_max - y_min) * 0.20 if y_max > y_min else 0.1

    # Interference window.
    ax.axvspan(bw_starts[0],bw_ends[0], color=BAND, lw=0, zorder=0)
    if not single_col:  # in the narrow layout the legend entry carries this label
        ax.text(bw_starts[0] + 0.4, y_max - 0.08, "memory bomb running",
                ha="left", va="top", color="#555555", fontsize=7, style="italic")
    # One bar per job.
    jobs=app_data[["period_start(seconds)", "job_end(seconds)","job_elapsed(seconds)"]].to_records(index=False)
    migrations_recs=migrations[["start_timestamp(s)","destination"]].to_records(index=False)
    gap = 0.06  # s of white space between consecutive bars (marks job boundaries)
    for s, e, r in jobs:
        migrating = any(s <= tm < e for tm in migrations["start_timestamp(s)"].to_list())
        loc = location_at(e,migrations_recs)
        ax.bar(s + gap / 2, r, width=(e - s) - gap, align="edge",
               color=COLORS[loc] if not migrating else "white",
               edgecolor=COLORS[loc], linewidth=0.6 if migrating else 0,
               hatch="//////" if migrating else None, zorder=2)
    # Solo-baseline reference.
    ax.axhline(baseline, color=INK, lw=0.6, ls=(0, (3, 2)), zorder=3)
    ax.text(jobs[-1][1] + 0.6, baseline, f"solo\n{baseline:.2f} s", va="center",
            ha="left", fontsize=6.5, color=INK, linespacing=1.0)
    # Migration markers on top of the plot.
    for tm, dest in migrations_recs:
        ax.annotate("", xy=(tm, y_max), xytext=(tm, y_max + 0.42),
                    arrowprops={"arrowstyle":"-|>", "lw":0.7, "color":INK,
                                    "mutation_scale":6, "shrinkA":0, "shrinkB":0},
                    zorder=4, annotation_clip=False)
        ax.text(tm + 0.5, y_max + 0.42, f"migrate to {dest}", ha="left", va="center",
                fontsize=6.5 if single_col else 7, color=INK)

    # Steady-state labels per phase (median runtime and slowdown vs. solo).
    edges = [0.0] + bw_starts+ sorted(
        bw_ends + migrations["start_timestamp(s)"].to_list()) + [jobs[-1][1]]
    for lo, hi in zip(edges[:-1], edges[1:]):
        inside = [r for s, e, r in jobs if s >= lo - 1e-6 and e <= hi + 1e-6]
        if len(inside) < 3:
            continue
        # Skip the first job after a phase change (transient).
        steady = inside[1:] if lo > 0 else inside
        med = statistics.median(steady)
        if abs(med - baseline) / baseline < 0.02:
            continue                      # equal to baseline: the reference line says it
        top = max(steady)
        label = (f"{med:.2f} s\n{med / baseline:.2f}×" if single_col
                 else f"{med:.2f} s  ({med / baseline:.2f}×)")
        ax.text((lo + hi) / 2, top + 0.07, label, ha="center", va="bottom",
                fontsize=6 if single_col else 7, color=INK, linespacing=1.05)

  # Axes.
    ax.set_xlim(x_max,x_min)
    ax.set_ylim(y_min, y_max)
    ax.set_yticks([0, 1, 2, 3])
    ax.spines["left"].set_bounds(0, 3)
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Job runtime (s)")
    ax.grid(axis="y", color=GRID, lw=0.5, zorder=1)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)

    handles = [Patch(facecolor=COLORS["PS-DRAM"], label="data in PS-DRAM"),
               Patch(facecolor=COLORS["PL-DRAM"], label="data in PL-DRAM"),
               Patch(facecolor="white", edgecolor=INK, hatch="//////", lw=0.6,
                     label="migration started during job"),
               Patch(facecolor=BAND, label="interference")]
    fig.legend(handles=handles, loc="lower center", ncol=2 if single_col else 4, frameon=False,
               handlelength=1.4, handleheight=0.9, columnspacing=1.4 if not single_col else 0.8,
               bbox_to_anchor=(0.5, -0.01))

    fig.tight_layout(rect=(0, 0.1 if not single_col else 0.15, 1, 0.93))
    if show:
        plt.show()
    fig.savefig(output , bbox_inches="tight", pad_inches=0.02)
    print(f"saved plot to {output}")
    plt.close(fig)




def read_csv(path):
    """Read a CSV and normalize whitespace in column names."""
    df = pd.read_csv(path, skipinitialspace=True)
    df.columns = [
        re.sub(r"\s+", "", str(column))
        for column in df.columns
    ]
    return df


def numeric_column(df, *names):
    """Find a column using one of the supplied names."""
    for name in names:
        if name in df.columns:
            return pd.to_numeric(df[name], errors="raise")

    raise ValueError(
        f"Missing column: expected one of {names}. "
        f"Available columns: {list(df.columns)}"
    )


def read_timestamps(path):
    """Read one timestamp per nonempty line, allowing # comments."""
    timestamps = []

    for line in path.read_text().splitlines():
        value = line.split("#", 1)[0].strip()
        if value:
            timestamps.append(float(value))

    return timestamps


def plot_timeline(folder,engine,suite,application,migration_target, output=None, relative_time=False,show=False):
    folder = Path(folder)

    # Read Canny jobs.
    app_data = read_csv(folder / f"{application}_migrate-{migration_target}.csv")


    starts = numeric_column(
        app_data, "period_start(seconds)", "period_start(second)"
    )
    ends = numeric_column(
        app_data, "job_end(seconds)", "job_end(second)"
    )
    runtimes = numeric_column(
        app_data, "job_elapsed(seconds)", "job_elapsed(second)"
    )

    # Read bandwidth interference events.
    bw_starts = read_timestamps(folder / f"bw_start_migrate-{migration_target}.log")

    bw_ends = read_timestamps(folder / f"bw_stop_migrate-{migration_target}.log")

    # Read migration events.
    migrations = read_csv(folder / f"migration_timestamp_migrate-{migration_target}.csv")
    migration_starts = numeric_column(
        migrations,
        "start_timestamp(s)",
        "start_timestamp(seconds)",
    )

    # Drop the first migration if it occurs during the first job.
    if not migration_starts.empty:
        first_migration = migration_starts.iloc[0]
        first_job_end = ends.iloc[0]

    if first_migration <= first_job_end:
        migration_starts = migration_starts.iloc[1:].reset_index(drop=True)
    # Optionally express every timestamp relative to the first job.
    offset = float(starts.min()) if relative_time else 0.0

    starts = starts - offset
    ends = ends - offset
    migration_starts = migration_starts - offset
    bw_starts = [timestamp - offset for timestamp in bw_starts]
    bw_ends = [timestamp - offset for timestamp in bw_ends]

    sns.set_theme(style="whitegrid", context="talk",palette="colorblind")
    fig, ax = plt.subplots(figsize=(15, 6))

    job_color = sns.color_palette("colorblind")[0]
    bw_color = sns.color_palette("colorblind")[1]
    migration_color = sns.color_palette("colorblind")[4]

    # Each horizontal segment shows the full execution interval of a job.
    ax.hlines(
        y=runtimes,
        xmin=starts,
        xmax=ends,
        color=job_color,
        linewidth=3,
        zorder=3,
    )

    # Mark both endpoints of each job.
    ax.scatter(starts, runtimes, color=job_color, s=20, zorder=4)
    ax.scatter(ends, runtimes, color=job_color, s=20, zorder=4)

    for timestamp in bw_starts + bw_ends:
        ax.axvline(
            timestamp,
            color=bw_color,
            linestyle="--",
            linewidth=1.8,
            alpha=0.9,
        )

    migration_labels = ["-> PL-DRAM", "-> PS-DRAM"]

    for i, timestamp in enumerate(migration_starts):
        ax.axvline(
        timestamp,
        color=migration_color,
        linestyle=":",
        linewidth=2.5,
        alpha=0.9,
    )

        # Label only the first two remaining migration lines.
        if i < len(migration_labels):
            ax.annotate(
            migration_labels[i],
            xy=(timestamp, 0.97),
            xycoords=ax.get_xaxis_transform(),
            xytext=(6, 0),
            textcoords="offset points",
            ha="left",
            va="top",
            color=migration_color,
            fontsize=13,
            bbox=dict(
                facecolor="white",
                edgecolor="none",
                alpha=0.8,
                pad=2,
            ),
        )
    # Explicit handles avoid duplicate legend entries.
    ax.legend(
        handles=[
            Line2D(
                [0], [0],
                color=job_color,
                linewidth=3,
                marker="o",
                markersize=4,
                label="job: start → completion",
            ),
            Line2D(
                [0], [0],
                color=bw_color,
                linestyle="--",
                linewidth=1.8,
                label="Interference start/end",
            ),
            Line2D(
                [0], [0],
                color=migration_color,
                linestyle=":",
                linewidth=2,
                label="Migration start",
            ),
        ],
        loc="upper center",
        bbox_to_anchor=(0.5, -0.25),
        ncol=3,
        borderaxespad=0,
        frameon=False
    )

    ax.figure.subplots_adjust(top=0.85, hspace=0.25, bottom=0.18)
    if migration_target == "application":
        title= f"{application}, {engine} migration to avoid interference"
    else:
        title= f"{application}, {engine} migration of interference"
    ax.set_title(title)
    ax.set_xlabel(
        "Time since firstjob start (s)"
        if relative_time
        else "Time (s)"
    )
    ax.set_ylabel("Job runtime (s)")
    # X limits: include job intervals and all plotted event timestamps.
    # Use these values AFTER any relative-time conversion.
    x_values = (
        starts.tolist()
        + ends.tolist()
        + bw_starts
        + bw_ends
        + migration_starts.tolist()
    )

    x_min, x_max = min(x_values), max(x_values)
    y_min, y_max = runtimes.min(), runtimes.max()

    # Padding: 2% horizontally and 15% vertically.
    # Fallbacks handle the case where all values are identical.
    x_pad = (x_max - x_min) * 0.02 if x_max > x_min else 1.0
    y_pad = (y_max - y_min) * 0.20 if y_max > y_min else 0.1

    ax.set_xlim(x_min - x_pad, x_max + x_pad)
    ax.set_ylim(max(0, y_min - y_pad), y_max + y_pad)

    # Disable scientific notation and axis offsets for timestamps.
    ax.ticklabel_format(axis="x", style="plain", useOffset=False)
    sns.despine(ax=ax)
    fig.tight_layout()

    if show:
        plt.show()
    if output == None:
        output_fname=folder / f"{application}-{engine}_migrate-{migration_target}.pdf"
    else:
        output_fname=output
    fig.savefig(output_fname, dpi=300, bbox_inches="tight")
    print(f"Saved plot to {output_fname}")
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Plot jobs and interference/migration events."
    )
    parser.add_argument(
        "folder",
        type=Path,
        help="Folder containing benchmark log and the event logs",
    )
    parser.add_argument(
        "-o", "--output",
        type=Path,
        help="Save the plot instead of opening a window, e.g. timeline.png",
    )
    parser.add_argument(
        "-m", "--migration_target",
        type=str,
        help="What to migrate",
        choices=["application", "interf"],
        default="application",
    )
    parser.add_argument(
        "-r",  "--relative-time",
        action="store_true",
        help="Set the first job start to t=0",
    )
    args = parser.parse_args()

    engine= args.folder.name
    suite= args.folder.parent.parent.name
    application= args.folder.parent.name

    plot_timeline(args.folder,engine,suite,application, args.migrate_target, args.output, args.relative_time)
    plot_blocks(args.folder,engine,suite,application, args.migrate_target,output=args.output, relative_time=args.relative_time)
