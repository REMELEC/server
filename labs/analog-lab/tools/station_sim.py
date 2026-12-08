#!/usr/bin/env python3
"""Compatibility entry point for the packaged station simulator."""
import sys

from remelec_lab import station_sim


if __name__ == "__main__":
    station_sim.main()
else:
    sys.modules[__name__] = station_sim
