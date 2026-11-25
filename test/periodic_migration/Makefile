##
#
# periodic migration
# @file
# @version 0.1
LDFLAGS+= -lrt -lm -static
CFLAGS+= -Og -ggdb -I../../src/locusta_utils/ -I../../src/rt-bench/generator/include/
.PHONY: all clean
SHELL:= bash
.SHELLFLAGS:= -eu -o pipefail -c
CC ?=gcc
CROSS_COMPILE ?=aarch64-linux-gnu-

all: periodic_migration

periodic_migration: periodic_migration.c scheduling.o
	$(CROSS_COMPILE)$(CC) $(CFLAGS) -o $@ $^ $(LDFLAGS)

scheduling.o: ../../src/rt-bench/generator/src/scheduling.c ../../src/rt-bench/generator/include/scheduling.h
	$(CROSS_COMPILE)$(CC) $(CFLAGS) -c -o $@ $< 

clean:
	-rm periodic_migration *.o
# end
