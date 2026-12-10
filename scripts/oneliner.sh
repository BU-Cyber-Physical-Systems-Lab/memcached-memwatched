#!/usr/bin/env bash
#$1: subfolder of each experiment
#$2: ssh target (i.e. "root@10.210.1.187" or "daniele")
#$3: engine {hw or sw}
#$4 list of benchmarks to use
set -euo pipefail
declare -a experiments
declare script_dir

script_dir="$(
	cd -- "$(dirname -- "${BASH_SOURCE[0]}")" >/dev/null 2>&1
	pwd -P
)"
engine="$3"

case "$2" in
daniele)
	ssh_target="root@10.210.1.187"
	board_name="daniele"
	;;
francesco-kria)
	ssh_target="root@10.210.1.235"
	board_name="francesco-kria"
	;;
francesco-zcu)
	ssh_target="root@10.210.1.7"
	board_name="francesco-zcu"
	;;
alanz)
	ssh_target="root@10.210.1.8"
	board_name="francesco-zcu"
	;;
*)
	if (($# < 4)); then
		echo "missing board name for target $2"
		exit 1
	fi
	;;
esac

#experiments_base=("baseline_nomw" "baseline" "overheads")
experiments_base=("baseline")
#targets=("DRAM2plDRAMlo" "DRAM2pDRAM" )
targets=("plDRAMlo2pDRAM")
#sw_modes=("sync" "sync_light" "async")
sw_modes=("sync")

#experiments=("${experiments_base[@]}")
for target in "${targets[@]}"; do
    if [[ "$engine" == "hw" ]]; then
	experiments+=("$target-hw-async")
    else
	for mode in "${sw_modes[@]}"; do
		experiments+=("${experiments_base[@]}" "$target-sw-$mode")
	done
    fi
done

for benchmark in $4; do
	if [[ "$benchmark" == "mutilate" ]]; then
		bash "$script_dir/mutilate-migration-multihost.sh" "warmup" "$1/$benchmark" "$board_name" "$ssh_target"
		bmark_script="$benchmark-migration-multihost.sh"
	else
		bmark_script="generic-migration.sh"
	fi
	for experiment in "${experiments[@]}"; do
		bash "$script_dir/$bmark_script" "$experiment" "$benchmark" "$1" "$board_name" "$ssh_target"
	done
	#if [[ -f $script_dir/plots.py ]]; then
	#    python3 "$script_dir/plots.py" "/nfsroot/fciraolo/data/$2/$1"
	#fi

done
