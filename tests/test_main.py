from datetime import datetime, timezone

from main import (
    next_or_none,
    choose_earlier_record,
    update_futures_state,
    update_options_state,
    run_chronological_merge,
    align_next_display_ts,
    is_display_time,
    select_underlying_for_option,
)

def test_next_or_none():
    tiny = iter([{"x": 1}, {"x": 2}])
    assert next_or_none(tiny) == {"x": 1}
    assert next_or_none(tiny) == {"x": 2}
    assert next_or_none(tiny) is None

def test_choose_earlier_record():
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

def test_update_futures_state():
    futures_state = {}
    good_fut = {"channel": "tickers", "instId": "BTC-USD-250926", "ts_ms": 111, "last": 12345.6}
    bad_fut = {"channel": "trades", "instId": "BTC-USD-250926", "ts_ms": 112, "last": 12346.0}

    assert update_futures_state(good_fut, futures_state) is True
    assert futures_state["BTC-USD-250926"] == (111, 12345.6)

    before = dict(futures_state)
    assert update_futures_state(bad_fut, futures_state) is False
    assert futures_state == before

def test_update_options_state():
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
    tup = options_state["BTC-USD-250813-120500-C"]
    assert tup[0] == 222
    assert len(tup) == 13

    before = dict(options_state)
    assert update_options_state(bad_opt, options_state) is False
    assert options_state == before

def test_time_helpers():
    dt_in = datetime(2025, 8, 12, 9, 3, 45, tzinfo=timezone.utc)
    aligned_ms = align_next_display_ts(int(dt_in.timestamp() * 1000), 5, "09:00")
    dt_out = datetime.fromtimestamp(aligned_ms / 1000, tz=timezone.utc)
    assert dt_out == datetime(2025, 8, 12, 9, 5, 0, tzinfo=timezone.utc)

    ts_0900 = int(datetime(2025, 8, 12, 9, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
    ts_0919 = int(datetime(2025, 8, 12, 9, 19, 0, tzinfo=timezone.utc).timestamp() * 1000)
    ts_0920 = int(datetime(2025, 8, 12, 9, 20, 0, tzinfo=timezone.utc).timestamp() * 1000)

    assert is_display_time(ts_0900, ts_0900, "09:00", "09:20", 5) is True
    assert is_display_time(ts_0919, ts_0900, "09:00", "09:20", 5) is True
    assert is_display_time(ts_0920, ts_0900, "09:00", "09:20", 5) is False

def test_select_underlying_for_option():
    futures_state = {
        "BTC-USD-250926": (111, 12345.6),
        "BTC-USD-250815": (110, 12000.0),
    }
    selected = select_underlying_for_option("BTC-USD-250926-120000-C", futures_state)
    assert selected == ("BTC-USD-250926", 111, 12345.6)

def test_run_chronological_merge_smoke():
    f_state, o_state, prev_ts = run_chronological_merge(
        "data/okex_futures_20250813",
        "data/okex_options_20250813",
    )
    assert isinstance(f_state, dict) and len(f_state) > 0
    assert isinstance(o_state, dict) and len(o_state) > 0
    assert prev_ts is not None
