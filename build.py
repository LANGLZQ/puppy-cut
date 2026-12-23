#!/usr/bin/env python3
import subprocess, sys
cmd = [sys.executable, "-m", "PyInstaller", "--onefile", "--windowed",
       "--name", "puppy-cut", "--collect-all", "cutcore", "puppy_cut.py"]
print("Running:", " ".join(cmd))
raise SystemExit(subprocess.call(cmd))
