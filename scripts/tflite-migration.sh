#shellcheck disable=SC2029
# $1: name of experiment
# $2: subfolder of the experiment (optional)
# $3: board name for the experiment (optional)
# $4: ssh target platform (i.e. root@10.210.1.187)
set -euo pipefail

script_dir="$(
	cd -- "$(dirname -- "${BASH_SOURCE[0]}")" >/dev/null 2>&1
	pwd -P
)"

ssh_target=$4
experiment=$1
nfs_data_dir=/data/$2/$experiment
nfs_exec_dir=/Locusta/tflite
dir=/nfsroot/fciraolo/data/$3/$2/$experiment
source_location=${experiment%%2*}
rest=${experiment#*2}
destination=${rest%%-*}
rest=${rest#*-}
engine=${rest%%-*}
mode=${rest#*-}
job_time="0.13"
declare -i jobs=5
declare -a common_args=("--num_runs=$jobs" "--min_secs=-1" "--max_secs=300" "--num_threads=3")
declare -a applications=("mobilenet")
declare -A application_args
declare -A watcher_args
application_args[mobilenet]="--graph=$nfs_exec_dir/mobilenet_quant_v1_224.tflite"
watcher_args[mobilenet]="--fixed_arena_size=512"

function on_exit() {
	set +e
	ssh "$ssh_target" killall -q periodic_migration benchmark_model
	set -e
}

trap on_exit EXIT

#common_args+=("--enable_op_profiling=true" "--op_profiling_output_mode=csv" "--op_profiling_output_file=$nfs_data_dir/op_profile.csv")
echo "src:$source_location dst:$destination engine:$engine mode:$mode"
for application in "${applications[@]}"; do
	runtime_args=("${common_args[@]}")
	case "$source_location" in
	baseline_nomw)
		src_id=0
		;;
	baseline | overheads | DRAM)
		runtime_args+=("${watcher_args[$application]}")
		src_id=0
		;;
	pDRAM)
		runtime_args+=("--fixed_arena_start=0x60000000" "${watcher_args["$application"]}")
		src_id=1
		;;
	BRAM)
		runtime_args+=("--fixed_arena_start=0xa0000000" "${watcher_args["$application"]}")
		src_id=2
		;;
	*)
		echo"$source_location not supported!"
		exit 1
		;;
	esac
	case "$destination" in
	overheads)
		dst_id="0"
		;;
	DRAM)
		dst_id="0"
		;;
	pDRAM)
		dst_id="1"
		;;
	BRAM)
		dst_id="2"
		;;
	baseline* | warmup)
		dst_id="0"
		;;
	*)
		echo "$destination is not a valid destination"
		exit 1
		;;
	esac
	case "$mode" in
	baseline* | warmup)
		mode_id="0"
		;;
	overheads)
		mode_id="0"
		;;
	sync)
		mode_id="1"
		;;
	sync_light)
		mode_id="2"
		;;
	sync_no_copy)
		mode_id="3"
		;;
	async)
		mode_id="4"
		;;
	*)
		echo "$mode is not a valid mode"
		exit 1
		;;
	esac
	case "$engine" in
	baseline* | warmup)
		engine_id="0"
		dst_modes="0"
		;;
	overheads)
		engine_id="0"
		dst_modes="0"
		;;
	sw)
		engine_id="0"
		dst_modes="4" # sw has 4 modes
		;;
	locusta)
		engine_id="12"
		dst_modes="1" # locusta has only one mode per destination
		mode_id="0"
		;;
	*)
		echo "$engine is not a valid engine"
		exit 1
		;;
	esac
	dst_signal_id=$(echo "$engine_id + ($dst_id * $dst_modes) + $mode_id" | bc)
	src_signal_id=$(echo "$engine_id + ($src_id * $dst_modes) + $mode_id" | bc)
	mkdir -p "$dir"
	ssh "$ssh_target" mkdir -p "$nfs_data_dir/$application"
	echo "Chosen migration signal dst:$dst_signal_id src:$src_signal_id"
	if [[ ! "$engine" =~ ^baseline ]] && [[ "$engine" != "warmup" ]]; then
		echo "1 migrations over 10 jobs"
		migrations_per_job="0.1"
		output_file="$nfs_data_dir/$application/benchmark_model_migrations-${migrations_per_job}.log"
		host_output_file="$dir/$application/benchmark_model_migrations-${migrations_per_job}.log"
		migration_period=$(echo "scale=6; 10*$job_time" | bc)
		if [[ $(wc -l < "$host_output_file") -lt "31"  ]]; then
			echo "migrations per job $migrations_per_job period:$migration_period"
			echo "starting periodic migration"
			ssh "$ssh_target" "$nfs_exec_dir"/../busybox-armv8l taskset 0x1 "$nfs_exec_dir"/periodic_migration \
				-s "$dst_signal_id,$src_signal_id" \
				-m -w -p "$migration_period" &
			periodic_migration_task=$!
			echo "Periodic migration pid $(ssh "$ssh_target" pidof periodic_migration) ssh task pid $periodic_migration_task"
			sleep 1
			#shellcheck disable=2068
			ssh "$ssh_target" "$nfs_exec_dir"/../busybox-armv8l taskset 0xe "$nfs_exec_dir/benchmark_model ${runtime_args[*]} ${application_args[$application]} >$output_file"
			echo "waiting for periodic_migration to terminate"
			waitpid -e "$periodic_migration_task"
			ssh "$ssh_target" cp /tmp/migrations_done.csv "$nfs_data_dir/$application/migration_timestamp_migrations-${migrations_per_job}.csv"
			sleep 1
		fi
		echo "1 migrations over 3 jobs"
		migrations_per_job="0.3"
		output_file="$nfs_data_dir/$application/benchmark_model_migrations-${migrations_per_job}.log"
		host_output_file="$dir/$application/benchmark_model_migrations-${migrations_per_job}.log"
		migration_period=$(echo "scale=6; 3*$job_time" | bc)
		if [[ $(wc -l < "$host_output_file") -lt "31"  ]]; then
			echo "migrations per job $migrations_per_job period:$migration_period"
			echo "starting periodic migration"
			ssh "$ssh_target" "$nfs_exec_dir"/../busybox-armv8l taskset 0x1 "$nfs_exec_dir"/periodic_migration \
				-s "$dst_signal_id,$src_signal_id" \
				-m -w -p "$migration_period" &
			periodic_migration_task=$!
			echo "Periodic migration pid $(ssh "$ssh_target" pidof periodic_migration) ssh task pid $periodic_migration_task"
			sleep 1
			#shellcheck disable=2068
			ssh "$ssh_target" "$nfs_exec_dir"/../busybox-armv8l taskset 0xe "$nfs_exec_dir/benchmark_model ${runtime_args[*]} ${application_args[$application]} >$output_file"
			echo "waiting for periodic_migration to terminate"
			waitpid -e "$periodic_migration_task"
			ssh "$ssh_target" cp /tmp/migrations_done.csv "$nfs_data_dir/$application/migration_timestamp_migrations-${migrations_per_job}.csv"
			sleep 1
		fi
		for ((migrations_per_job = 1; migrations_per_job <= 10; migrations_per_job++)); do
			output_file="$nfs_data_dir/$application/benchmark_model_migrations-${migrations_per_job}.log"
			host_output_file="$dir/$application/benchmark_model_migrations-${migrations_per_job}.log"
			if [[ $(wc -l < "$host_output_file") -ge "31" ]]; then
				echo "SKIP $output_file"
				continue
			fi
			migration_period=$(echo "scale=6; $job_time / $migrations_per_job" | bc)
			echo "migrations per job $migrations_per_job period:$migration_period"
			echo "starting periodic migration"
			ssh "$ssh_target" "$nfs_exec_dir"/../busybox-armv8l taskset 0x1 "$nfs_exec_dir"/periodic_migration \
				-s "$dst_signal_id,$src_signal_id" \
				-m -w -p "$migration_period" &
			periodic_migration_task=$!
			echo "Periodic migration pid $(ssh "$ssh_target" pidof periodic_migration) ssh task pid $periodic_migration_task"
			sleep 1
			#shellcheck disable=2068
			ssh "$ssh_target" "$nfs_exec_dir"/../busybox-armv8l taskset 0xe "$nfs_exec_dir/benchmark_model ${runtime_args[*]} ${application_args[$application]} >$output_file"
			echo "waiting for periodic_migration to terminate"
			waitpid -e "$periodic_migration_task"
			ssh "$ssh_target" cp /tmp/migrations_done.csv "$nfs_data_dir/$application/migration_timestamp_migrations-${migrations_per_job}.csv"
			sleep 1
		done
	else
		if [[ $(wc -l <"$dir/mobilenet/benchmark_model.log") -lt "31" ]]; then
			#shellcheck disable=2068
			ssh "$ssh_target" "$nfs_exec_dir/benchmark_model ${runtime_args[*]} ${application_args[$application]} >$nfs_data_dir/mobilenet/benchmark_model.log"
		else
			echo "SKIP $experiment"
		fi
	fi
done
ssh "$ssh_target" sync
if [[ "$engine" == "warmup" ]]; then
	rm -r "$dir"
fi
