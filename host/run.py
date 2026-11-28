#!/usr/bin/env python3
"""Wejście hosta: `python3 host/run.py -w <ws> "write a.txt :: alfa; read a.txt"`.

Binarka trust core: `--bin`, `ARNDTAI_BIN` albo `app/target/debug/ardntai`
(w korzeniu repo; zbuduj `cd app && cargo build`).
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ardntai_py.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
