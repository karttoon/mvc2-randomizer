#!/usr/bin/env python3
"""Live test for the Steam corner gate (CPU op 0x7A = IF_CORNER).

    py tools/corner_gate_test.py            # apply (if needed), then print the call/true counters every 5 s

Run with Steam MvC2 open (any menu). Play or watch Arcade fights: 'calls' rises whenever a CPU
script reaches a corner-only combo's gate, 'true' when the opponent was against a wall at that
moment. Ctrl+C to quit (the patch stays until the game closes - the app's companion reuses it).
"""
import os, struct, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mvc2_data import arcade_companion as c

pid = c.pid_of(c.EXE)
if not pid:
    sys.exit("game not running")
g = c.Game(pid)
cave = c.corner_gate(g, print)
if not cave:
    sys.exit(1)
slot = g.base + c.RVA_CMD_START_JMP + 0x7A * 8
print("slot 0x7A = %#x, cave %#x" % (g.q(slot), cave))
last = None
while g.alive():
    n = struct.unpack("<2I", g.read(cave + c.CORNER_STATS, 8))
    if n != last:
        print(time.strftime("%H:%M:%S"), "calls %d  true %d" % n, flush=True)
        last = n
    time.sleep(5)
print("game closed")
