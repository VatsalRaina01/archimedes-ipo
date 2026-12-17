"""Local model selects only precomputed statements. No document content or prompts from users."""

import json
from http.client import HTTPConnection


def local_rank(model, candidates):
    # Disjoint options prevent a model from repeating the same metric across topics.
    groups = []
    used = set()
    for terms in (
        ("market cap", "enterprise value", "p/e"),
        ("offer", "ofs", "one lot"),
        ("pat margin", "revenue growth", "ebitda margin"),
        ("concentration", "allotment", "headroom", "stop loss"),
    ):
        options = [
            i
            for i, item in enumerate(candidates)
            if i not in used
            and any(term in item.split(" is ")[0].lower() for term in terms)
        ][:4]
        if options:
            groups.append(options)
            used.update(options)
    other = [i for i in range(len(candidates)) if i not in used]
    while len(groups) < 4 and other:
        groups.append(other[:4])
        other = other[4:]
    count = len(groups)
    schema = {
        "type": "object",
        "properties": {
            f"pick{i}": {"type": "integer", "enum": ids} for i, ids in enumerate(groups)
        },
        "required": [f"pick{i}" for i in range(count)],
        "additionalProperties": False,
    }
    options_text = "\n".join(
        f"pick{j} "
        + " | ".join(f"{i} {candidates[i].split(' (calculated from')[0]}" for i in ids)
        for j, ids in enumerate(groups)
    )
    payload = {
        "model": model,
        "stream": False,
        "format": schema,
        "keep_alive": 0,
        "options": {"temperature": 0, "num_ctx": 2048, "num_predict": 180},
        "prompt": "Choose "
        + str(count)
        + " different metric IDs for an IPO investment committee. Prioritize valuation, offer size, margin and concentration. Return JSON only.\n"
        + options_text,
    }
    client = HTTPConnection("127.0.0.1", 11434, timeout=90)
    try:
        client.request(
            "POST",
            "/api/generate",
            body=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        reply = client.getresponse()
        if reply.status != 200:
            raise ValueError("Local model unavailable")
        body = json.loads(reply.read(65536))
        if body.get("done") is not True or body.get("done_reason") == "length":
            raise ValueError("Incomplete response")
        picks = json.loads(body["response"])
        if set(picks) != set(schema["required"]) or any(
            picks[k] not in schema["properties"][k]["enum"] for k in picks
        ):
            raise ValueError("Invalid rank response")
        return [picks[k] for k in schema["required"]]
    finally:
        client.close()


def validate_selection(indices, size):
    if (
        not isinstance(indices, list)
        or not 1 <= len(indices) <= 4
        or any(type(i) != int or not 0 <= i < size for i in indices)
        or len(set(indices)) != len(indices)
    ):
        raise ValueError("Invalid selection")
    return indices
