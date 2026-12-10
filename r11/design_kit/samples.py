#!/usr/bin/env python3
"""Sample concepts of the coming days with the v2 design DNA, for review before they go live: the brief
and the image with the same checks as the content job (content_agent.make_image). Posts nothing and
writes nothing in the repo except the output folder; the schedule and the concept log are only read.

    python r11/design_kit/samples.py --count 3 --out drawing-out
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import content_agent as ca  # noqa: E402


def next_new_day(root: Path) -> date:
    """The first day after the last concept already made: the day the content job does next."""
    kits = [k for k in ca.load(root / ca.LOG, {"concepts": {}})["concepts"] if k.startswith("auto-")]
    last = max((datetime.strptime(k[5:], "%Y%m%d").date() for k in kits), default=None)
    return (last + timedelta(days=1)) if last else datetime.now(ca.IST).date()


def samples(root: Path, studio, out: Path, count: int, start: date | None = None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    start = start or next_new_day(root)
    history = ca.dna_history(root, f"auto-{start:%Y%m%d}")
    report = {}
    for k in range(count):
        day = start + timedelta(days=k)
        dna = ca.dna_for(day, 0, history)
        history.append(dna)
        entry = {"dna": dna}
        try:
            brief = ca.write_brief(studio, dna["room"], dna["label"], dna["style"], dna)
            entry["title"] = brief["title"]
            img, attempts = ca.make_image(studio, dna["room"], dna["style"], brief["scene"], dna["label"], dna)
            entry["attempts"] = attempts
            name = f"sample-{day:%Y%m%d}.jpg"
            img.save(out / name, "JPEG", quality=90)
            entry["image"] = name
        except Exception as e:   # one failed sample must not hide the others
            entry["error"] = f"{type(e).__name__}: {e}"[:300]
        report[str(day)] = entry
    (out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    return report


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=3)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if not 1 <= a.count <= 3:     # the Worker allows 4 images a day and the content job needs its own
        ap.error("--count must be 1 to 3")
    report = samples(HERE.parents[1], ca.Studio(), Path(a.out), a.count)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if all("image" in e for e in report.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
