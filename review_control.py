"""Policy activation and citation precedence, independent of upload order."""

from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def timestamp(value):
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    return (dt if dt.tzinfo else dt.replace(tzinfo=IST)).astimezone(timezone.utc)


def register(s, spec, key, meta):
    version = spec["version"].strip()
    effective = timestamp(meta.get("asof"))
    if effective and effective > datetime.now(timezone.utc):
        raise ValueError("This rule set is not effective yet.")
    if not effective and meta["classification"] != "Synthetic":
        raise ValueError("Date the policy before applying it.")
    if meta["classification"] != "Synthetic" and not meta.get("owner"):
        raise ValueError("Supply the policy owner.")
    known = s.setdefault("policy_history", [])
    if s.get("policy") and not known:
        known.append(s["policy"])
    if any(x["version"] == version for x in known):
        raise ValueError(
            "Policy version already registered. Supply a distinct version."
        )
    candidate = dict(
        spec,
        version=version,
        source=key,
        segment=s["kind"],
        effective=effective.isoformat() if effective else "",
        owner=meta.get("owner", ""),
    )
    known.append(candidate)
    if not s.get("policy"):
        s["policy"] = candidate
    else:
        choices = s.setdefault("policy_choices", [s["policy"]])
        choices.append(candidate)


def select(s, source, reason):
    choices = s.get("policy_choices", [])
    item = next((x for x in choices if x["source"] == source), None)
    if not item or not reason.strip():
        raise ValueError("Select a candidate and document the decision.")
    latest = max(x.get("effective", "") for x in choices)
    if item.get("effective", "") < latest:
        raise ValueError("An older or undated version cannot replace a later policy.")
    s["policy"] = item
    del s["policy_choices"]
    return item


def prefer(s, f):
    key = f["key"]
    docs = {d["hash"]: d["metadata"] for d in s["docs"]}

    def rank(row):
        meta = docs[row["source"]]
        kind = meta.get("source_type")
        if row.get("reviewed"):
            return -1
        if kind == "Anchor filing" and (
            "anchor" in key.lower() or "mutual fund" in key.lower()
        ):
            return 0
        if kind == "Policy" and key in (
            "Policy version",
            "Instrument eligibility",
            "Approval authority",
        ):
            return 0
        return {
            "RHP": 1,
            "Official filing": 2,
            "Anchor filing": 3,
            "Policy": 4,
            "Market snapshot": 5,
        }.get(kind, 6)

    old = s["facts"][key]
    if rank(f) < rank(old):
        f["matches"] = [
            dict(source=old["source"], page=old["page"]),
            *old.get("matches", []),
        ]
        s["facts"][key] = f
    else:
        matches = old.setdefault("matches", [])
        if not any(m["source"] == f["source"] for m in matches):
            matches.append(dict(source=f["source"], page=f["page"]))
