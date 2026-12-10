#!../.venv/bin/python
from sympy.physics.units import mi
import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
import dill
from alive_progress import alive_bar

MIN_SAMPLES = 3


def plot_migration_stats(
    data: pd.DataFrame, output: Path, format: str, interactive: bool = False
) -> None:
    """Plot a barplot with p5,p95, mean and mediam latency per migration frequency."""
    with alive_bar(
        data["application"].unique().size * data["experiment"].unique().size,
        title="Plotting migration stats",
    ) as bar:
        for app in data["application"].unique():
            for exp in data["experiment"].unique():
                bar.text(f"Working on {app} {exp}")
                plot_data = data[
                    (data["application"] == app) & (data["experiment"] == exp)
                ]
                print(app)
                print(exp)
                print(plot_data)
                if plot_data.size > 0:
                    group_cols = [
                        "application",
                        "benchmark",
                        "experiment",
                        "migrations_per_job",
                    ]
                    # print(plot_data)
                    # print(plot_data.dtypes)
                    # filter data to ahve more than X samples
                    stats = plot_data.groupby(
                        group_cols,
                    )["latency_s"]
                    stats = stats.agg(
                        mean="mean",
                        median="median",
                        p5=lambda x: x.quantile(0.05),
                        p95=lambda x: x.quantile(0.95),
                        size="size",
                    ).reset_index()
                    print(stats)
                    stats = stats[stats["size"] > MIN_SAMPLES]
                    stats.drop("size", axis=1)
                    plot_df = stats.melt(
                        id_vars=[
                            "application",
                            "benchmark",
                            "experiment",
                            "migrations_per_job",
                        ],
                        value_vars=["p5", "mean", "median", "p95", "size"],
                        var_name="statistic",
                        value_name="latency_s",
                    )
                    # remove groups that don't have the minimum amount of samples
                    # print(plot_df)
                    migration_order = sorted(
                        plot_df["migrations_per_job"].dropna().unique()
                    )
                    print(plot_df)
                    g = sns.catplot(
                        data=plot_df,
                        kind="bar",
                        hue="statistic",
                        y="latency_s",
                        x="migrations_per_job",
                        order=migration_order,
                        hue_order=["p5", "mean", "median", "p95"],
                        errorbar=None,
                    )
                    g.set_axis_labels("Migrations per job", "Job runtime (s)")
                    sns.move_legend(g, loc="lower center", ncol=4, title=None)
                    g.figure.subplots_adjust(top=0.85, hspace=0.25, bottom=0.18)
                    if interactive:
                        plt.show()
                    plt.savefig(output / f"{app}_{exp}_stats.{format}")
                    plt.close()
                bar()


def plot_migration_slowdown(
    data: pd.DataFrame, output: Path, format: str, interactive: bool = False
) -> None:
    """Plot a violinplot of job slowdowns per migration frequency."""
    with alive_bar(
        data["application"].unique().size, title="Plotting migration slowdowns"
    ) as bar:
        for app in data["application"].unique():
            bar.text(f"Working on {app}")
            plot_data = data[(data["application"] == app)]
            if plot_data.size > 0:
                # print(plot_data[plot_data["experiment"] == "overheads"])
                # print(plot_data["experiment"].unique())
                baseline = (
                    plot_data[plot_data["experiment"] == "baseline"]
                    .groupby(["application", "benchmark"], observed=True)["latency_s"]
                    .mean()
                    .rename("baseline_latency_s")
                    .reset_index()
                )
                # print(baseline)
                group_cols = [
                    "application",
                    "benchmark",
                    "migrations_per_job",
                ]
                # filter data to ahve more than X samples
                group_sizes = plot_data.groupby(group_cols, observed=True)[
                    "latency_s"
                ].transform("size")

                filtered_df = plot_data.loc[group_sizes >= MIN_SAMPLES].copy()

                plot_df = filtered_df.merge(
                    baseline,
                    on=["application", "benchmark"],
                    how="left",
                    validate="many_to_one",
                )
                plot_df = plot_df[plot_df["migrations_per_job"] > 0]
                plot_df["migrations_per_job"] = plot_df[
                    "migrations_per_job"
                ].as_type = np.int64
                plot_df["slowdown"] = (
                    plot_df["latency_s"] / plot_df["baseline_latency_s"]
                )
                migration_order = sorted(
                    plot_df["migrations_per_job"].dropna().unique()
                )
                print(plot_df[plot_df["experiment"] == "overheads"])
                g = sns.catplot(
                    data=plot_df,
                    kind="violin",
                    x="migrations_per_job",
                    y="slowdown",
                    order=migration_order,
                    hue="experiment",
                    inner="box",
                    fill=False,
                    density_norm="count",
                )
                g.set_axis_labels("Migrations per job", "Slowdown")
                sns.move_legend(g, loc="lower center", ncol=2, title=None)
                g.figure.subplots_adjust(top=0.85, hspace=0.25, bottom=0.27)
                if interactive:
                    plt.show()
                plt.savefig(output / f"{app}_slowdown.{format}")
                plt.close()
            bar()


def plot_migration_timeline(
    bmark_data: pd.DataFrame,
    migration_data: pd.DataFrame,
    output: Path,
    format: str,
    interactive: bool = False,
) -> None:
    """Plot a lineplot showing job latency over timestamp with highligths when a migration happens."""
    with alive_bar(
        bmark_data["application"].unique().size
        + bmark_data["experiment"].unique().size,
        title="Plotting migration timelines",
    ) as bar:
        for app in bmark_data["application"].unique():
            for experiment in bmark_data["experiment"].unique():
                if "baseline" in experiment:
                    continue
                bar.text(f"Working on {app}, {experiment}")
                bmark_plot_data = bmark_data[
                    (bmark_data["application"] == app)
                    & (bmark_data["experiment"] == experiment)
                ]
                migrations_per_job = 0.1
                bar.text(
                    f"Working on {app}, {experiment} with {migrations_per_job} migrations per job"
                )
                bmark_plot_data = bmark_plot_data[
                    (bmark_plot_data["experiment"] == experiment)
                    & (bmark_plot_data["declared_migrations"] == migrations_per_job)
                ]
                migration_plot_data = migration_data[
                    (migration_data["application"] == app)
                    & (migration_data["experiment"] == experiment)
                    & (migration_data["declared_migrations"] == migrations_per_job)
                ]
                bmark_plot_data["timestamp_end_s"] = (
                    bmark_plot_data["timestamp_s"] + bmark_plot_data["latency_s"]
                )
                start_data = pd.DataFrame(
                    {
                        "timestamp_s": bmark_plot_data["timestamp_s"],
                        "latency_s": bmark_plot_data["latency_s"],
                    }
                )
                end_data = pd.DataFrame(
                    {
                        "timestamp_s": bmark_plot_data["timestamp_end_s"],
                        "latency_s": bmark_plot_data["latency_s"],
                    }
                )
                timestamp_plot_data = pd.concat(
                    [start_data, end_data], axis=0, ignore_index=True
                )
                if bmark_plot_data.size > 0:
                    g = sns.relplot(
                        kind="line",
                        data=timestamp_plot_data,
                        x="timestamp_s",
                        y="latency_s",
                        markers=True,
                    )
                    for ax in g.axes.flat:
                        for migration in migration_plot_data[
                            "migration_timestamp"
                        ].to_numpy():
                            ax.axvline(
                                x=migration,
                                color="black",
                                linestyle="--",
                                linewidth=1.5,
                                zorder=1,
                            )
                    g.set_axis_labels("Timestamp (s)", "Job latency (s)")
                    if interactive:
                        plt.show()
                    plt.savefig(
                        output
                        / f"{app}_{experiment}_{migrations_per_job}_timeline.{format}"
                    )
                    plt.close()
                    bar()


def calculate_migrations_per_job(
    job_timestamps: pd.Series,
    job_latencies: pd.Series,
    migration_timestamps: pd.DataFrame,
) -> tuple[pd.Series, pd.Series]:
    """Given an array of jobs and a list of migration timestamps, calculate how many migration per jobs happen."""
    start_migration_timestamp = (
        migration_timestamps["start_timestamp (s)"]
        .dropna()
        .sort_values()
        .reset_index(drop=True)
        .to_numpy()
    )
    end_migration_timestamp = (
        migration_timestamps["end_timestamp (s)"]
        .dropna()
        .sort_values()
        .reset_index(drop=True)
        .to_numpy()
    )
    # print(f"migration timestamps {start_migration_timestamp}")
    if start_migration_timestamp.size == 0:
        return pd.Series(
            np.zeros_like(job_timestamps.to_numpy()), dtype=np.float64
        ), pd.Series([])
    job_end_timestamps = job_timestamps.to_numpy() + job_latencies.to_numpy()
    # print(f"job start timestamps {job_timestamps.to_numpy()}")
    # print(f"job latency {job_latencies.to_numpy()}")
    # print(f"job end timestamps {job_end_timestamps}")

    # Find the slice of sorted events belonging to each job.
    left = np.searchsorted(
        start_migration_timestamp, job_timestamps.to_numpy(), side="left"
    )
    # print(f"left {left}")
    right = np.searchsorted(start_migration_timestamp, job_end_timestamps, side="right")
    # print(f"right {right}")
    # compute how many migrations we have per job
    migrations_per_job = pd.Series(right - left)
    # print(f"migrations_per_job {migrations_per_job}")
    # and get the list of migration timestamps per each job
    correct_migrations_timestamps = []
    for start, end in zip(left, right):
        correct_migrations_timestamps += start_migration_timestamp[start:end].tolist()
    # if the list of migrations per job is empty, we have less than one migration per job, so we search how many jobs we have per migration
    if correct_migrations_timestamps == []:
        print(f"migration timestamps {start_migration_timestamp}")
        sorted_job_timestamps = job_timestamps.sort_values().to_numpy()
        print(f" sorted job timstamps:{sorted_job_timestamps}")
        left = np.searchsorted(
            sorted_job_timestamps, start_migration_timestamp, side="left"
        )
        print(f"left {left}")
        right = np.searchsorted(
            sorted_job_timestamps, end_migration_timestamp, side="right"
        )
        print(f"right {right}")
        # compute how many migrations we have per job
        migrations_per_job = pd.Series(1.0 / (right - left))
        print(f"migrations_per_job inverted {migrations_per_job}")
        for start, end in zip(left, right):
            correct_migrations_timestamps += start_migration_timestamp[
                start:end
            ].tolist()
        print(correct_migrations_timestamps)
        if correct_migrations_timestamps == []:
            return pd.Series(
                np.zeros_like(job_timestamps.to_numpy()), dtype=np.float64
            ), pd.Series([])
    job_migration_timestamps = pd.Series(correct_migrations_timestamps)
    return migrations_per_job, job_migration_timestamps


def parse_migration_timestamp(file: Path) -> pd.DataFrame:
    return pd.read_csv(file, dtype=np.float64)


def parse_tflite_output(file: Path) -> pd.DataFrame:
    found_job_latency_warmup = False
    found_job_timestamps_warmup = False
    found_warmup = False
    # print(f"reading {file}")
    with open(file, "r") as object:
        for line in object:
            if "INFO: Running benchmark for at least" in line:
                if not found_warmup:
                    # print(f"parsing {line}")
                    # else:
                    found_warmup = True
                    # print(f"skipping {line}")
            if "jobs_latency=" in line:
                if found_job_latency_warmup:
                    # print(f"parsing {line}")
                    latencies_s = (
                        pd.Series(line.strip().split("=")[1].split(",")).astype(
                            np.float64
                        )
                        / 1e6
                    )
                else:
                    found_job_latency_warmup = True
                    # print(f"skipping {line}")
            elif "jobs_timestamps=" in line:
                if found_job_timestamps_warmup:
                    # print(f"parsing {line}")
                    timestamps_s = (
                        pd.Series(line.strip().split("=")[1].split(",")).astype(
                            np.float64
                        )
                        / 1e6
                    )
                else:
                    found_job_timestamps_warmup = True
                    # print(f"skipping {line}")
    data = pd.DataFrame({"latency_s": latencies_s, "start_timestamp_s": timestamps_s})
    return data


def parse_rtbench_output(file: Path) -> pd.DataFrame:
    """Parse rtbench data in a dataframe."""
    with open(file, "r") as fobject:
        data: pd.DataFrame = pd.read_csv(
            fobject,
            sep=",",
            dtype=np.float64,
            usecols=["period_start(seconds)", "job_elapsed(seconds)"],
        ).rename(
            columns={
                "period_start(seconds)": "start_timestamp_s",
                "job_elapsed(seconds)": "latency_s",
            }
        )
    return data


def get_migrations_number(file: Path) -> float:
    key = "_migrations-"
    if key in file.stem:
        migrations = float(file.stem.split(key)[-1])
    else:
        migrations = 0.0
    print(f"migrations {file}")
    return migrations


def parse_experiment(benchmark: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Parse experiment data in a dataframe."""
    bmark_data: pd.DataFrame = pd.DataFrame({})
    migrations_data = pd.DataFrame({})
    for experiment in benchmark.iterdir():
        for application in experiment.iterdir():
            # change the filename, extension and parsing function according to the benchmark name
            if benchmark.stem == "tflite":
                bmark_filename = "benchmark_model"
                bmark_extension = ".log"
                parse_function = parse_tflite_output
            elif benchmark.stem == "rtbench":
                bmark_filename = application.name
                bmark_extension = ".csv"
                parse_function = parse_rtbench_output
            declared_migrations = map(get_migrations_number, application.iterdir())
            for migrations in declared_migrations:
                # filename changes also depending on how many migrations we have and we also have to parse the migrations file
                if migrations >= 1:
                    migrations = int(migrations)
                    migration_timestamps = parse_migration_timestamp(
                        application / f"migration_timestamp_migrations-{migrations}.csv"
                    )
                    bmark_migrations = f"_migrations-{migrations}"
                elif migrations > 0 and migrations < 1:
                    migration_timestamps = parse_migration_timestamp(
                        application / f"migration_timestamp_migrations-{migrations}.csv"
                    )
                    bmark_migrations = f"_migrations-{migrations}"
                else:
                    bmark_migrations = ""
                    migration_timestamps = pd.DataFrame(
                        {
                            "start_timestamp (s)": [],
                            "end_timestamp (s)": [],
                            "duration (s)": [],
                        }
                    )
                tmp_data = parse_function(
                    application / f"{bmark_filename}{bmark_migrations}{bmark_extension}"
                )
                # now that we parsed everything we need to calculate how many migrations per job we did
                # print(application / f"{bmark_filename}{bmark_migrations}{bmark_extension}")
                tmp_data["declared_migrations"] = migrations
                migrations_per_job, per_job_timestamps = calculate_migrations_per_job(
                    tmp_data["timestamp_s"], tmp_data["latency_s"], migration_timestamps
                )
                tmp_data["migrations_per_job"] = migrations_per_job
                tmp_data["experiment"] = experiment.name
                tmp_data["application"] = application.name
                bmark_data = pd.concat(
                    [bmark_data, tmp_data], axis=0, ignore_index=True
                )
                tmp_migration_data = pd.DataFrame(
                    {
                        "migration_timestamp": per_job_timestamps,
                        "migrations_per_job": migrations_per_job,
                    }
                )
                tmp_migration_data["declared_migrations"] = migrations
                tmp_migration_data["experiment"] = experiment.name
                tmp_migration_data["application"] = application.name
                migrations_data = pd.concat(
                    [migrations_data, tmp_migration_data], axis=0, ignore_index=True
                )
    bmark_data["benchmark"] = benchmark.name
    migrations_data["benchmark"] = benchmark.name
    return bmark_data, migrations_data


def parse_bmark_filename(filename: str, experiment: str) -> dict[str, int | float]:
    migrations: float = 0
    migration_size: int = 0
    iteration: int = 0
    filename_sections: list[str] = filename.strip().split("_")
    if "baseline" not in experiment:
        for metadata in filename_sections:
            if "migrations-" in metadata:
                migrations = float(metadata.strip().split("-")[-1])
            elif "size-" in metadata:
                migration_size = int(metadata.strip().split("-")[-1])
            elif ".csv" in metadata or ".log" in metadata:
                iteration = int(metadata.strip().split(".")[0])
    else:
        for metadata in filename_sections:
            if ".csv" in metadata or ".log" in metadata:
                iteration = int(metadata.strip().split(".")[0])

    return {
        "migrations": migrations,
        "migration_size": migration_size,
        "iteration": iteration,
    }


def calculate_observed_migrations(
    bmark: pd.DataFrame, migrations: pd.DataFrame
) -> pd.DataFrame:
    if migrations.size == 0:
        bmark["observed_migrations"] = 0
        return bmark
    keys = ["migration_size", "iteration", "declared_migrations_per_job"]
    event_boundaries = {}
    for execution, group in migrations.groupby(keys, sort=False):
        event_boundaries[execution] = (
            np.sort(group["start_timestamp (s)"].astype(np.int64)),
            np.sort(group["end_timestamp (s)"].astype(np.int64)),
        )
        counts = np.zeros(bmark["iteration"].size, dtype=np.int64)
        job_starts = bmark["start_timestamp_s"].astype(np.int64)
        job_ends = bmark["end_timestamp_s"].astype(np.int64)
        for execution, positions in bmark.groupby(keys, sort=False).indices.items():
            boundaries = event_boundaries.get(execution)
            if boundaries is None:
                continue
            event_starts, event_ends = boundaries

            started_before_task_end = np.searchsorted(
                event_starts, job_ends[positions], side="left"
            )
            ended_by_task_start = np.searchsorted(
                event_ends, job_starts[positions], side="right"
            )

            counts[positions] = started_before_task_end - ended_by_task_start

    bmark["observed_migrations"] = counts
    return bmark


def parse_application_data(folder: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    # get benchmark files and parse them
    experiment = folder.parent.name
    application = folder.name
    benchmark_files = folder.glob(f"{application}_*")
    bmark_df: pd.DataFrame = pd.DataFrame([])
    for benchmark_file in benchmark_files:
        bmark_metadata = parse_bmark_filename(benchmark_file.name, experiment)
        #print(benchmark_file)
        #print(bmark_metadata)
        # change the filename, extension and parsing function according to the benchmark name
        if folder.parent.parent.name == "tflite":
            parse_function = parse_tflite_output
        elif folder.parent.parent.name == "rtbench":
            parse_function = parse_rtbench_output
        tmp_df = parse_function(benchmark_file)
        tmp_df["migration_size"] = bmark_metadata["migration_size"]
        tmp_df["iteration"] = bmark_metadata["iteration"]
        tmp_df["declared_migrations_per_job"] = bmark_metadata["migrations"]
        bmark_df = pd.concat([bmark_df, tmp_df], axis=0, ignore_index=True)
    bmark_df["end_timestamp_s"] = bmark_df["start_timestamp_s"] + bmark_df["latency_s"]
    bmark_df["application"] = application
    bmark_df["experiment"] = experiment
    # get migation files and parse them
    migration_files = folder.glob("migration_timestamp*")
    migration_df: pd.DataFrame = pd.DataFrame([])
    for migration_file in migration_files:
        migration_metadata = parse_bmark_filename(migration_file.name, experiment)
        #print(migration_file)
        #print(migration_metadata)
        tmp_df = parse_migration_timestamp(migration_file)
        tmp_df["migration_size"] = migration_metadata["migration_size"]
        tmp_df["iteration"] = migration_metadata["iteration"]
        tmp_df["declared_migrations_per_job"] = migration_metadata["migrations"]
        migration_df = pd.concat([migration_df, tmp_df], axis=0, ignore_index=True)
    migration_df["application"] = application
    migration_df["experiment"] = experiment
    bmark_df = calculate_observed_migrations(bmark_df, migration_df)
    #print(bmark_df)
    # TODO: parse interference files?
    # interference_files = folder.glob(f"interference_{application}*")
    return bmark_df, migration_df


def main() -> None:
    parser: argparse.ArgumentParser = argparse.ArgumentParser(
        description="Plot job latencies depending on migration frequency."
    )

    parser.add_argument(
        "input_folder",
        help="Path to input data folder",
    )

    parser.add_argument(
        "output_folder",
        help="Path to output plot folder",
    )

    parser.add_argument(
        "--plot_format",
        "-f",
        help="format of the plots (e.g. pdf, png)",
        default="pdf",
    )

    parser.add_argument(
        "--interactive_plot",
        "-i",
        help="If plots should be shown in the GUI interface other than saved",
        default=False,
        type=bool,
        nargs="?",
        const=True,
    )

    args = parser.parse_args()
    input_folder = Path(args.input_folder)
    output_folder = Path(args.output_folder)
    parse_application_data(input_folder)
    exit(1)
    dill_bmark_data = output_folder / "bmark_data_dump.dill"
    dill_migration_data = output_folder / "migration_data_dump.dill"
    if not dill_bmark_data.is_file() or not dill_migration_data.is_file():
        bmark_data: pd.DataFrame = pd.DataFrame({})
        migration_data: pd.DataFrame = pd.DataFrame({})
        with alive_bar(title="Parsing data") as bar:
            for benchmark in input_folder.iterdir():
                bar.text(f"Working on {benchmark.name}")
                tmp_bmark_data, tmp_migration_data = parse_experiment(benchmark)
                bmark_data = pd.concat([bmark_data, tmp_bmark_data])
                migration_data = pd.concat([migration_data, tmp_migration_data])
                bar()
        with open(dill_bmark_data, "wb+") as dill_fobject:
            dill.dump(bmark_data, dill_fobject)
        with open(dill_migration_data, "wb+") as dill_fobject:
            dill.dump(migration_data, dill_fobject)

    else:
        with open(dill_bmark_data, "rb") as dill_fobject:
            bmark_data = dill.load(dill_fobject)
        with open(dill_migration_data, "rb") as dill_fobject:
            migration_data = dill.load(dill_fobject)
    if bmark_data is None or bmark_data.size == 0:
        raise ValueError("No benchmark data was parsed")
    if migration_data is None or migration_data.size == 0:
        raise ValueError("No migration data was parsed")

    sns.set_theme(
        style="whitegrid",
        palette="colorblind",
        color_codes=True,
        rc={"grid.linestyle": ":"},
    )

    plot_migration_slowdown(
        bmark_data, output_folder, args.plot_format, args.interactive_plot
    )
    # plot_migration_timeline(
    #     bmark_data,
    #     migration_data,
    #     output_folder,
    #     args.plot_format,
    #     args.interactive_plot,
    # )
    plot_migration_stats(
        bmark_data, output_folder, args.plot_format, args.interactive_plot
    )


if __name__ == "__main__":
    main()
