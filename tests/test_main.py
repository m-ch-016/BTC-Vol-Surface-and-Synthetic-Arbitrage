from datetime import datetime, timezone
import math
import json
import os
import sys
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from main import (
    next_or_none,
    choose_earlier_record,
    update_futures_state,
    update_options_state,
    run_chronological_merge,
    align_next_display_ts,
    is_display_time,
    select_underlying_for_option,
    parse_option_inst_id,
    parse_future_inst_id,
    black76_price,
    implied_vol_black,
    run_iv_engine,
    compute_iv_snapshot,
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


def test_align_next_display_ts_before_window_starts():
    dt_in = datetime(2025, 8, 12, 8, 58, 0, tzinfo=timezone.utc)
    aligned_ms = align_next_display_ts(int(dt_in.timestamp() * 1000), 5, "09:00")
    dt_out = datetime.fromtimestamp(aligned_ms / 1000, tz=timezone.utc)
    assert dt_out == datetime(2025, 8, 12, 9, 0, 0, tzinfo=timezone.utc)


def test_is_display_time_without_next_display_uses_interval_logic():
    ts_0900 = int(datetime(2025, 8, 12, 9, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
    ts_0902 = int(datetime(2025, 8, 12, 9, 2, 0, tzinfo=timezone.utc).timestamp() * 1000)
    ts_0905 = int(datetime(2025, 8, 12, 9, 5, 0, tzinfo=timezone.utc).timestamp() * 1000)
    assert is_display_time(ts_0900, None, "09:00", "09:20", 5) is True
    assert is_display_time(ts_0902, None, "09:00", "09:20", 5) is False
    assert is_display_time(ts_0905, None, "09:00", "09:20", 5) is True

def test_select_underlying_for_option():
    futures_state = {
        "BTC-USD-250926": (111, 12345.6),
        "BTC-USD-250815": (110, 12000.0),
    }
    selected = select_underlying_for_option("BTC-USD-250926-120000-C", futures_state)
    assert selected == ("BTC-USD-250926", 111, 12345.6)


def test_select_underlying_for_option_ignores_wrong_base_asset():
    futures_state = {
        "ETH-USDT-250926": (200, 4500.0),
        "BTC-USD-250926": (100, 120000.0),
    }
    selected = select_underlying_for_option("BTC-USD-250926-120000-C", futures_state)
    assert selected == ("BTC-USD-250926", 100, 120000.0)


def test_select_underlying_for_option_returns_none_when_no_matching_expiry():
    futures_state = {"BTC-USD-250815": (110, 12000.0)}
    selected = select_underlying_for_option("BTC-USD-250926-120000-C", futures_state)
    assert selected is None


def test_parse_option_and_future_inst_id_valid():
    opt = parse_option_inst_id("BTC-USD-250926-120000-C")
    fut = parse_future_inst_id("BTC-USD-250926")
    assert opt["base"] == "BTC"
    assert opt["quote"] == "USD"
    assert opt["strike"] == 120000.0
    assert opt["option"] == "C"
    assert fut["base"] == "BTC"
    assert fut["quote"] == "USD"
    assert fut["expiry"] == opt["expiry"]


def test_parse_option_inst_id_invalid_raises():
    with pytest.raises(ValueError):
        parse_option_inst_id("BTC-USD-250926-120000")


def test_black76_price_and_implied_vol_round_trip_call():
    F = 120000.0
    K = 120000.0
    T = 30 / 365.25
    sigma_true = 0.55
    price = black76_price(F, K, T, sigma_true, "C", r=0.0)
    sigma_est = implied_vol_black(price, F, K, T, "C", r=0.0)
    assert sigma_est is not None
    assert math.isclose(sigma_est, sigma_true, rel_tol=0, abs_tol=1e-4)


def test_implied_vol_returns_none_for_price_below_intrinsic():
    F = 120000.0
    K = 100000.0
    T = 20 / 365.25
    bad_price = 1.0  # far below discounted intrinsic for an ITM call
    sigma = implied_vol_black(bad_price, F, K, T, "C", r=0.0)
    assert sigma is None


def test_black76_price_rejects_invalid_option_type():
    with pytest.raises(ValueError):
        black76_price(120000.0, 120000.0, 0.1, 0.5, "X", r=0.0)

def test_run_chronological_merge_smoke(tmp_path):
    futures_file = tmp_path / "futures.jsonl"
    options_file = tmp_path / "options.jsonl"

    futures_msg = {
        "arg": {"channel": "tickers"},
        "data": [
            {"instId": "BTC-USD-250926", "ts": "1000", "last": "120000"},
        ],
    }
    options_msg = {
        "arg": {"channel": "books5"},
        "data": [
            {
                "instId": "BTC-USD-250926-120000-C",
                "ts": "1001",
                "bids": [["0.01", "10"], ["0.009", "20"], ["0.008", "30"]],
                "asks": [["0.011", "11"], ["0.012", "21"], ["0.013", "31"]],
            }
        ],
    }

    futures_file.write_text(json.dumps(futures_msg) + "\n", encoding="utf-8")
    options_file.write_text(json.dumps(options_msg) + "\n", encoding="utf-8")

    f_state, o_state, prev_ts = run_chronological_merge(str(futures_file), str(options_file))
    assert isinstance(f_state, dict) and len(f_state) > 0
    assert isinstance(o_state, dict) and len(o_state) > 0
    assert prev_ts == 1001


def test_run_iv_engine_smoke(tmp_path):
    futures_file = tmp_path / "futures_iv.jsonl"
    options_file = tmp_path / "options_iv.jsonl"

    t0 = int(datetime(2025, 8, 12, 9, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
    t1 = int(datetime(2025, 8, 12, 9, 5, 0, tzinfo=timezone.utc).timestamp() * 1000)

    futures_msgs = [
        {
            "arg": {"channel": "tickers"},
            "data": [{"instId": "BTC-USD-250926", "ts": str(t0), "last": "120000"}],
        },
        {
            "arg": {"channel": "tickers"},
            "data": [{"instId": "BTC-USD-250926", "ts": str(t1), "last": "120500"}],
        },
    ]
    options_msgs = [
        {
            "arg": {"channel": "books5"},
            "data": [
                {
                    "instId": "BTC-USD-250926-120000-C",
                    "ts": str(t0),
                    "bids": [["0.01", "10"], ["0.009", "20"], ["0.008", "30"]],
                    "asks": [["0.011", "11"], ["0.012", "21"], ["0.013", "31"]],
                }
            ],
        },
        {
            "arg": {"channel": "books5"},
            "data": [
                {
                    "instId": "BTC-USD-250926-120000-C",
                    "ts": str(t1),
                    "bids": [["0.012", "10"], ["0.011", "20"], ["0.010", "30"]],
                    "asks": [["0.013", "11"], ["0.014", "21"], ["0.015", "31"]],
                }
            ],
        },
    ]

    futures_file.write_text("".join(json.dumps(m) + "\n" for m in futures_msgs), encoding="utf-8")
    options_file.write_text("".join(json.dumps(m) + "\n" for m in options_msgs), encoding="utf-8")

    f_state, o_state, prev_ts, stats = run_iv_engine(
        str(futures_file),
        str(options_file),
        start_hhmm="09:00",
        end_hhmm="09:20",
        interval_minutes=5,
        r=0.0,
    )

    assert isinstance(f_state, dict) and len(f_state) > 0
    assert isinstance(o_state, dict) and len(o_state) > 0
    assert prev_ts == t1
    assert stats["processed_records"] == 4
    assert stats["display_count"] >= 1


def test_compute_iv_snapshot_converts_btc_option_price_units():
    # option mid raw=0.011 BTC -> model price ~= 1320 USD when F=120000
    options_state = {
        "BTC-USD-250926-120000-C": (
            1000,  # ts_ms
            0.010, 10.0, 0.009, 5.0, 0.008, 3.0,  # bids
            0.012, 11.0, 0.013, 6.0, 0.014, 4.0,  # asks
        )
    }
    futures_state = {"BTC-USD-250926": (1000, 120000.0)}
    now_ts_ms = int(datetime(2025, 8, 12, 16, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)

    rows = compute_iv_snapshot(options_state, futures_state, now_ts_ms, r=0.0)
    assert len(rows) == 1
    row = rows[0]
    assert math.isclose(row["market_price_raw"], 0.011, rel_tol=0, abs_tol=1e-12)
    assert math.isclose(row["market_price"], 1320.0, rel_tol=0, abs_tol=1e-9)
