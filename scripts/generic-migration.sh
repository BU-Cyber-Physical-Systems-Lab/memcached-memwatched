#shellcheck disable=SC2029
# $1: name of experiment
# $2: benchmark suite of the experiment
# $3: folder of the experiment
# $4: board name for the experiment
# $5: ssh target platform (i.e. root@10.210.1.187)
set -euo pipefail

declare script_dir
script_dir="$(
	cd -- "$(dirname -- "${BASH_SOURCE[0]}")" >/dev/null 2>&1
	pwd -P
)"
declare suite="$2"
declare ssh_target=$5
declare experiment=$1
declare nfs_data_dir=/data/$3/$suite/$experiment
declare nfs_exec_dir=/Locusta/$suite
declare dir=/nfsroot/fciraolo/data/$4/$3/$suite/$experiment
declare -i jobs=5
declare job_time

source "$script_dir/utils.sh"
trap on_exit EXIT

for application in ${suite_applications[$suite]}; do
	job_time=${app_times[$application]}
    get_exec_params "$suite" "$application"
	parse_migrations "$experiment" "$suite" "$application"
    echo "${runtime_args[*]}"
	echo "Chosen migrations for $suite's $application: $chosen_migration_dsts"
	mkdir -p "$dir"
	ssh "$ssh_target" mkdir -p "$nfs_data_dir/$application"
	if [[ ! "$engine" =~ ^baseline ]] && [[ "$engine" != "warmup" ]]; then
		for ((migrations_per_job = 1; migrations_per_job <= jobs; migrations_per_job++)); do
			migrations=$(echo "scale=2; 1 / $migrations_per_job" | bc | sed -E 's/^(-?)\./\10./' )
			output_file="$nfs_data_dir/$application/${application}_migrations-${migrations}${app_log_ext}"
			host_output_file="$dir/$application/${application}_migrations-${migrations}${app_log_ext}"
			if [[ $(wc -l <"$host_output_file") -ge "31" ]]; then
				echo "SKIP $output_file"
				continue
			fi
			migration_period=$(echo "scale=6; $job_time / $migrations" | bc  | sed -E 's/^(-?)\./\10./')
			echo "1 migration every $migrations_per_job job => $migrations migrations per job period:$migration_period"
			echo "starting periodic migration"
			ssh "$ssh_target" "$nfs_exec_dir"/../busybox-armv8l taskset 0x1 "$nfs_exec_dir"/periodic_migration \
				-s "$chosen_migration_dsts" \
				-m -w -p "$migration_period" &
			periodic_migration_task=$!
			echo "Periodic migration pid $(ssh "$ssh_target" pidof periodic_migration) ssh task pid $periodic_migration_task"
			sleep 1
			#shellcheck disable=2068
			ssh "$ssh_target" "$nfs_exec_dir"/../busybox-armv8l taskset 0xe "$nfs_exec_dir/$app_exec_cmd ${runtime_args[*]} ${application_args[$application]} $app_exec_tail $output_file"
			echo "waiting for periodic_migration to terminate"
			waitpid -e "$periodic_migration_task"
			scp "$ssh_target":/tmp/migrations_done.csv "$dir/$application/migration_timestamp_migrations-${migrations_per_job}.csv"
			sleep 1
		done
	else
		if [[ $(wc -l <"$dir/${application}/${application}${app_log_ext}") -lt "30" ]]; then
			#shellcheck disable=2068
			ssh "$ssh_target" "$nfs_exec_dir/$app_exec_cmd ${runtime_args[*]} ${application_args[$application]}  $app_exec_tail $nfs_data_dir/${application}/${application}${app_log_ext}"
		else
			echo "SKIP $experiment"
		fi
	fi
done
ssh "$ssh_target" sync
