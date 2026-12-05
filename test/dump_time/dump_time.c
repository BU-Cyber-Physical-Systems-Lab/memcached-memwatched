#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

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
    printf("dump_time [-m] [path to output  file]\n");
    printf("-m: Use clock monotonic instead of gettimeofday\n");
}

int main(int argc, char **argv) {
    bool time_monotonic = false, got_filename = false;
    char *filename = "dumped_timestamp.log";
    long double timestamp;
    int opt;
    do {
        opt = getopt(argc, argv, "-hm");
        switch (opt) {
        case 'h':
            help(argv[0]);
            return -1;
        case 'm':
            time_monotonic = true;
            break;
        case 1:
            if (!got_filename) {
                filename = optarg;
                got_filename = true;
            } else {
                fprintf(stderr, " you already set the output filename to %s!\n", filename);
                help(argv[0]);
            }
            break;
        }
    } while (opt != -1);
    if (time_monotonic) {
        timestamp = get_timestamp();
    } else {
        timestamp = get_time();
    }
    FILE *file = fopen(filename, "w");
    if (file == NULL) {
        perror("Cannot open output file");
        return -1;
    }
    fprintf(file, "%Lf\n", timestamp);
    fflush(file);
    fclose(file);
    return 0;
}
