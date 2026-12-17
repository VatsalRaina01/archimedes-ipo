"""Local comparison of independently timed pairs. No sample times are shipped."""

import argparse
import csv
import math
import statistics
from pathlib import Path

HEADER = [
    "pair_id",
    "analyst",
    "reviewer",
    "task",
    "manual_seconds",
    "assisted_seconds",
    "manual_accepted",
    "assisted_accepted",
]


def compare(rows):
    included = []
    ids = set()
    for i, row in enumerate(rows, 2):
        if set(row) != set(HEADER) or not all(
            isinstance(v, str) and v.strip() for v in row.values()
        ):
            raise ValueError(f"Check all columns in row {i}")
        clean = {k: v.strip().casefold() for k, v in row.items()}
        if clean["pair_id"] in ids or clean["analyst"] == clean["reviewer"]:
            raise ValueError(f"Duplicate pair or self-review on row {i}")
        ids.add(clean["pair_id"])
        times = [float(clean[k + "_seconds"]) for k in ("manual", "assisted")]
        flags = [clean[k + "_accepted"] for k in ("manual", "assisted")]
        if not all(math.isfinite(v) and 0 < v <= 86400 for v in times) or set(flags) - {
            "yes",
            "no",
        }:
            raise ValueError(f"Invalid time or review result on row {i}")
        if flags == ["yes", "yes"]:
            included.append(100 * (1 - times[1] / times[0]))
    return len(ids), len(included), statistics.median(included) if included else None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Compare reviewed trials or create a blank log."
    )
    parser.add_argument("file", type=Path)
    parser.add_argument("--blank", action="store_true")
    args = parser.parse_args()
    if args.blank:
        with args.file.open("x", encoding="utf-8-sig", newline="") as out:
            csv.writer(out).writerow(HEADER)
    else:
        with args.file.open(encoding="utf-8-sig", newline="") as src:
            reader = csv.DictReader(src)
            if reader.fieldnames != HEADER:
                parser.error("Use the original template header.")
            total, used, median = compare(reader)
        print(f"{used} accepted pairs from {total} trials. {total - used} excluded.")
        print(
            "No comparable times available."
            if median is None
            else f"Median paired time reduction {median:.1f}%"
        )
