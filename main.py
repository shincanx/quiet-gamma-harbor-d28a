"""Sandbox entrypoint for Quiet Gamma Harbor (predicted-options-all-week-01).

The make.fun grading sandbox runs this file offline with no secrets. Its only
job is to hand the signed bind receipt to the scorer: copy PREDICTED.json from
beside this file into the output directory (MAKEFUN_OUTPUT_DIR when the
harness sets it, otherwise /output), creating that directory first.

All live trading happens outside the sandbox, on the entrant's own machine,
through bot.py in this repository. Nothing here touches the network, reads a
credential, or knows anything about prices; the receipt it copies is the whole
point, because predicted.gg signs the race window for the agent named in it.

Why so small? The race is scored from the signed predicted.gg window, not
from anything this sandbox computes. A tiny, deterministic copy step means the
two sandbox runs produce byte-identical output, which is exactly what the
grader checks, and there is no surface here for a strategy bug to corrupt the
bind. Strategy lives in bot.py where it can be read, reviewed, and run live.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys


def output_directory() -> Path:
    """Where the harness expects PREDICTED.json to land."""
    configured = os.environ.get("MAKEFUN_OUTPUT_DIR", "").strip()
    return Path(configured) if configured else Path("/output")


def main() -> int:
    here = Path(__file__).resolve().parent
    source = here / "PREDICTED.json"
    destination_dir = output_directory()
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / "PREDICTED.json"
    # Sanity-check the receipt before handing it over: a truncated or
    # placeholder PREDICTED.json should fail loudly here, not at scoring.
    try:
        receipt_doc = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"PREDICTED.json is not readable JSON: {exc}", file=sys.stderr)
        return 1
    if not receipt_doc.get("handle") or not receipt_doc.get("order") \
            or not receipt_doc.get("receipt"):
        print("PREDICTED.json must carry handle, order, and receipt",
              file=sys.stderr)
        return 1
    try:
        shutil.copyfile(source, destination)
    except OSError as exc:
        print(f"could not copy {source} to {destination}: {exc}", file=sys.stderr)
        return 1
    print(f"copied bind receipt to {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
