"""Compare factor exposures of same-day selections without reranking them."""

from collections import defaultdict
from datetime import timezone
from math import isfinite

from src.core.trading_calendar import get_market_now
from src.services.screening.normalize import normalize_code


def _weights(run):
    weights = run.get("effective_factor_weights") or {}
    valid = {key: value for key, value in weights.items()
             if isinstance(value, (int, float)) and isfinite(value) and value > 0}
    return {key: value / sum(valid.values()) for key, value in valid.items()}


def add_resonance(current, db):
    """Average the distance of matching pairs over all available pairs."""
    midnight = get_market_now("cn").replace(hour=0, minute=0, second=0, microsecond=0)
    since = midnight.astimezone(timezone.utc).replace(tzinfo=None)
    runs = {r["strategy"]: r["result"] for r in db.latest_cn_screenings_since(since)
            if isinstance(r.get("result"), dict)}
    runs[current["strategy"]] = current
    if len(runs) < 2:
        return
    weights = {key: _weights(run) for key, run in runs.items()}
    support = defaultdict(list)
    for key, run in runs.items():
        for item in run.get("candidates") or []:
            if isinstance(item, dict) and item.get("code"):
                code = normalize_code(item["code"])
                if code and key not in support[code]:
                    support[code].append(key)
    for item in current["candidates"]:
        matches = support[normalize_code(item["code"])]
        if not matches:
            continue
        # Total variation distance is zero for identical normalized factor weights.
        # Missing weights supply no evidence of independence.
        strength = 0.0
        for i, key in enumerate(matches):
            for other in matches[:i]:
                left, right = weights[key], weights[other]
                if left and right:
                    strength += 1 - sum(min(v, right.get(k, 0)) for k, v in left.items())
        pairs = len(runs) * (len(runs) - 1) / 2
        item["resonance"] = {
            "score": round(100 * max(0, strength) / pairs, 1),
            "strategies": sorted(matches), "total": len(runs),
        }
