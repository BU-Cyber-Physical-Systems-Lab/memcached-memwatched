#define _GNU_SOURCE
#include "locusta.h"
#include "at_intf_user.h"
#include "page_migration_lib.h"
#include "segfault_handler.h"
#include <errno.h>
#include <inttypes.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

/// Size of the migration in pages
static size_t heap_size_pages = -1;
/// Source address of the migration
static void *migration_source = NULL;
/// destinations for sync migration
static struct migration_dst *sw_dsts;
/// Number of detected sync destinations
static size_t sw_dsts_count = 0;
/// destinations for async migration
static struct migration_dst *hw_dsts;
/// Number of detected async destinations
static size_t hw_dsts_count = 0;
/// The amount of logs to print
static int verbose = 0;
/// true when we can receive a migration request
static volatile bool can_migrate = false;
/// true if migration setup was done
static bool migration_setup = false;
/// The signal mask for all the migration signals
static sigset_t migration_signal_mask;

static bool need_to_revert_locusta = false;

static int locusta_revert_dst_id=-1;

static FILE *migrations_file = NULL;

static pid_t tool_pid = 0;

/// Get timestamp from CLOCK_MONOTONIC
static inline long double get_timestamp(void) {
    if (sysconf(_SC_MONOTONIC_CLOCK) > 0) {
        /* monotonic clock present */
        struct timespec ts;
        if (clock_gettime(CLOCK_MONOTONIC, &ts) == 0) {
            return (long double)(ts.tv_sec + ts.tv_nsec / 1e9);
        } else {
            perror("Cannot get timestamp");
        }
    }
    return -1;
}

/// Maximum number of logged migrations
#define MAX_LOGGED_MIGRATIONS 1024

/// Array that stores the timestamp of each migration
static long double start_migration_timestamp[MAX_LOGGED_MIGRATIONS];
static long double end_migration_timestamp[MAX_LOGGED_MIGRATIONS];
static int migration_id = 0;

/**@brief Select destination from migration destination address.
 * @param[in] engine The from which destinations are searched.
 * @param[in] address The address to match to a destination.
 * @returns the migration destination or NULL on failure.
 */
static inline struct migration_dst *
select_dst_from_addr(enum migration_engine engine, size_t addr) {
    struct migration_dst *dsts = NULL;
    int dsts_len = 0;
    switch (engine) {
    case MIGRATION_ENGINE_LOCUSTA:
        dsts = hw_dsts;
        dsts_len = hw_dsts_count;
        break;
    case MIGRATION_ENGINE_SW:
        dsts = sw_dsts;
        dsts_len = sw_dsts_count;
        break;
    default:
        fprintf(stderr, "ERROR: Engine %d has no supported destinations!\n",
                engine);
        return NULL;
    }
    for (int i = 0; i < dsts_len; i++) {
        if (verbose > 0) {
            fprintf(stderr,
                    "DEBUG: looking at destination %d: id %d name:%s engine %d "
                    "size: %lx, start 0x%lx\n",
                    i, dsts[i].id, dsts[i].name, dsts[i].engine, dsts[i].size,
                    dsts[i].start);
        }
        if (dsts[i].start == addr) {
            if (verbose > 0) {
                fprintf(stderr, "DEBUG: selected destination %d, %s, id %d\n",
                        i, dsts[i].name, dsts[i].id);
            }
            return dsts + i;
        }
    }
    return NULL;
}

/** @brief trigger a migration to selected destination with the selected engine
 * and mode
 *  @param[in] dst The selected destination.
 *  @param[in] engine The selected engine.
 *  @param[in] mode The selected mode.
 *  @return 0 on success, -1 on failure.
 */
static inline int trigger_migration(int dst_id, enum migration_engine engine,
                                    enum migration_mode mode) {
    int res;
    struct migration_dst *dst = NULL;
    size_t migration_size = 0;
    union at_response response = {0};
    if (migration_source == NULL) {
        fprintf(stderr, "ERROR: Migration source is NULL!\n");
        return -1;
    }
    if (heap_size_pages <= 0) {
        fprintf(stderr, "ERROR: Invalid heap size page count!\n");
        return -1;
    }
    if (engine == MIGRATION_ENGINE_LOCUSTA) {
        for (int i = 0; i < hw_dsts_count; i++) {
            if (hw_dsts[i].id == dst_id) {
                dst = hw_dsts + i;
            }
        }
    }
    if (engine == MIGRATION_ENGINE_SW) {
        if (mode < MIGRATION_MODE_SYNC || mode > MIGRATION_MODE_ASYNC) {
            fprintf(stderr, "ERROR: Unsupported mode %d for sw migration!\n",
                    mode);
            return -1;
        }
        for (int i = 0; i < sw_dsts_count; i++) {
            if (sw_dsts[i].id == dst_id) {
                dst = sw_dsts + i;
            }
        }
    }
    if (dst == NULL) {
        fprintf(stderr,
                "ERROR: Could not match any dst to engine %d and id %d!\n",
                engine, dst_id);
        return -1;
    }
    if (verbose > 0) {
        fprintf(stderr,
                "DEBUG: Starting migration to %s (id:%d, size: %zu bytes, %zu "
                "pages) with engine %d and mode %d\n",
                dst->name, dst->id, dst->size, dst->size / getpagesize(),
                engine, mode);
    }
    // adjust the migration size accordingly with the size of the destination
    if (dst->size / getpagesize() > 0 &&
        dst->size / getpagesize() < heap_size_pages) {
        migration_size = (dst->size / getpagesize()) - 1;
    } else {
        migration_size = heap_size_pages - 1;
    }
    if (verbose > 0) {
        at_intf_translate((uint64_t)migration_source, 0, &response);
        if (response.success.f == 0) {
            fprintf(stderr,
                    "DEBUG: VA before migration %p, PA PFN before migration: "
                    "0x%" PRIx64 "\n",
                    migration_source, (uint64_t)response.success.pa_pfn);
        } else {
            printf("WARNING: Migration check failed!\n");
        }
    }
    if (verbose > 0) {
        printf("DEBUG: heap size %lu bytes destination size %lu bytes chosen "
               "migration "
               "size %lu\n",
               heap_size_pages, dst->size / getpagesize(), migration_size);
        fprintf(stderr,
                "DEBUG: migrating pages from %p to destination %d (start at "
                "0x%lx) with "
                "size %lu\n",
                migration_source, dst_id, dst->start, migration_size);
    }
    long double start = get_timestamp(), end;
    res = migrate_pages_to_dst(migration_source, migration_size, engine, dst_id,
                               mode);

    end = get_timestamp();
    if (verbose > 0) {
        printf("INFO: Migration call took:%Lfs\n", end - start);
    }
    if (verbose > 0) {
        at_intf_translate((uint64_t)migration_source, 0, &response);
        if (response.success.f == 0) {
            fprintf(stderr,
                    "DEBUG: VA after migration %p, PA PFN after migration: "
                    "0x%" PRIx64 "\n",
                    migration_source, (uint64_t)response.success.pa_pfn);
        } else {
            printf("WARNING: Migration check failed!\n");
        }
    }
    if (res < 0) {
        fprintf(stderr, "ERROR: Migration failed!\n");
    }
    return res;
}

/** @brief handler of the migration using locusta library
 *  @param[in] sig Signal number
 *  @param[in] info siginfo_t, unused.
 *  @param[in] ucontext userland context before signal, unused.
 */
static void locusta_handler(int sig, siginfo_t *info, void *ucontext) {
    union migration_signal_value signal_value;
    signal_value.sival_ptr = info->si_value.sival_ptr;
    bool expected_migration_status = true, desired_migration_status = false;
    // https://gcc.gnu.org/onlinedocs/gcc/_005f_005fatomic-Builtins.html
    if (!__atomic_compare_exchange(&can_migrate, &expected_migration_status,
                                   &desired_migration_status, false,
                                   __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST)) {
        if (verbose > 0) {
            fprintf(stderr, "WARN: Another migration request is already being "
                            "processed, try later\n");
        }
        return;
    }
    if (migration_id < MAX_LOGGED_MIGRATIONS) {
        start_migration_timestamp[migration_id] = get_timestamp();
        if (verbose > 0) {
            fprintf(stderr, "logging migration!\n");
        }
    } else {
        if (verbose > 0) {
            fprintf(stderr, "Cannot log migration!\n");
        }
    }
    if (signal_value.payload.engine >= MIGRATION_ENGINE_SW &&
        signal_value.payload.engine <= MIGRATION_ENGINE_LOCUSTA) {
        if (verbose >= 0) {
            fprintf(stderr,
                    "%Lf Triggering migration with dst: %hhu, engine %hhu and mode "
                    "%hhu\n",get_timestamp(),
                    signal_value.payload.dst_id, signal_value.payload.engine,
                    signal_value.payload.mode);
        }
        if (signal_value.payload.engine == MIGRATION_ENGINE_LOCUSTA) {
            if (signal_value.payload.dst_id != locusta_revert_dst_id) {
                need_to_revert_locusta = true;
            } else {
                need_to_revert_locusta=false;
            }
        }
        trigger_migration(signal_value.payload.dst_id,
                          signal_value.payload.engine,
                          signal_value.payload.mode);
    } else {
        if (verbose > 0) {
            fprintf(stderr,
                    "Migration with dst: %hhu, engine %hhu and mode %hhu "
                    "considered DUMMY migration!\n",
                    signal_value.payload.dst_id, signal_value.payload.engine,
                    signal_value.payload.mode);
        }
    }
    if (migration_id < MAX_LOGGED_MIGRATIONS) {
        end_migration_timestamp[migration_id] = get_timestamp();
        if (verbose > 0) {
            printf("INFO: Migration start timestamp:%Lf, end timestamp:%Lf, "
                   "duration %Lfs\n",
                   start_migration_timestamp[migration_id],
                   end_migration_timestamp[migration_id],
                   end_migration_timestamp[migration_id] -
                       start_migration_timestamp[migration_id]);
        }
        migration_id++;
    }
    desired_migration_status = true;
    __atomic_store(&can_migrate, &desired_migration_status, __ATOMIC_SEQ_CST);
}

void print_destinations(struct migration_dst *dsts, size_t count) {
    int i;
    printf("Found %lu destinations: \n", count);
    for (i = 0; i < count; i++) {
        printf("\t id: %d, name: %s, size: %ld, start: 0x%lx\n", dsts[i].id,
               dsts[i].name, dsts[i].size, dsts[i].start);
    }
}

/* void on_exit_migration_cleanup(int intarg, void *voidarg) { */
/*     destroy_migration_handler(); */
/* } */

int setup_migration(void *source, size_t offset, size_t size,
                    int verbose_level) {
    int res = -1;
    bool current_setup_val = false;
    verbose = verbose_level;
    need_to_revert_locusta=false;
    if (verbose >= 0) {
        fprintf(stderr,
                "DEBUG: migration source addr %p, offset 0x%lx, size: %lu\n",
                source, offset, size);
    }
    __atomic_load(&can_migrate, &current_setup_val, __ATOMIC_SEQ_CST);
    if (current_setup_val) {
        fprintf(stderr,
                "ERROR: Attempting to setup migration handler twice!\n");
        return -1;
    }
    install_segfault_handler();
    // get migration destinations
    res = migration_list_destinations(MIGRATION_ENGINE_SW, &sw_dsts,
                                      &sw_dsts_count);
    if (res < 0) {
        fprintf(stderr,
                "ERROR: Cannot enumerate software migration destinations!\n");
        return res;
    }
    if (verbose > 0) {
        printf("SW destinations for migration:\n");
        print_destinations(sw_dsts, sw_dsts_count);
    }
    res = migration_list_destinations(MIGRATION_ENGINE_LOCUSTA, &hw_dsts,
                                      &hw_dsts_count);
    if (res < 0) {
        fprintf(stderr,
                "ERROR: Cannot enumerate locusta migration destinations!\n");
        return res;
    }
    for (int i = 0; i < hw_dsts_count; i++) {
        if (strstr(hw_dsts[i].name, "revert") != NULL) {
            locusta_revert_dst_id = hw_dsts[i].id;
            break;
      }
    }
    if (locusta_revert_dst_id < 0) {
        fprintf(stderr,
                "ERROR: Cannot find locusta revert ID!\n");
        return -1;
    }
    if (verbose > 0) {
        printf("HW destinations for migration:\n");
        print_destinations(hw_dsts, hw_dsts_count);
        fprintf(stderr, "DEBUG: Setting up migration signals\n");
    }
    if (source == NULL) {
        fprintf(stderr, "ERROR: NULL migration destination!\n");
        return -1;
    }
    if (size == 0) {
        fprintf(stderr, "ERROR: Invalid size for migration area!\n");
        return -1;
    }
    res = sigaddset(&migration_signal_mask, MIGRATION_SIGNAL);
    if (res < 0) {
        perror("ERROR: Cannot add migration signal to mask while setting "
               "up locusta signal "
               "handler\n");
        return res;
    }
    struct sigaction locusta_action = {.sa_mask = migration_signal_mask,
                                       .sa_sigaction = locusta_handler,
                                       .sa_flags = SA_SIGINFO};
    res = sigaction(MIGRATION_SIGNAL, &locusta_action, NULL);
    if (res < 0) {
        fprintf(stderr,
                "ERROR: Cannot setup locusta signal handler for signal %s, "
                "%s\n",
                strsignal(MIGRATION_SIGNAL), strerror(errno));
    }
    migration_source = source;
    heap_size_pages = size;
    migrations_file = fopen("/tmp/migrations_done.csv", "w+");
    fprintf(migrations_file,
            "start_timestamp (s),end_timestamp (s),duration (s)\n");
    if (offset > 0) {
        struct migration_dst *premigration_dst =
            select_dst_from_addr(MIGRATION_ENGINE_SW, offset);
        if (verbose > 0) {
            fprintf(stderr, "DEBUG: triggering premigration to 0x%lx\n",
                    premigration_dst->start);
        }
        trigger_migration(premigration_dst->id, MIGRATION_ENGINE_SW,
                          MIGRATION_MODE_SYNC);
        if (verbose > 0) {
            fprintf(stderr, "DEBUG: premigration to 0x%lx done\n",
                    premigration_dst->start);
        }
    }
    /* res = on_exit(on_exit_migration_cleanup, NULL); */
    /* if (res < 0) { */
    /*     fprintf(stderr, "ERROR: Cannot register migiration cleanup on exit"); */
    /*     return -1; */
    /* } else { */
    /*     fprintf(stderr,"DEBUG: Registered migration cleanup on exit\n"); */
    /* } */
    current_setup_val = true;
    __atomic_store(&can_migrate, &current_setup_val, __ATOMIC_SEQ_CST);
    __atomic_store(&migration_setup, &current_setup_val, __ATOMIC_SEQ_CST);
    if (verbose > 0) {
        fprintf(stderr, "DEBUG: migration setup done\n");
    }
    return 0;
}

int start_periodic_migration_tool(void) {
    int res = 0;
    bool current_setup_val;
    __atomic_load(&migration_setup, &current_setup_val, __ATOMIC_SEQ_CST);
    if (!current_setup_val) {
        fprintf(stderr, "Skipping start of periodic migration, "
                        "handler was not setup\n");
        return 0;
    }
    FILE *tool_pid_file = fopen("/tmp/periodic_migration", "r");
    if (tool_pid_file == NULL) {
        fprintf(stderr, "/tmp/periodic_migration not found, skipping signal\n");
        return 0;
    }
    FILE *my_pid_file = fopen("/tmp/bmark_to_migrate", "w+");
    if (my_pid_file == NULL) {
        perror("cannot create /tmp/bmark_to_migrate");
        exit(-1);
    }
    fprintf(my_pid_file, "%d", getpid());
    fflush(my_pid_file);
    fclose(my_pid_file);
    res = fscanf(tool_pid_file, "%d", &tool_pid);
    fclose(tool_pid_file);
    printf("Restarting periodic migration (sending signal %d) process with "
           "PID: %d\n",
           RESTART_SIGNAL, tool_pid);
    res = kill(tool_pid, RESTART_SIGNAL);
    return res;
}

void destroy_migration_handler(void) {
    int res;
    bool expected_setup_status = true, desired_setup_status = false,
         waiting_for_migration;
    if (!__atomic_compare_exchange(&migration_setup, &expected_setup_status,
                                   &desired_setup_status, false,
                                   __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST)) {
        fprintf(stderr, "DEBUG: Migration cleanup alredy called, skipping 2n call\n");
        return;
    }
    if (tool_pid > 0) {
        fprintf(stderr, "DEBUG: Killing periodic_migation program\n");
    res = kill(tool_pid, SIGINT);
    if (res < 0) {
        perror("Cannot stop migration program\n");
    }
    }
    if (verbose >= 0) {
        fprintf(stderr, "DEBUG: Disabling migration handler\n");
    }
    res = sigprocmask(SIG_BLOCK, &migration_signal_mask, NULL);
    if (res < 0) {
        perror(
            "ERROR: Cannot block migration signals while removing up locusta "
            "signal "
            "handler\n");
    }
    if (verbose > 0) {
        printf("DEBUG: Waiting for last migration request to end\n");
    }
    do {
        waiting_for_migration = !__atomic_compare_exchange(
            &can_migrate, &expected_setup_status, &desired_setup_status, false,
            __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST);
    } while (waiting_for_migration);
    if (verbose > 0) {
        fprintf(stderr, "DEBUG: Disabled new migrations\n");
    }
    if (migrations_file != NULL) {
        if (verbose > 0) {
            printf("DEBUG: Saving migration timestamps to file\n");
        }
        for (int i = 0; i < migration_id; i++) {
            fprintf(migrations_file, "%Lf,%Lf,%Lf\n",
                    start_migration_timestamp[i], end_migration_timestamp[i],
                    end_migration_timestamp[i] - start_migration_timestamp[i]);
        }
        fflush(migrations_file);
        fclose(migrations_file);
    }
    /* if (need_to_revert_locusta) { */
    /*     fprintf(stderr, "DEBUG: Moving back pages to their origian location\n"); */
    /* need_to_revert_locusta=false; */
    /*     sleep(2); */
    /*     trigger_migration(locusta_revert_dst_id, MIGRATION_ENGINE_LOCUSTA,0); */
    /* } */
    //fprintf(stderr, "DEBUG: About to do migration cleanup\n");
    fprintf(stderr, "DEBUG: Doing migration cleanup\n");
    migration_cleanup();
    fprintf(stderr, "DEBUG: waiting until it's safe to exit\n");
    while(!migration_safe_to_exit()){}
    sleep(1);
    if (verbose >= 0) {
        fprintf(stderr, "DEBUG: Done migration cleanup\n");
    }
    unlink("/tmp/bmark_to_migrate");
}
