import json
from datetime import datetime, timezone, timedelta
import math
from scipy.stats import norm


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

def is_display_time(current_ts_ms, next_display_ts_ms, start_hhmm, end_hhmm, interval_minutes):
    current_dt = datetime.fromtimestamp(current_ts_ms / 1000, tz=timezone.utc)
    current_hhmm = current_dt.strftime('%H:%M')

    if current_hhmm < start_hhmm or current_hhmm >= end_hhmm:
        return False
    
    if not next_display_ts_ms:
        start_hr, start_min = map(int, start_hhmm.split(':'))
        window_start_dt = current_dt.replace(
            hour = start_hr,
            minute=start_min,
            second=0,
            microsecond=0
        )

        elapsed_mins = int((current_dt - window_start_dt).total_seconds() // 60)

        return (elapsed_mins >= 0 and elapsed_mins % interval_minutes == 0)
    
    return current_ts_ms >= next_display_ts_ms

def align_next_display_ts(current_ts_ms, interval_minutes, start_hhmm):
    current_dt = datetime.fromtimestamp(current_ts_ms / 1000, tz=timezone.utc)
    start_hr, start_min = map(int, start_hhmm.split(':'))
    start_dt = current_dt.replace(
        hour=start_hr,
        minute=start_min,
        second=0,
        microsecond=0
    )

    if current_dt < start_dt:
        return int(start_dt.timestamp() * 1000)
    
    elapsed_seconds = int((current_dt - start_dt).total_seconds())
    interval_seconds = interval_minutes * 60
    remainder = elapsed_seconds % interval_seconds

    if remainder == 0:
        next_dt = current_dt.replace(microsecond=0)
    else:
        rounded_elapsed_seconds = elapsed_seconds + (interval_seconds - remainder)
        next_dt = start_dt + timedelta(seconds=rounded_elapsed_seconds)

    return int(next_dt.timestamp() * 1000)

def parse_future_inst_id(inst_id):
    parts = inst_id.split("-")

    if len(parts) != 3:
        raise ValueError(f"Invalid futures inst_id: {inst_id}")

    base = parts[0]
    quote = parts[1]
    expiry_code = parts[2]

    yy = int(expiry_code[:2])
    mm = int(expiry_code[2:4])
    dd = int(expiry_code[4:6])

    yy = 1900 + yy if yy >= 70 else 2000 + yy
    expiry = datetime(yy, mm, dd, tzinfo=timezone.utc)

    return {
        "inst_id": inst_id,
        "base": base,
        "quote": quote,
        "expiry": expiry,
    }

def parse_option_inst_id(inst_id):
    id_split = inst_id.split('-')
    if len(id_split) != 5:
        raise ValueError(f'Invalid option inst_id: {inst_id}')
    
    base = id_split[0]
    quote = id_split[1]
    
    expiry = id_split[2]
    yy = int(expiry[:2])
    mm = int(expiry[2:4])
    dd = int(expiry[4:])

    yy = 1900 + yy if yy >= 70 else 2000 + yy
    expiry = datetime(yy, mm, dd, tzinfo=timezone.utc)

    strike = float(id_split[3])
    option = id_split[4]

    return {
        'base': base,
        'quote': quote, 
        'expiry': expiry, 
        'strike': strike, 
        'option': option
    }
    
def select_underlying_for_option(option_inst_id, futures_state):
    parse_id = parse_option_inst_id(option_inst_id)
    option_expiry = parse_id['expiry']
    option_base = parse_id['base']

    best_inst_id, best_ts_ms, best_F = None, None, None

    for future_inst_id, future_data in futures_state.items():
        parsed_future = parse_future_inst_id(future_inst_id)
        future_expiry = parsed_future.get("expiry")
        future_base = parsed_future.get("base")

        if future_base != option_base or future_expiry != option_expiry:
            continue

        future_ts_ms, F = future_data

        if future_ts_ms is None or F is None:
            continue

        if best_ts_ms is None or future_ts_ms > best_ts_ms:
            best_inst_id = future_inst_id
            best_ts_ms = future_ts_ms
            best_F = F

    if best_inst_id is None:
        return None

    return (best_inst_id, best_ts_ms, best_F)
        

def black76_price(F, K, T, sigma, option_type, r=0):
    if F is None or F <= 0:
        raise ValueError(f'Invalid F: {F}') 
    
    if K is None or K <= 0:
        raise ValueError(f'Invalid K: {K}')
    
    if T is None or T < 0:
        raise ValueError(f'Invalid T: {T}')
    
    if sigma is None or sigma < 0: 
        raise ValueError(f'Invalid sigma: {sigma}')
    
    if option_type not in 'CP':
        raise ValueError(f'Invalid option type: {option_type}')

    if T == 0 or sigma == 0:
       if option_type == 'C':
           return math.exp(-r*T) * max(F - K, 0)
       else:
           return math.exp(-r*T) * max(K - F, 0)
       

    d1 = (math.log(F / K) + 0.5*(sigma**2)*T) / (sigma * math.sqrt(T))
    d2 = d1 - (sigma * math.sqrt(T))

    if option_type == 'C':
        price = math.exp(-r * T) * (F * norm.cdf(d1) - K * norm.cdf(d2))
    else:
        price = math.exp(-r * T) * (K * norm.cdf(-d2) - F * norm.cdf(-d1))

    return price


def implied_vol_black(market_price, F, K, T, option_type, r=0, tol=1e-6, max_iter=100):
    if market_price < 0 or market_price is None:
        raise ValueError(f'Invalid market price: {market_price}')
    
    if F < 0 or F is None:
        raise ValueError(f'Invalid F: {F}')
    
    if K < 0 or K is None:
        raise ValueError(f'Invalid K: {K}')
    
    if T < 0 or T is None:
        raise ValueError(f'Invalid T: {T}')
    
    if option_type not in 'CP':
        raise ValueError(f'Invalid option type: {option_type}')
    
    if option_type == 'C':
        discounted_intrinsic = math.exp(-r * T) * max(F - K, 0)
    else:
        discounted_intrinsic = math.exp(-r * T) * max(K - F, 0)
    
    if market_price < discounted_intrinsic - tol:
        return None
    
    if T == 0:
        if abs(market_price - discounted_intrinsic) <= tol:
            return 0.0
        
        return None
    
    vol_low = 1e-6
    vol_high = 5

    price_low = black76_price(F, K, T, vol_low, option_type, r)
    price_high = black76_price(F, K, T, vol_high, option_type, r)

    if market_price < price_low - tol or market_price > price_high + tol:
        return None
    
    for _ in range(max_iter):
        vol_mid = 0.5 * (vol_high + vol_low)
        price_mid = black76_price(F, K, T, vol_mid, option_type, r)

        if abs(price_mid - market_price) <= tol:
            return vol_mid
        
        if price_mid < market_price:
            vol_low = vol_mid
        else:
            vol_high = vol_mid

    return 0.5 * (vol_low + vol_high)


def compute_option_market_price(option_state_tuple):
    # tuple layout:
    # (ts_ms, bid1px, bid1sz, bid2px, bid2sz, bid3px, bid3sz,
    #  ask1px, ask1sz, ask2px, ask2sz, ask3px, ask3sz)
    bid1px = option_state_tuple[1]
    ask1px = option_state_tuple[7]

    if bid1px is None or bid1px <= 0:
        return None
    
    if ask1px is None or ask1px <= 0:
        return None
    
    mid = (bid1px + ask1px) / 2

    return mid

def compute_time_to_expiry_years(expiry_dt, now_ts_ms, day_count = 365.25):
    now_dt = datetime.fromtimestamp(now_ts_ms / 1000, tz=timezone.utc)
    difference_seconds = max((expiry_dt - now_dt).total_seconds(), 0.0)
    difference = difference_seconds / (day_count * 24 * 3600)

    return difference

def compute_iv_snapshot(options_state, futures_state, now_ts_ms, r=0):
    snapshot_rows = []

    for option_inst_id, option_data in options_state.items():
        try:
            parsed_option = parse_option_inst_id(option_inst_id)
        except Exception:
            continue

        option_base = parsed_option.get("base")
        option_quote = parsed_option.get("quote")
        expiry = parsed_option.get("expiry")
        K = parsed_option.get("strike")
        option_type = parsed_option.get("option")

        if K is None or option_type is None or expiry is None:
            continue

        underlying = select_underlying_for_option(option_inst_id, futures_state)
        if underlying is None:
            continue

        future_inst_id, future_ts_ms, F = underlying

        if F is None:
            continue

        try:
            market_price_raw = compute_option_market_price(option_data)
        except Exception:
            continue

        if market_price_raw is None:
            continue

        # OKX BTC options premiums are quoted in underlying coin units.
        # Convert to USD-like model units so (price, F, K) are consistent.
        if option_base == "BTC" and option_quote == "USD":
            market_price = market_price_raw * F
        else:
            market_price = market_price_raw

        try:
            T = compute_time_to_expiry_years(expiry, now_ts_ms)
        except Exception:
            continue

        if T is None or T <= 0:
            continue

        try:
            iv = implied_vol_black(market_price, F, K, T, option_type, r=r)
        except Exception:
            iv = None

        row = {
            "ts_ms": now_ts_ms,
            "option_inst_id": option_inst_id,
            "future_inst_id": future_inst_id,
            "option_ts_ms": option_data[0],
            "future_ts_ms": future_ts_ms,
            "expiry": expiry,
            "K": K,
            "option_type": option_type,
            "F": F,
            "T": T,
            "market_price_raw": market_price_raw,
            "market_price": market_price,
            "iv": iv,
        }

        snapshot_rows.append(row)

    return snapshot_rows

def format_iv_output(snapshot_rows, now_ts_ms, limit=20):
    if len(snapshot_rows) == 0:
        print('No valid IVs')
        return
    
    snapshot_rows = sorted(snapshot_rows, key = lambda row: (row['expiry'], row['K'], row['option_type']))
    display_rows = snapshot_rows[:limit]

    now_dt = datetime.fromtimestamp(now_ts_ms / 1000, tz=timezone.utc)
    print(f"IV snapshot at {now_dt.isoformat()} UTC")
    print(
        f"{'option_inst_id':<25} {'future_inst_id':<18} {'type':<4} "
        f"{'K':>10} {'F':>10} {'T':>10} {'price':>10} {'iv':>10}"
    )
    print("-" * 105)

    for row in display_rows:
        option_inst_id = row.get("option_inst_id", "")
        future_inst_id = row.get("future_inst_id", "")
        option_type = row.get("option_type", "")
        K = row.get("K")
        F = row.get("F")
        T = row.get("T")
        market_price = row.get("market_price")
        iv = row.get("iv")

        K_str = f"{K:.2f}" if K is not None else ""
        F_str = f"{F:.2f}" if F is not None else ""
        T_str = f"{T:.6f}" if T is not None else ""
        price_str = f"{market_price:.4f}" if market_price is not None else ""
        iv_str = f"{iv:.4f}" if iv is not None else "None"

        print(
            f"{option_inst_id:<25} {future_inst_id:<18} {option_type:<4} "
            f"{K_str:>10} {F_str:>10} {T_str:>10} {price_str:>10} {iv_str:>10}"
        )

    print()
    print(f'Showing {len(display_rows)} of {len(snapshot_rows)}')


def run_iv_engine(futures_file, options_file, start_hhmm='09:00', end_hhmm='09:20', interval_minutes=5, r=0.0):
    futures_stream = iter_futures_records(futures_file)
    options_stream = iter_options_records(options_file)

    futures_state = {}
    options_state = {}
    prev_processed_ts = None
    processed_records = 0
    display_count = 0
    next_display_ts_ms = None

    next_future = next_or_none(futures_stream)
    next_option = next_or_none(options_stream)

    while next_future or next_option:
        chosen = choose_earlier_record(next_future, next_option)
        if chosen is None:
            break

        stream_name, record = chosen
        current_ts_ms = record["ts_ms"]

        if stream_name == "futures":
            update_futures_state(record, futures_state)
            next_future = next_or_none(futures_stream)
        else:
            update_options_state(record, options_state)
            next_option = next_or_none(options_stream)

        prev_processed_ts = current_ts_ms
        processed_records += 1

        if next_display_ts_ms is None:
            next_display_ts_ms = align_next_display_ts(current_ts_ms, interval_minutes, start_hhmm)

        if is_display_time(current_ts_ms, next_display_ts_ms, start_hhmm, end_hhmm, interval_minutes):
            snapshot_rows = compute_iv_snapshot(options_state, futures_state, current_ts_ms, r=r)
            valid_rows = [row for row in snapshot_rows if row.get("iv") is not None]
            
            if valid_rows:
                format_iv_output(valid_rows, current_ts_ms)
                display_count += 1

            next_display_ts_ms += interval_minutes * 60 * 1000

        current_hhmm = datetime.fromtimestamp(current_ts_ms / 1000, tz=timezone.utc).strftime("%H:%M")
        if current_hhmm >= end_hhmm:
            break

    return futures_state, options_state, prev_processed_ts, {
        "processed_records": processed_records,
        "display_count": display_count,
    }

if __name__ == "__main__":
    futures_file = "data/okex_futures_20250813"
    options_file = "data/okex_options_20250813"

    _, _, prev_ts, stats = run_iv_engine(
        futures_file,
        options_file,
        start_hhmm="16:00",
        end_hhmm="16:20",
        interval_minutes=5,
        r=0.0,
    )

    print("\nRun summary")
    print(f"processed_records={stats['processed_records']}")
    print(f"display_count={stats['display_count']}")
    if prev_ts is not None:
        prev_dt = datetime.fromtimestamp(prev_ts / 1000, tz=timezone.utc)
        print(f"last_processed_ts={prev_ts} ({prev_dt.isoformat()})")
