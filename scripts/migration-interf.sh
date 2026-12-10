#!/usr/bin/env bash
set -euo pipefail

declare script_dir
script_dir="$(
	cd -- "$(dirname -- "${BASH_SOURCE[0]}")" >/dev/null 2>&1
	pwd -P
)"

declare -A app_alone_interval
declare -A app_interf_interval
declare -A app_lines

app_alone_interval[disparity]=6
app_interf_interval[disparity]=15
app_lines[disparity]=39
app_alone_interval[mser]=1
app_interf_interval[mser]=3
app_lines[mser]=29
app_alone_interval[canny]=30
app_interf_interval[canny]=100
app_lines[canny]=82

declare engine="sw"
declare ssh_target="root@10.210.1.8"
declare suite="rtbench"
#declare application="disparity"
declare -i migrate_app=1

for application in mser disparity canny; do

declare -a app_extra_args=()
declare -a interf_extra_args=()
declare what_to_migrate
declare -i jobs=0
declare -i pid_to_migrate
declare -i target_task
declare -i target_pid

declare -i alone_interval=${app_alone_interval[$application]}
declare -i interf_interval=${app_interf_interval[$application]}
declare -i exp_time=$((2 * alone_interval + 3 * interf_interval))
declare nfs_data_dir=/data/migration-interf/$suite/$application/$engine
declare nfs_exec_dir=/Locusta/$suite
declare dir=/nfsroot/fciraolo/data/francesco-zcu/migration-interf/$suite/$application/$engine

source "$script_dir/utils.sh"

case "$suite" in
tflite)
	app_extra_args=("--min_secs=$exp_time")
	;;
rtbench)
	jobs="$(echo "($exp_time + ${app_times[$application]}-1) / ${app_times[$application]}" | bc)"
	if [[ "$jobs" -lt "5" ]]; then
		jobs=5
	fi
	app_extra_args=("-t $jobs")
	;;
*)
	echo "$suite in an unsupported suite!"
	exit 1
	;;
esac

if [[ $migrate_app -gt 0 ]]; then
	what_to_migrate="application"
	app_extra_args+=("${watcher_args[$application]}" "${suite_memloc_args[$suite]}${sw_starts[plDRAMhi]}")
else
	what_to_migrate="interf"
	interf_extra_args+=("${watcher_args["bandwidth-threads"]}" "${suite_memloc_args[$suite]}${sw_starts[plDRAMhi]}")
fi
echo "Experiment will migrate $what_to_migrate"

case "$engine" in
sw)
	declare -n dst_ids=sw_ids
	revert=${sw_ids[DRAM]}
	;;
hw)
	declare -n dst_ids=hw_ids
	revert=${hw_ids[revert]}
	;;
*)
	echo "$engine in an unsupported engine!"
	exit 1
	;;
esac

mkdir -p "$dir"
on_exit
for loop in {1..30}; do
	echo "Start $suite-$application in PS-DRAM sample #${loop}"
	get_exec_params "$suite" "$application"
	output_file="${nfs_data_dir}/${application}_migrate-${what_to_migrate}_${loop}${app_log_ext}"
	migration_file="$dir/migration_timestamp_migrate-${what_to_migrate}_${loop}.csv"
	if [[ "$(wc -l <"$dir/${application}_migrate-${what_to_migrate}_${loop}${app_log_ext}")" -ge "${app_lines[$application]}" ]] && [[ "$(wc -l <"$migration_file")" -ge "3" ]]; then
		echo "SKIP $output_file"
		continue
	fi
	set -x
	if [[ "$what_to_migrate" == "application" ]]; then
		ssh "$ssh_target" "$nfs_exec_dir/periodic_migration -s ${dst_ids[pDRAM]}" -w &
	fi
	ssh "$ssh_target" "$nfs_exec_dir/../busybox-armv8l taskset 0x8 $nfs_exec_dir/$app_exec_cmd ${runtime_args[*]} ${application_args[$application]} ${app_extra_args[*]} \
    $app_exec_tail $output_file" &
	target_task=$!
	sleep "$alone_interval"
	ssh "$ssh_target" /Locusta/pdb
	target_pid=$(ssh "$ssh_target" pidof "$app_exec")
	set +x
	if [[ "$what_to_migrate" == "application" ]]; then
		pid_to_migrate=$target_pid
	fi

	echo "Starting interference PS-DRAM"
	set -x
	if [[ "$what_to_migrate" == "interf" ]]; then
		ssh "$ssh_target" "$nfs_exec_dir/periodic_migration -s ${dst_ids[pDRAM]}" -w &
	fi
	ssh "$ssh_target" "$nfs_exec_dir/dump_time -m $nfs_data_dir/bw_start_migrate-${what_to_migrate}.log"
	# for i in {0..2}; do
	# 	ssh "$ssh_target" "$nfs_exec_dir/../rtbench/bandwidth \
	#         ${common_args[rtbench]} ${application_args[bandwidth]}  ${watcher_args[bandwidth]} -c $i -l1\
	#       >/dev/null 2>&1 " &
	#    interf_tasks+=("$!")
	# done
	ssh "$ssh_target" "$nfs_exec_dir/../rtbench/bandwidth-threads \
         ${common_args[rtbench]} ${application_args["bandwidth-threads"]} ${interf_extra_args[*]} -c 0,1,2 -l1\
       >/dev/null" &
	interf_tasks+=("$!")
	set +x
	sleep "$interf_interval"
	#read -ra interf_pids <<<"$(ssh "$ssh_target" pidof bandwidth)"
	interf_pids="$(ssh "$ssh_target" pidof bandwidth-threads)"
	if [[ "$what_to_migrate" != "application" ]]; then
		pid_to_migrate=$interf_pids
	fi

	echo "Migration of $what_to_migrate to PL-DRAM"
	set -x
	ssh "$ssh_target" "$nfs_exec_dir/periodic_migration  -t $pid_to_migrate -s $revert"
	set +x
	#echo "Migration of $what_to_migrate to pDRAM"
	#ssh "$ssh_target" "$nfs_exec_dir/periodic_migration  -t $pid_to_migrate -s ${dst_ids[pDRAM]}"
	sleep "$interf_interval"
	ssh "$ssh_target" /Locusta/pdb

	echo "Stopping interference"
	for interf_pid in "${interf_pids[@]}"; do
		ssh "$ssh_target" kill -INT "$interf_pid"
	done
	for interf_task in "${interf_tasks[@]}"; do
		wait -f "$interf_task"
	done
	ssh "$ssh_target" "$nfs_exec_dir/dump_time -m $nfs_data_dir/bw_stop_migrate-${what_to_migrate}.log"

	if [[ "$what_to_migrate" == "application" ]]; then
		sleep "$interf_interval"
		echo "Migrate $application back to pDRAM"
		ssh "$ssh_target" "$nfs_exec_dir/periodic_migration -t $target_pid -s ${dst_ids[pDRAM]}"
	fi

	echo "Waiting for $application to terminate"
	sleep 2
	ssh "$ssh_target" /Locusta/pdb

	wait -f "$target_task"
	ssh "$ssh_target" sync
	scp "$ssh_target":/tmp/migrations_done.csv "$migration_file"
done
done
echo "Plotting experiment"
python "$script_dir"/timeline_and_bars.py -r "$dir" -m "$what_to_migrate"
echo "Done"
