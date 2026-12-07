# Linux build of the original sample.
CC ?= cc
CFLAGS ?= -O2 -Wall
LDLIBS = -lpthread -lrt

sensor_monitor: sensor_monitor.c
	$(CC) $(CFLAGS) -o $@ $< $(LDLIBS)

clean:
	rm -f sensor_monitor
