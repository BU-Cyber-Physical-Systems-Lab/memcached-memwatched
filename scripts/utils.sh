declare -A hw_ids
declare -A hw_starts
declare -A sw_starts
declare -A sw_ids
declare -A sw_modes
declare -A common_args
declare -A suite_watcher_args
declare -A suite_memloc_args
declare -A suite_applications
declare -A app_times
declare -A interf_app_times
declare -A app_wss
declare -A application_args
declare -A suite_tasks
declare -A suite_migration_size_args
declare -a runtime_args
declare chosen_migration_dsts
declare app_exec_cmd
declare app_exec_tail
declare app_log_ext
declare engine

suite_memloc_args[tflite]="--fixed_arena_start="
suite_memloc_args[rtbench]="--heap-location="

common_args[tflite]="--max_secs=3000 --min_secs=-1 --num_threads=3"
common_args[rtbench]="-l2"

suite_tasks[tflite]="--num_runs="
suite_tasks[rtbench]="-t "

suite_applications[tflite]="yolo11n_int8 mobilenet"
#suite_applications[rtbench]="mser disparity canny localization multi_ncut pca sift stitch svm texture_syntesys tracking"
echo "excluding multi-ncut sift, stitch for timing issues!"
suite_applications[rtbench]="mser disparity canny pca svm texture_synthesis tracking localization"
#suite_applications[rtbench]="mser disparity"

application_args[mobilenet]="--graph=$nfs_exec_dir/mobilenet_quant_v1_224.tflite"
application_args[yolo11n_int8]="--graph=$nfs_exec_dir/yolo11n_int8.tflite"
application_args[canny]="-b '$nfs_exec_dir/canny/vga.bmp /dev/null'"
application_args[disparity]="-b '$nfs_exec_dir/disparity/vga'"
application_args[localization]="-b '$nfs_exec_dir/localization/vga'"
application_args[mser]="-b '$nfs_exec_dir/mser/vga'"
application_args[multi_ncut]="-b '$nfs_exec_dir/multi_ncut/vga'"
application_args[pca]="-b '$nfs_exec_dir/pca/test/sat.tst 2000 37 R'"
application_args[sift]="-b '$nfs_exec_dir/sift/vga'"
application_args[stitch]="-b '$nfs_exec_dir/stitch/vga'"
application_args[svm]="-b '$nfs_exec_dir/svm/cif'"
application_args[texture_synthesis]="-b '$nfs_exec_dir/texture_synthesis/vga'"
application_args[tracking]="-b '$nfs_exec_dir/tracking/vga'"
application_args[bandwidth]="-b '-m 16384 -a write'"
application_args[bandwidth-threads]="-b '-m 16384 -a write -b private'"


app_wss[yolo11n_int8]=25600
app_wss[mobilenet]=512
#app_wss[canny]=20971520
app_wss[canny]=4194304
app_wss[disparity]=11534336
app_wss[localization]=524288
app_wss[mser]=25165824
app_wss[multi_ncut]=33554432
app_wss[pca]=524288
app_wss[sift]=104857600
app_wss[stitch]=15728640
app_wss[svm]=5242880
app_wss[texture_synthesis]=7340032
app_wss[tracking]=22020096
app_wss[bandwidth]=17825792
app_wss[bandwidth-threads]=53477376

app_times[disparity]="1.508"
app_times[localization]="2.697"
app_times[mser]="0.363"
app_times[multi_ncut]=""
app_times[pca]="0.044"
app_times[sift]="4.00"
app_times[stitch]="5.75"
app_times[svm]="0.70"
app_times[texture_synthesis]="0.285"
app_times[tracking]="0.830"
#app_times[canny]="4.434"
app_times[canny]="0.95"
app_times[mobilenet]="0.057"
app_times[yolo11n_int8]="0.372"

interf_app_times[yolo11n_int8]="0.755"
interf_app_times[disparity]="1.93"
interf_app_times[localization]="2.76"
interf_app_times[mser]="0.68"
interf_app_times[multi_ncut]=
interf_app_times[sift]="4.90"
interf_app_times[stitch]="6.40"
interf_app_times[svm]="0.70"
interf_app_times[texture_synthesis]="0.30"
interf_app_times[tracking]="0.95"
interf_app_times[canny]="0.96"
interf_app_times[pca]="0.058"
interf_app_times[mobilenet]="0.140"

suite_watcher_args[tflite]="--fixed_arena_size="
suite_watcher_args[rtbench]="-m "

suite_migration_size_args[rtbench]="-L "
suite_migration_size_args[tflite]="--migration_size="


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
            if [[ "$application" == pca ]]; then
			app_exec_cmd="$application/test/$application"
            elif [[ "$application" == svm ]]; then
			app_exec_cmd="$application/cif/$application"
            else
			app_exec_cmd="$application/vga/$application"
            fi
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
		runtime_args+=("${suite_watcher_args[$suite]}${app_wss[$application]}")
		;;
	overheads)
		runtime_args+=("${suite_watcher_args[$suite]}${app_wss[$application]}")
		if [[ "$loc_type" == "dst" ]]; then
			dst_id="255"
		fi
		;;
	DRAM)
		if [[ "$loc_type" == "src" ]]; then
		runtime_args+=("${suite_watcher_args[$suite]}${app_wss[$application]}")
			if [[ "$engine" == "sw" ]]; then
				src_id="${sw_ids["$location"]}"
			elif [[ "$engine" == "hw" ]]; then
				src_id="${hw_ids[revert]}"
			fi
		elif [[ "$loc_type" == "dst" ]]; then
			if [[ "$engine" == "sw" ]]; then
				dst_id="${sw_ids["$location"]}"
			elif [[ "$engine" == "hw" ]]; then
                echo "HW migration to DRAM not possible, you hsould migrate to pDRAM"
                exit 1
			fi
		fi
		;;
	*)
		if [[ "$loc_type" == "src" ]]; then
		runtime_args+=("${suite_watcher_args[$suite]}${app_wss[$application]}")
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
    local suite="$2"
    local application="$3"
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

function check_pages() {
    local migration_period="$1"
    local target_pid="$2"
    while kill -s 0 "$target_pid"; do
        ssh "$ssh_target" /Locusta/pdb
        sleep "$migration_period"
    done
    ssh "$ssh_target" /Locusta/pdb
}

get_dst_from_target
