#include "locusta.h"
#include "page_migration_lib.h"
#include "scheduling.h"
#include <errno.h>
#include <fenv.h>
#include <inttypes.h>
#include <limits.h>
#include <math.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>
/// >0 for more verbose output
static int verbose = 0;
/// destinations for sync migration
static struct migration_dst *sw_dsts;
/// Number of detected sync destinations
static size_t sw_dsts_count = 0;
/// destinations for async migration
static struct migration_dst *hw_dsts;
/// Number of detected async destinations
static size_t hw_dsts_count = 0;

static inline long double get_time(void) {
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (long double)(tv.tv_sec + tv.tv_usec / 1000000.0);
}

static inline long double get_timestamp() {
    if (sysconf(_SC_MONOTONIC_CLOCK) > 0) {
        /* monotonic clock present */
        struct timespec ts;

        if (clock_gettime(CLOCK_MONOTONIC, &ts) == 0) {
            return (long double)(ts.tv_sec + ts.tv_nsec / 1e9);
        }
    }
}

static inline void help(char *name) {
    printf("Usage ./%s -t target_pid -s "
           "migration_dst1[:mode,migration_dst2:mode,...] [-p period] [-d "
           "initial delay] [-v verbose] [-w wait for benchmark] [-m get time "
           "from CLOCK_MONOTONIC]\n",
           name);
    printf("NOTE: -s 255 encodes a dummy migration\n");
    printf("SW destinations for migration:\n");
    print_destinations(sw_dsts, sw_dsts_count);
    printf("HW destinations for migration:\n");
    print_destinations(hw_dsts, hw_dsts_count);
    printf("SW migration modes:\n");
    printf("%d: MIGRATION_MODE_SYNC\n", MIGRATION_MODE_SYNC);
    printf("%d: MIGRATION_MODE_SYNC_LIGHT\n", MIGRATION_MODE_SYNC_LIGHT);
    printf("%d: MIGRATION_MODE_SYNC_NO_COPY\n", MIGRATION_MODE_SYNC_NO_COPY);
    printf("%d: MIGRATION_MODE_ASYNC\n", MIGRATION_MODE_ASYNC);
}

int main(int argc, char **argv) {
    char *saveptr,*output_filename = "interrupts.log", *tmp_value = NULL;
    union migration_signal_value *target_dsts = NULL;
    pid_t target = 0;
    unsigned int parsed_dst = 0, parsed_mode = 0;
    int res, opt, recv_sig = 0, num_target_dsts = 0, period_id = 0,
                  tmp_migration_engine = 0;
    double time_spec;
    long seconds, nanoseconds;
    bool wait_for_signal_from_bmark = false, time_monotonic = false,
         value_in_range = false;
    timer_t period_timer;
    struct sigevent event;
    struct itimerspec timer_spec;
    struct timespec initial_delay = {0, 1}, period = {0, 0};
    sigset_t mask;
    res = set_sched_fifo_prio(
        99); // use RTBENCH utils to set this process priority as FIFO 99
    if (res < 0) {
        fprintf(stderr, "Raise priority of migration process\n");
        return -1;
    }
    // get sw migration destinations
    res = migration_list_destinations(MIGRATION_ENGINE_SW, &sw_dsts,
                                      &sw_dsts_count);
    if (res < 0) {
        fprintf(stderr,
                "ERROR: Cannot enumerate software migration destinations!");
        return res;
    }
    if (verbose > 0) {
        printf("SW destinations for migration:\n");
        print_destinations(sw_dsts, sw_dsts_count);
    }
    // get HW migration destinations
    res = migration_list_destinations(MIGRATION_ENGINE_LOCUSTA, &hw_dsts,
                                      &hw_dsts_count);
    if (res < 0) {
        fprintf(stderr,
                "ERROR: Cannot enumerate locusta migration destinations!");
        return res;
    }
    if (verbose > 0) {
        printf("HW destinations for migration:\n");
        print_destinations(hw_dsts, hw_dsts_count);
        fprintf(stderr, "DEBUG: Setting up migration signals\n");
    }
    res = sigemptyset(&mask);
    if (res < 0) {
        fprintf(stderr, "Cannot empty signal mask\n");
        return -1;
    }
    do {
        opt = getopt(argc, argv, "-ht:s:d:p:vwf:m");
        switch (opt) {
        case 'h':
            help(argv[0]);
            return -1;
        case 'm':
            time_monotonic = true;
            break;
        case 'w':
            wait_for_signal_from_bmark = true;
            break;
        case 'v':
            verbose++;
            break;
        case 'f':
            output_filename = optarg;
            break;
        case 's':
            tmp_value = strtok_r(optarg, ",;",&saveptr);
            while (tmp_value != NULL) {
                res = sscanf(tmp_value, "%u:%u", &parsed_dst, &parsed_mode);
                if (res == EOF || res < 1 || parsed_mode > UINT8_MAX ||
                    parsed_dst > UINT8_MAX) {
                    fprintf(stderr,
                            "'%s' does not match the specification or has "
                            "values bigger than %u!\n",
                            optarg, UINT8_MAX);
                    return -1;
                }
                if (verbose > 0) {
                    printf("From '%s' parsed %d parameters: dst %u, mode %u\n",
                           tmp_value, res, parsed_dst, parsed_mode);
                }
                if (res < 2) {
                    parsed_mode = MIGRATION_MODE_SYNC;
                }
                // if destination is outside the range we assume it's a dummy
                // migration!
                if (parsed_dst >= sw_dsts_count + hw_dsts_count) {
                    value_in_range = true;
                    tmp_migration_engine = MIGRATION_ENGINE_LOCUSTA + 1;
                }
                for (int i = 0; i < sw_dsts_count && !value_in_range; i++) {
                    if (sw_dsts[i].id == parsed_dst) {
                        value_in_range = true;
                        tmp_migration_engine = MIGRATION_ENGINE_SW;
                        if (parsed_mode < MIGRATION_MODE_SYNC &&
                            parsed_mode > MIGRATION_MODE_ASYNC) {
                            fprintf(
                                stderr,
                                "Mode %u is not supported for SW migration!\n",
                                parsed_mode);
                            help(argv[0]);
                            return -1;
                        }
                    }
                }
                for (int i = 0; i < hw_dsts_count && !value_in_range; i++) {
                    if (hw_dsts[i].id == parsed_dst) {
                        value_in_range = true;
                        tmp_migration_engine = MIGRATION_ENGINE_LOCUSTA;
                        parsed_mode = 0;
                    }
                }
                if (!value_in_range) {
                    fprintf(stderr,
                            "%d is neither the dummy destination, nor "
                            "any of the SW of HW destiantions!\n",
                            parsed_dst);
                    help(argv[0]);
                    return -1;
                }
                num_target_dsts++;
                if (target_dsts == NULL) {
                    target_dsts = malloc(sizeof(union migration_signal_value));
                    if (target_dsts == NULL) {
                        fprintf(stderr,
                                "Cannot allocate memory for signal list\n");
                        return -1;
                    }

                } else {
                    union migration_signal_value *new_target_dsts =
                        reallocarray(target_dsts, num_target_dsts,
                                     sizeof(union migration_signal_value));
                    if (new_target_dsts == NULL) {
                        fprintf(stderr,
                                "Cannot reallocate memory for signal list\n");
                        free(target_dsts);
                        return -1;
                    }
                    target_dsts = new_target_dsts;
                }
                target_dsts[num_target_dsts - 1].payload.dst_id = parsed_dst;
                target_dsts[num_target_dsts - 1].payload.engine =
                    tmp_migration_engine;
                target_dsts[num_target_dsts - 1].payload.mode = parsed_mode;
                tmp_value = strtok_r(NULL, ",;",&saveptr);
            }
            break;
        case 'p':
        case 'd':
            // common operations to convert the delay or period from a decimal
            // number to itimerspec values
            time_spec = strtod(optarg, NULL);
            if (errno != 0) {
                perror("Error during period or deadline parsing");
            }

            seconds = lround(trunc(time_spec));
// fetestexcept skipped. Valid operation as ieee-754 does not enforce its
// implementation.
#if __riscv
#else
            res = fetestexcept(FE_INVALID | FE_DIVBYZERO | FE_OVERFLOW |
                               FE_UNDERFLOW);
#endif
            if (res != 0) {
                perror("Error during conversion in seconds");
            }
            nanoseconds = lround((time_spec - trunc(time_spec)) * 1000000000);
// fetestexcept skipped. Valid operation as ieee-754 does not enforce its
// implementation.
#if __riscv
#else
            res = fetestexcept(FE_INVALID | FE_DIVBYZERO | FE_OVERFLOW |
                               FE_UNDERFLOW);
#endif
            if (res != 0) {
                perror("Error during conversion in nanoseconds");
            }
            switch (opt) {
            case 'p':
                period.tv_sec = seconds;
                period.tv_nsec = nanoseconds;
                break;
            case 'd':
                initial_delay.tv_sec = seconds;
                initial_delay.tv_nsec = nanoseconds;
                break;
            }
            break;
        case 't':
            target = strtoul(optarg, NULL, 10);
            break;
        }
    } while (opt != -1);
    if (num_target_dsts == 0 ||
        (target == 0 && wait_for_signal_from_bmark == false)) {
        fprintf(stderr, "You need both signal and target or -w\n");
        help(argv[0]);
        free(target_dsts);
        return -1;
    }
    if (num_target_dsts > 1 && (period.tv_sec <= 0 && period.tv_nsec <= 0)) {
        fprintf(stderr, "You need to have a period to send multiple signals\n");
        help(argv[0]);
        free(target_dsts);
        return -1;
    }
    res = sigaddset(&mask, RESTART_SIGNAL);
    if (res < 0) {
        fprintf(stderr, "Cannot add RESTART_SIGNAL (%d) to mask\n",
                RESTART_SIGNAL);
        free(target_dsts);
        return -1;
    }
    res = sigaddset(&mask, SIGINT);
    if (res < 0) {
        fprintf(stderr, "Cannot add SIGINT to mask\n");
        free(target_dsts);
        return -1;
    }
    res = sigprocmask(SIG_BLOCK, &mask, NULL);
    if (res < 0) {
        fprintf(stderr, "Cannot block SIGINT and RESTART_SIGNAL mask\n");
        free(target_dsts);
        return -1;
    }
    memset(&event, 0, sizeof(event));
    // the timer will generate a signal
    event.sigev_notify = SIGEV_SIGNAL;
    // the signal generated by the timer
    event.sigev_signo = RESTART_SIGNAL;
    // creation of the timer
    res = timer_create(CLOCK_REALTIME, &event, &period_timer);
    if (res != 0) {
        perror("Error during HR timer creation");
        free(target_dsts);
        return res;
    }
    FILE *file = fopen(output_filename, "w");
    if (file == NULL) {
        perror("Cannot open output file");
        timer_delete(period_timer);
        return -1;
    }
    if (wait_for_signal_from_bmark) {
        FILE *pid_dump = fopen("/tmp/periodic_migration", "w+");
        if (pid_dump == NULL) {
            perror("Cannot create /tmp/periodic_migration");
            return -1;
        }
        fprintf(pid_dump, "%d", getpid());
        fclose(pid_dump);
        if (verbose > 0) {
            printf("Waiting for benchmark signal (%d), own pid: %d\n",
                   RESTART_SIGNAL, getpid());
        }
        sigwait(&mask, &recv_sig);
        if (recv_sig != RESTART_SIGNAL) {
            fprintf(stderr, "Wrong signal received! expecing %d, got %d\n",
                    RESTART_SIGNAL, recv_sig);
            return -1;
        } else {
            if (verbose > 0) {
                printf("Restarted periodic migration!\n");
            }
        }
        if (target == 0) {
            FILE *bmark_pid_file = fopen("/tmp/bmark_to_migrate", "r");
            if (bmark_pid_file == NULL) {
                perror("No target pid and cannot open /tmp/bmark_to_migrate");
                return -1;
            }
            fscanf(bmark_pid_file, "%d", &target);
            fclose(bmark_pid_file);
        }
    }
    // setting when the timer must be fired, using the provided deadline
    // parameters
    timer_spec.it_interval = period;
    timer_spec.it_value = initial_delay;
    if (verbose > 0) {
        printf("period s %ld period ns %ld\n", period.tv_sec, period.tv_nsec);
        printf("initial_delay s %ld initial_delay ns %ld\n",
               initial_delay.tv_sec, initial_delay.tv_nsec);
        printf("Migrations targets: %d\n", num_target_dsts);
        for (int i = 0; i < num_target_dsts; i++) {
            printf("dst id: %hhu, engine %hhu, mode %hhu\n",
                   target_dsts[i].payload.dst_id, target_dsts[i].payload.engine,
                   target_dsts[i].payload.mode);
        }
    }
    res = timer_settime(period_timer, 0, &timer_spec, NULL);
    if (res < 0) {
        perror("Error during timer setup");
        timer_delete(period_timer);
        fclose(file);
        free(target_dsts);
        return res;
    }
    if (verbose > 0) {
        printf("Delay %lds and %ldns and target %d period %lds and %ldns\n",
               initial_delay.tv_sec, initial_delay.tv_nsec, target,
               period.tv_sec, period.tv_nsec);
        printf("Migration targets");
        for (int i = 0; i < num_target_dsts; i++) {
            printf("dst_id:%hhu, mode:%hhu, engine:%hhu",
                   target_dsts[i].payload.dst_id, target_dsts[i].payload.mode,
                   target_dsts[i].payload.engine);
        }
        printf("\n");
    }
    do {
        if (initial_delay.tv_sec > 0 || initial_delay.tv_nsec > 0) {
            res = sigwait(&mask, &recv_sig);
            if (res > 0) {
                perror("cannot wait for timer");
                fclose(file);
                timer_delete(period_timer);
                free(target_dsts);
                return -1;
            }
        }
        if (recv_sig == RESTART_SIGNAL) {
            long double timestamp =
                (time_monotonic) ? get_timestamp() : get_time();
            fprintf(file, "%Lf\n", timestamp);
            res =
                sigqueue(target, MIGRATION_SIGNAL,
                         (union sigval)target_dsts[period_id % num_target_dsts]
                             .sival_ptr);
            if (res < 0) {
                perror(
                    "Cannot send migration signal to target process, exiting");
                fprintf(stderr, "Period id %d\n", period_id);
                return 0;
            }
            if (verbose > 0) {
                printf("period id  %d timestamp %LF signal migration to %hhu "
                       "with engine %hhu "
                       "and mode %hhu on %d. Next period in %lds and "
                       "%ldns\n",
                       period_id, timestamp,
                       target_dsts[period_id % num_target_dsts].payload.dst_id,
                       target_dsts[period_id % num_target_dsts].payload.engine,
                       target_dsts[period_id % num_target_dsts].payload.mode,
                       target, period.tv_sec, period.tv_nsec);
            }
        }
        period_id++;
    } while (recv_sig == RESTART_SIGNAL &&
             (period.tv_sec > 0 || period.tv_nsec > 0));
    timer_delete(period_timer);
    fflush(file);
    fclose(file);
    free(target_dsts);
    unlink("/tmp/periodic_migration");
    return 0;
}
