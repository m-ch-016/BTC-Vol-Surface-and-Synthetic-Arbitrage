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

def next_or_none(stream):
    try:
        record_dict = next(stream)
    except StopIteration:
        return None
    
    return record_dict

def choose_earlier_record(next_future, next_option):
    if not next_future and not next_option:
        return None
    elif not next_future:
        return ('options', next_option)
    elif not next_option:
        return ('futures', next_future)
    else:
        future_ts_ms = next_future['ts_ms']
        options_ts_ms = next_option['ts_ms']

        if future_ts_ms <= options_ts_ms:
            return ('futures', next_future)
        else:
            return ('options', next_option)

def update_futures_state(record, futures_state):
    if record['channel'] != 'tickers':
        return False
    
    instId = record['instId']
    ts_ms = record['ts_ms']
    last = record['last']

    futures_state[instId] = (ts_ms, last)
    return True


def update_options_state(record, options_state):
    if record['channel'] != 'books' and record['channel'] != 'books5':
        return False
    
    instId = record['instId']
    ts_ms = record['ts_ms']

    bids = record.get('bids', [])
    asks = record.get('asks', [])

    bids = (bids + [(None, None)] * 3)[:3]
    asks = (asks + [(None, None)] * 3)[:3]

    options_state[instId] = (
        ts_ms,
        bids[0][0], bids[0][1],
        bids[1][0], bids[1][1],
        bids[2][0], bids[2][1],
        asks[0][0], asks[0][1],
        asks[1][0], asks[1][1],
        asks[2][0], asks[2][1],
    )

    return True

def run_chronological_merge(futures_file, options_file):
    futures_stream = iter_futures_records(futures_file)
    options_stream = iter_options_records(options_file)

    futures_state = {}
    options_state = {}
    prev_processed_ts = None

    next_future = next_or_none(futures_stream)
    next_option = next_or_none(options_stream)

    while next_future or next_option:
        chosen = choose_earlier_record(next_future, next_option)

        if chosen is None:
            break

        stream_name, record = chosen

        if stream_name == 'futures':
            update_futures_state(record, futures_state)
            prev_processed_ts = record['ts_ms']
            next_future = next_or_none(futures_stream)
        else:
            update_options_state(record, options_state)
            prev_processed_ts = record['ts_ms']
            next_option = next_or_none(options_stream)

    return futures_state, options_state, prev_processed_ts


if __name__ == "__main__":
    futures_file = "data/okex_futures_20250813"
    options_file = "data/okex_options_20250813"

    for rec in islice(iter_futures_records(futures_file), 3):
        print(rec)
    print()
    for rec in islice(iter_options_records(options_file), 3):
        print(rec)

    print("\nRunning quick assertions...")

    tiny = iter([{"x": 1}, {"x": 2}])
    assert next_or_none(tiny) == {"x": 1}
    assert next_or_none(tiny) == {"x": 2}
    assert next_or_none(tiny) is None

    f1 = {"source": "futures", "ts_ms": 100}
    o1 = {"source": "options", "ts_ms": 200}
    assert choose_earlier_record(f1, None)[0] == "futures"
    assert choose_earlier_record(None, o1)[0] == "options"
    assert choose_earlier_record(f1, o1)[0] == "futures"

    f2 = {"source": "futures", "ts_ms": 300}
    o2 = {"source": "options", "ts_ms": 150}
    assert choose_earlier_record(f2, o2)[0] == "options"

    f3 = {"source": "futures", "ts_ms": 500}
    o3 = {"source": "options", "ts_ms": 500}
    src, rec = choose_earlier_record(f3, o3)
    assert src == "futures" and rec is f3

    futures_state = {}
    good_fut = {"channel": "tickers", "instId": "BTC-USD-250926", "ts_ms": 111, "last": 12345.6}
    bad_fut = {"channel": "trades", "instId": "BTC-USD-250926", "ts_ms": 112, "last": 12346.0}

    assert update_futures_state(good_fut, futures_state) is True
    assert futures_state["BTC-USD-250926"] == (111, 12345.6)

    before = dict(futures_state)
    assert update_futures_state(bad_fut, futures_state) is False
    assert futures_state == before

    options_state = {}
    good_opt = {
        "channel": "books5",
        "instId": "BTC-USD-250813-120500-C",
        "ts_ms": 222,
        "bids": [(0.10, 1.0), (0.09, 2.0), (0.08, 3.0)],
        "asks": [(0.11, 1.5), (0.12, 2.5), (0.13, 3.5)],
    }
    bad_opt = {
        "channel": "trades",
        "instId": "BTC-USD-250813-120500-C",
        "ts_ms": 223,
        "bids": [],
        "asks": [],
    }

    assert update_options_state(good_opt, options_state) is True
    assert "BTC-USD-250813-120500-C" in options_state
    tup = options_state["BTC-USD-250813-120500-C"]
    assert tup[0] == 222
    assert len(tup) == 13

    before = dict(options_state)
    assert update_options_state(bad_opt, options_state) is False
    assert options_state == before

    futures_file = "data/okex_futures_20250813"
    options_file = "data/okex_options_20250813"
    f_state, o_state, prev_ts = run_chronological_merge(futures_file, options_file)

    assert isinstance(f_state, dict) and len(f_state) > 0
    assert isinstance(o_state, dict) and len(o_state) > 0
    assert prev_ts is not None

    print("All assertions passed.")

