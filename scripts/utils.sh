declare -A hw_ids
declare -A hw_starts
declare -A sw_starts
declare -A sw_ids
declare -A sw_modes
declare -A common_args
declare -A watcher_args
declare -A suite_memloc_args
declare -A suite_applications
declare -A app_times
declare -A application_args
declare -a runtime_args
declare chosen_migration_dsts
declare app_exec_cmd
declare app_exec_tail
declare app_log_ext
declare engine

suite_memloc_args[tflite]="--fixed_arena_start="
suite_memloc_args[rtbench]="--heap-location="

if [[ "$jobs" -gt 0 ]]; then
	common_args[tflite]="--num_runs=$jobs --min_secs=-1 --max_secs=300 --num_threads=3"
	common_args[rtbench]="-t $jobs -l2"
else
	common_args[tflite]="--max_secs=300 --num_threads=3"
	common_args[rtbench]="-l2"
fi

suite_applications[tflite]="mobilenet yolo11n_int8"
suite_applications[rtbench]="canny mser disparity"

application_args[mobilenet]="--graph=$nfs_exec_dir/mobilenet_quant_v1_224.tflite"
application_args[yolo11n_int8]="--graph=$nfs_exec_dir/yolo11n_int8.tflite"
application_args[canny]="-b '$nfs_exec_dir/canny/fullhd.bmp /dev/null'"
application_args[disparity]="-b '$nfs_exec_dir/disparity/vga'"
application_args[mser]="-b '$nfs_exec_dir/mser/vga'"
application_args[bandwidth]="-b '-m 16384 -a write'"
application_args[bandwidth-threads]="-b '-m 16384 -a write -b private'"

watcher_args[yolo11n_int8]="--fixed_arena_size=25600"
watcher_args[mobilenet]="--fixed_arena_size=512"
watcher_args[canny]="-m 20M"
watcher_args[disparity]="-m 11M"
watcher_args[mser]="-m 24M"
watcher_args[bandwidth]="-m 17M"
watcher_args[bandwidth-threads]="-m 51M"

app_times[mser]="0.363"
app_times[disparity]="1.508"
app_times[canny]="4.434"
app_times[mobilenet]="0.057"
app_times[yolo11n_int8]="0.372"

function get_exec_params() {
	local suite="$1"
	local application="$2"
	read -ra runtime_args <<<"${common_args[$suite]}"
	case "$suite" in
	rtbench)
		app_exec="$application"
		if [[ "$application" == "canny" ]]; then
			app_exec_cmd="$application/$application"
		else
			app_exec_cmd="$application/vga/$application"
		fi
		app_exec_tail=" -o"
		app_log_ext=".csv"
		;;
	tflite)
		app_exec="benchmark_model"
		app_exec_cmd="$app_exec"
		app_exec_tail=" >"
		app_log_ext=".log"
		;;
	*)
		echo "$suite $application not supported"
		exit 1
		;;
	esac
}

function get_dst_from_target() {
	# State tracker: 'HW' or 'SW'
	current_section=""

	while read -r line; do
		if [[ "$line" =~ ^(HW|SW)[[:space:]]+destinations ]]; then
			current_section="${BASH_REMATCH[1]}"
			continue
		fi
		if [[ "$line" =~ ^SW[[:space:]]+migration[[:space:]]+modes ]]; then
			current_section="modes"
		fi
		if [[ "$current_section" == "modes" ]]; then
			if [[ "$line" =~ ([0-9]+):[[:space:]]+MIGRATION_MODE_([A-Z_]+) ]]; then
				mode_name=${BASH_REMATCH[2],,}
				sw_modes[$mode_name]=${BASH_REMATCH[1]}
			fi
		else
			if [[ "$line" =~ id:[[:space:]]+([0-9]+),[[:space:]]+name:[[:space:]]+(.*),[[:space:]]+size:[[:space:]]+[0-9]+,[[:space:]]+start:[[:space:]]+(0x[0-9a-fA-F]+|[0-9]+) ]]; then
				id="${BASH_REMATCH[1]}"
				name="${BASH_REMATCH[2]}"
				start="${BASH_REMATCH[3]}"
				case "$name" in
				*Buddy*Allocator*)
					name="DRAM"
					;;
				*privatedram*)
					name="pDRAM"
					;;
				*privatepldramlo*)
					name="plDRAMlo"
					;;
				*privatepldramhi*)
					name="plDRAMhi"
					;;
				*bram*)
					name="BRAM"
					;;
				*revert*)
					name="revert"
					;;
				*)
					echo "Name $name not supported!"
					exit 1
					;;
				esac
				if [[ "$current_section" == "HW" ]]; then
					hw_ids["$name"]="$id"
					hw_starts["$name"]="$start"
				elif [[ "$current_section" == "SW" ]]; then
					sw_ids["$name"]="$id"
					sw_starts["$name"]="$start"
				fi
			fi
		fi
	done <<<"$(ssh "$ssh_target" /Locusta/rtbench/periodic_migration -h)"
}

function get_migration_location() {
	local location="$1"
	local engine="$2"
	local loc_type="$3"
	case "$location" in
	baseline_nomw)
		;;
	baseline)
		runtime_args+=("${watcher_args[$application]}")
		;;
	overheads)
		runtime_args+=("${watcher_args[$application]}")
		if [[ "$loc_type" == "dst" ]]; then
			dst_id="255"
		fi
		;;
	DRAM)
		runtime_args+=("${watcher_args[$application]}")
		if [[ "$loc_type" == "src" ]]; then
			if [[ "$engine" == "sw" ]]; then
				runtime_args+=("${suite_memloc_args[$suite]}${sw_starts["$location"]}")
				src_id="${sw_ids["$location"]}"
			elif [[ "$engine" == "hw" ]]; then
				src_id="${hw_ids[revert]}"
			fi
		elif [[ "$loc_type" == "dst" ]]; then
			if [[ "$engine" == "sw" ]]; then
				dst_id="${sw_ids["$location"]}"
			fi
		fi
		;;
	*)
		if [[ "$loc_type" == "src" ]]; then
			if [[ "$engine" == "sw" ]]; then
				runtime_args+=("${suite_memloc_args[$suite]}${sw_starts["$location"]}")
				src_id="${sw_ids["$location"]}"
			elif [[ "$engine" == "hw" ]]; then
				runtime_args+=("${suite_memloc_args[$suite]}${hw_starts["$location"]}")
				src_id="${hw_ids[revert]}"
			fi
		elif [[ "$loc_type" == "dst" ]]; then
			if [[ "$engine" == "sw" ]]; then
				dst_id="${sw_ids["$location"]}"
			elif [[ "$engine" == "hw" ]]; then
				dst_id="${hw_ids["$location"]}"
			fi
		fi
		;;
	esac
}

function parse_migrations() {
	local experiment="$1"
	local source_location=${experiment%%2*}
	local rest=${experiment#*2}
	local destination=${rest%%-*}
	rest=${rest#*-}
	engine=${rest%%-*}
	local mode=${rest#*-}
	echo "src:$source_location dst:$destination engine:$engine mode:$mode"
	local src_id=""
	local dst_id=""
	get_migration_location "$source_location" "$engine" "src"
	get_migration_location "$destination" "$engine" "dst"
	if [[ "$engine" == "sw" ]]; then
		if [[ ! "$mode" =~ baseline.*|warmup|overheads ]]; then
			mode_id=${sw_modes[$mode]}
		else
			mode_id=""
		fi
		chosen_migration_dsts="$dst_id:$mode_id,$src_id:$mode_id"
	elif [[ "$engine" == "hw" ]]; then
		chosen_migration_dsts="$dst_id,$src_id"
	else
		chosen_migration_dsts="$dst_id"
	fi
}

function on_exit() {
	set +e
	ssh "$ssh_target" "killall -q periodic_migration bandwidth bandwidth-threads benchmark_model ${suite_applications[rtbench]}"
	set -e
}

get_dst_from_target
