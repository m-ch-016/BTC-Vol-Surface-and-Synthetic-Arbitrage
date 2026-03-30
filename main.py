import json
from datetime import datetime, timezone
from itertools import islice


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _extract_book_levels(levels, depth=3):
    parsed = []
    for i in range(depth):
        if i < len(levels) and isinstance(levels[i], (list, tuple)):
            px = _to_float(levels[i][0]) if len(levels[i]) > 0 else None
            sz = _to_float(levels[i][1]) if len(levels[i]) > 1 else None
            parsed.append((px, sz))
        else:
            parsed.append((None, None))
    return parsed


def iter_futures_records(filepath):
    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue

            msg = json.loads(line)
            channel = msg.get("arg", {}).get("channel")

            for item in msg.get("data", []):
                inst_id = item.get("instId")
                ts_ms = _to_int(item.get("ts"))
                if inst_id is None or ts_ms is None:
                    continue

                yield {
                    "source": "futures",
                    "channel": channel,
                    "instId": inst_id,
                    "ts_ms": ts_ms,
                    "ts": datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc),
                    "last": _to_float(item.get("last")),
                    "bidPx": _to_float(item.get("bidPx")),
                    "askPx": _to_float(item.get("askPx")),
                }


def iter_options_records(filepath):
    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue

            msg = json.loads(line)
            channel = msg.get("arg", {}).get("channel")

            for item in msg.get("data", []):
                inst_id = item.get("instId")
                if inst_id is None or not inst_id.startswith("BTC-USD"):
                    continue

                ts_ms = _to_int(item.get("ts"))
                if ts_ms is None:
                    continue

                bids = _extract_book_levels(item.get("bids", []), depth=3)
                asks = _extract_book_levels(item.get("asks", []), depth=3)

                yield {
                    "source": "options",
                    "channel": channel,
                    "instId": inst_id,
                    "ts_ms": ts_ms,
                    "ts": datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc),
                    "bids": bids,
                    "asks": asks,
                }


if __name__ == "__main__":
    futures_file = "data/okex_futures_20250813"
    options_file = "data/okex_options_20250813"

    for rec in islice(iter_futures_records(futures_file), 3):
        print(rec)

    for rec in islice(iter_options_records(options_file), 3):
        print(rec)
