#!/usr/bin/env python3
"""小狗剪辑入口：无参数开 GUI，有参数走 CLI。"""
import sys

from cutcore.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
