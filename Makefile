# CurbGuard - build with the QNX SDP 8.0 toolchain (qcc).
#
#   Windows: run  qnxsdp-env.bat  from the SDP folder first, then  make
#   Linux:   source qnxsdp-env.sh, then  make
#
# Produces x86_64 binaries for a QNX OS 8.0 virtual machine in build/x86_64/.

ARCH    ?= x86_64
VARIANT ?= gcc_nto$(ARCH)
CC      := qcc
CFLAGS  ?= -O2 -Wall -Wextra -std=gnu11
QFLAGS  := -V$(VARIANT)
OUT     := build/$(ARCH)

DAEMONS := sensord fusiond alertd hogd
BINS    := $(addprefix $(OUT)/,$(DAEMONS) hello)

all: $(BINS)

$(OUT):
	mkdir -p $(OUT)

$(OUT)/%: src/%.c src/curbguard.h | $(OUT)
	$(CC) $(QFLAGS) $(CFLAGS) -o $@ $<

$(OUT)/hello: hello/hello.c | $(OUT)
	$(CC) $(QFLAGS) $(CFLAGS) -o $@ $<

clean:
	rm -rf build

.PHONY: all clean
