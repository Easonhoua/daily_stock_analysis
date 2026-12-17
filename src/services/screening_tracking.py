"""Read-only performance of historical CN selections, independent of trade simulation."""

from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from math import isfinite

from src.core.trading_calendar import get_market_now, get_trading_dates
from src.repositories.stock_repo import StockRepository
from src.services.stock_code_utils import resolve_daily_stock_identity


HORIZONS = (1, 3, 5, 10, 20)


def _positive(value):
    return isinstance(value, (float, int)) and isfinite(value) and value > 0


def track_candidates(candidates, created_at: str, repo: StockRepository):
    """Compare the saved quote with subsequent completed exchange sessions."""
    created = datetime.fromisoformat(created_at)
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    start = get_market_now("cn", created).date() + timedelta(days=1)
    now = get_market_now("cn")
    end = min(now.date() - timedelta(days=int(now.time() < time(15))), start + timedelta(days=60))
    if end < start:
        return candidates
    calendar = get_trading_dates("cn", start, end)
    if calendar is None:
        return [{**item, "tracking": [{"status": "calendar_unavailable"}]} for item in candidates]
    dates = list(calendar[:max(HORIZONS)].date)
    identities = [resolve_daily_stock_identity(item.get("code"), market_hint="cn") for item in candidates]
    codes = {code for identity in identities if identity and identity.market == "cn"
             for code in identity.code_candidates}
    prices = defaultdict(dict)
    for row in repo.get_session_prices(list(codes), dates):
        prices[row.code][row.date] = row

    tracked = []
    for item, identity in zip(candidates, identities):
        price = item.get("price")
        if not identity or identity.market != "cn" or not _positive(price):
            tracked.append(item)
            continue
        # Do not splice two differently adjusted symbol histories together.
        bars = max((prices[code] for code in identity.code_candidates), key=len, default={})
        windows = []
        for days in HORIZONS:
            window = {"days": days, "status": "pending"}
            if days <= len(dates):
                rows = [bars.get(day) for day in dates[:days]]
                window.update(status="missing", date=dates[days - 1].isoformat())
                if all(row and _positive(row.close) for row in rows):
                    window.update(status="completed", return_pct=round((rows[-1].close / price - 1) * 100, 2))
                    if all(_positive(row.high) and _positive(row.low) for row in rows):
                        window.update(
                            max_gain_pct=round((max(row.high for row in rows) / price - 1) * 100, 2),
                            min_return_pct=round((min(row.low for row in rows) / price - 1) * 100, 2),
                        )
            windows.append(window)
        tracked.append({**item, "tracking": windows})
    return tracked
