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


def report(rows):
    """Sensitivity checks. IDs and independent review must still be verified externally."""
    rows = list(rows)
    total, used, median = compare(rows)
    accepted = [
        r
        for r in rows
        if all(
            r[k].strip().lower() == "yes"
            for k in ("manual_accepted", "assisted_accepted")
        )
    ]
    if not used:
        return "No accepted pairs. The 60% target is unmeasured."
    manual = sum(float(r["manual_seconds"]) for r in accepted)
    assisted = sum(float(r["assisted_seconds"]) for r in accepted)
    analysts = len({r["analyst"].strip().lower() for r in accepted})
    hits = sum(
        float(r["assisted_seconds"]) <= 0.4 * float(r["manual_seconds"])
        for r in accepted
    )
    lines = [
        f"{analysts} analysts across {used}/{total} accepted pairs. {hits} pairs saved at least 60%.",
        f"Pooled time reduction {100 * (1 - assisted / manual):.1f}%.",
    ]
    for mode in ("manual", "assisted"):
        count = sum(r[mode + "_accepted"].strip().lower() == "yes" for r in rows)
        lines.append(f"{mode.title()} drafts accepted {count}/{total}.")
        group = [
            r
            for r in accepted
            if r["task"].strip().lower().endswith("/" + mode + "-first")
        ]
        if group:
            lines.append(
                f"{mode.title()} first, {len(group)} pairs, median {compare(group)[2]:.1f}%."
            )
    lines.append(
        "Descriptive results only. Check reviewer independence and comparable task difficulty separately."
    )
    return "\n".join(lines)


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
            rows = list(reader)
            total, used, median = compare(rows)
        print(report(rows))
        print(f"{used} accepted pairs from {total} trials. {total - used} excluded.")
        print(
            "No comparable times available."
            if median is None
            else f"Median paired time reduction {median:.1f}%"
        )
