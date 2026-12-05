##
# dump_timestamp
#
# @file
# @version 0.1

LDFLAGS+= -static
CFLAGS+= -Og -ggdb
.PHONY: all clean
SHELL:= bash
.SHELLFLAGS:= -eu -o pipefail -c
CC ?=gcc
CROSS_COMPILE?=aarch64-linux-gnu-

all: dump_time

dump_time: dump_time.c
	$(CROSS_COMPILE)$(CC) $(CFLAGS) -o $@ $<  $(LDFLAGS)

clean:
	-rm dump_time

# end
