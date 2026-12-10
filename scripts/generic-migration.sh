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
declare -i orig_jobs=10
declare job_time
declare -i jobs=$orig_jobs

source "$script_dir/utils.sh"
#trap on_exit EXIT

declare -i orig_jobs=$jobs

for application in ${suite_applications[$suite]}; do
	echo "$suite $application"
	job_time=${interf_app_times[$application]}
	get_exec_params "$suite" "$application"
	parse_migrations "$experiment" "$suite" "$application"
	echo "Chosen migrations for $suite's $application: $chosen_migration_dsts"
	mkdir -p "$dir"
	jobs=$orig_jobs
	case "$suite" in
	tflite)
		lines="28"
		job_time=${app_times[$application]}
		;;
	rtbench)
		lines=$((jobs + 1))
		;;
	*)
		echo "$suite not supported!"
		exit 1
		;;
	esac
	ssh "$ssh_target" mkdir -p "$nfs_data_dir/$application"
	if [[ ! "$engine" =~ ^baseline ]] && [[ "$engine" != "warmup" ]]; then
		for loop in {1..30}; do
			echo "$application loop $loop"
			start_timestamp=$(date '+%s')
			migration_step=$((${app_wss[$application]} / 10))
			for ((migration_size = migration_step; migration_size <= app_wss[$application]; migration_size = migration_size + migration_step)); do
				echo "$application migration size $migration_size"
				for ((migrations_per_job = 1; migrations_per_job <= 1; migrations_per_job++)); do

					inverted_migrations=$(echo "scale=2; 1 / $migrations_per_job" | bc | sed -E 's/^(-?)\./\10./')
					output_file="$nfs_data_dir/$application/${application}_migrations-${inverted_migrations}_size-${migration_size}_${loop}${app_log_ext}"
					host_output_file="$dir/$application/${application}_migrations-${inverted_migrations}_size-${migration_size}_${loop}${app_log_ext}"
					if [[ $(wc -l <"$host_output_file") -ge "$lines" ]]; then
						echo "SKIP $output_file"
						continue
					fi
					if [[ "$suite" == "rtbench" ]]; then
						set -x
						echo "starting interference"
						ssh "$ssh_target" "$nfs_exec_dir/../rtbench/bandwidth-threads -c 0,1,2 ${application_args["bandwidth-threads"]} \
                            -l2 -o $nfs_data_dir/$application/interference_${application}_migrations-${inverted_migrations}_size-${migration_size}_${loop}.csv" &
						interf_task="$!"
						set +x
						app_core_mask=0x8
					else
						interf_task=""
						app_core_mask=0xe
					fi
					set -x
					migration_period=$(echo "scale=6; ($job_time - 0.005) / $inverted_migrations" | bc | sed -E 's/^(-?)\./\10./')
					echo "1 migration every $migrations_per_job job => period:$migration_period"
					echo "starting periodic migration"
					ssh "$ssh_target" "$nfs_exec_dir/../busybox-armv8l taskset 0x1 $nfs_exec_dir/periodic_migration -s $chosen_migration_dsts -m -w -p $migration_period" &
					periodic_migration_task=$!
                    sleep 1
					echo "Periodic migration pid $(ssh "$ssh_target" pidof periodic_migration) ssh task pid $periodic_migration_task"
					#shellcheck disable=2068
					ssh "$ssh_target" "$nfs_exec_dir/../busybox-armv8l taskset $app_core_mask \
                        $nfs_exec_dir/$app_exec_cmd ${runtime_args[*]} \
                        ${suite_migration_size_args[$suite]}${migration_size} \
                        ${suite_tasks[$suite]}${orig_jobs} \
                        ${application_args[$application]} $app_exec_tail $output_file"
					bmark_ssh_task=$!
					echo "waiting for periodic_migration to terminate"
					set +e
					if [[ "$engine" =~ hw ]]; then
						waitpid -e "$periodic_migration_task"
						waitpid -e "$bmark_ssh_task"
					else
						waitpid -e "$periodic_migration_task"
					fi
					if [[ -n "$interf_task" ]]; then
						echo "Stopping interference"
						ssh "$ssh_target" killall bandwidth-threads
						#waitpid -e "$interf_task"
					fi
					set +x
					set -e
					scp "$ssh_target":/tmp/migrations_done.csv "$dir/$application/migration_timestamp_migrations-${migrations_per_job}_size-${migration_size}_${loop}.csv"
					end_timestamp=$(date '+%s')
					echo "Loop took $((end_timestamp - start_timestamp))s"
				done
			done
		done
	else
		for loop in {1..30}; do
			if [[ $(wc -l <"$dir/${application}/${application}_${loop}${app_log_ext}") -lt "$lines" ]]; then
				start_timestamp=$(date '+%s')
				set -x
				interf_task=""
				if [[ "$suite" == "rtbench" ]]; then
					echo "starting interference"
					ssh "$ssh_target" "$nfs_exec_dir/../rtbench/bandwidth-threads -c 0,1,2 ${application_args["bandwidth-threads"]} \
                            -l2 -o $nfs_data_dir/$application/interference_${application}_${loop}.csv" &
					interf_task="$!"
				fi
				#shellcheck disable=2068
				ssh "$ssh_target" "$nfs_exec_dir/$app_exec_cmd ${runtime_args[*]} \
                ${application_args[$application]} ${suite_tasks[$suite]}${orig_jobs} \
                $app_exec_tail $nfs_data_dir/${application}/${application}_${loop}${app_log_ext}"
				if [[ -n "$interf_task" ]]; then
					echo "Stopping interference"
					ssh "$ssh_target" killall bandwidth-threads
					#waitpid -e "$interf_task"
				fi
				set +x
			end_timestamp=$(date '+%s')
			echo "Loop took $((end_timestamp - start_timestamp))s"
			else
				echo "SKIP $experiment ${loop}"
			fi
		done
	fi
done
ssh "$ssh_target" sync
