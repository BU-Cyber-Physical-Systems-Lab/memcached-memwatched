##
#
# periodic migration
# @file
# @version 0.1
.PHONY: all clean
SHELL:= bash
.SHELLFLAGS:= -eu -o pipefail -c
CC ?=gcc
CROSS_COMPILE ?=aarch64-linux-gnu-

AT_INTF_SRC_FLDR=../../src/at_intf/
PAGE_MIGRATION_SRC_FLDR=../../src/page_migration/
LOCUSTA_SRC_FLDR=../../src/locusta_utils/
SEGFAULT_SRC_FLDR=../../src/segfault_handler
LOCUSTA_SRC=$(shell find $(LOCUSTA_SRC_FLDR) -iname '*.c' -not -iname '*dlmalloc.c')
AT_INTF_SRC=$(shell find $(AT_INTF_SRC_FLDR) -iname '*.c' -not -iname '*dlmalloc.c')
SEGFAULT_SRC=$(shell find $(SEGFAULT_SRC_FLDR) -iname '*.c' -not -iname '*dlmalloc.c')
LDFLAGS+= -lrt -lm -static -L$(PAGE_MIGRATION_SRC_FLDR)/lib/arm64 -lpage_migration_lib
CFLAGS+= -Og -ggdb -I$(LOCUSTA_SRC_FLDR) -I$(PAGE_MIGRATION_SRC_FLDR)/include -I../../src/rt-bench/generator/include/ -I$(AT_INTF_SRC_FLDR) -I$(SEGFAULT_SRC_FLDR) -rdynamic -ldl -no-pie

all: periodic_migration

periodic_migration: periodic_migration.o scheduling.o $(LOCUSTA_SRC:.c=.o) $(AT_INTF_SRC:.c=.o) $(SEGFAULT_SRC:.c=.o)
	$(CROSS_COMPILE)$(CC) $(CFLAGS) -o $@ $^ $(LDFLAGS)

%.o: %.c
	$(CROSS_COMPILE)$(CC) $(CFLAGS) -c -o $@ $<

%.o: $(AT_INTF_SRC_FLDR)/%.c
	$(CROSS_COMPILE)$(CC) $(CFLAGS) -c -o $@ $<

%.o: $(LOCUSTA_SRC_FLDR)/%.c
	$(CROSS_COMPILE)$(CC) $(CFLAGS) -c -o $@ $<

%.o: $(SEGFAULT_SRC_FLDR)/%.c $(PROJ_ROOT)/options.mk
	$(CROSS_COMPILE)$(CC) $(CFLAGS) -c $< -o $@

%.o: ../../src/rt-bench/generator/src/%.c ../../src/rt-bench/generator/include/scheduling.h
	$(CROSS_COMPILE)$(CC) $(CFLAGS) -c -o $@ $< 

clean:
	-rm periodic_migration *.o
# end
