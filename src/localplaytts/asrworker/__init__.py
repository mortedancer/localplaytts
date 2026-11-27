"""Standalone subprocess workers (run by an external python as a script).

This folder must hold nothing whose name shadows a stdlib module (queue, types, ...):
when a worker runs as a script its folder is sys.path[0] (pc-run-fixes-4).
"""
