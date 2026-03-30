import json
import pandas as pd

def load_futures(filepath):
    rows = []

    with open(filepath, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line: continue

            msg = json.loads(line)

            channel = msg.get("arg", {}).get("channel")
            inst_id = msg.get('arg', {}).get('instId')

            for item in msg.get('data', []):
                row = {
                    'channel': channel,
                    'arg_instId': inst_id,
                    'instType': item.get('instType'),
                    'instId': item.get('instId'),
                    'last': item.get('last'),
                    'lastSz': item.get('lastSz'),
                    'askPx': item.get('askPx'),
                    'askSz': item.get('askSz'),
                    'bidPx': item.get('bidPx'),
                    'bidSz': item.get('bidSz'),
                    'open24h': item.get('open24h'),
                    'high24h': item.get('high24h'),
                    'low24h': item.get('low24h'),
                    'sodUtc0': item.get('sodUtc0'),
                    'sodUtc8': item.get('sodUtc8'),
                    'volCcy24h': item.get('volCcy24h'),
                    'vol24h': item.get('vol24h'),
                    'ts': item.get('ts'),
                    'hlx_v': msg.get('hlx_v'),
                    'hlx_ts': msg.get('hlx_ts')
                }

                rows.append(row)

    df = pd.DataFrame(rows)

    numeric_cols = ['last', 'lastSz', 'askPx', 'askSz', 'bidPx', 'bidSz', 'open24h', 'high24h', 'low24h', 'sodUtc0', 'sodUtc8', 'volCcy24h', 'vol24h', 'ts', 'hlx_ts']

    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce')

    df['ts'] = pd.to_datetime(df['ts'], unit='ms', errors='coerce')
    df['hlx_ts'] = pd.to_datetime(df['hlx_ts'], unit='ms', errors='coerce')

    df["mid"] = (df["bidPx"] + df["askPx"]) / 2

    expiry_part = df["instId"].str.split("-").str[-1]
    df["expiry"] = pd.to_datetime(expiry_part, format="%y%m%d", errors="coerce")

    df["t_expiry_years"] = ((df["expiry"] - df["ts"]).dt.total_seconds() / (365.25 * 24 * 60 * 60))

    return df

def load_options(filepath):
    rows = []

    with open(filepath, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line: continue

            msg = json.loads(line)

            channel = msg.get('arg', {}).get('channel')
            inst_id = msg.get('arg', {}).get('instId')

            for item in msg.get('data', []):
                instId = item.get('instId')
                if instId is None or not instId.startswith('BTC-USD'): continue

                asks = item.get('asks', [])
                bids = item.get('bids', [])

                best_ask_px = asks[0][0] if len(asks) > 0 else None 
                best_ask_sz = asks[0][1] if len(asks) > 0 else None 
                best_bid_px = bids[0][0] if len(bids) > 0 else None 
                best_bid_sz = bids[0][1] if len(bids) > 0 else None

                rows.append({
                    'channel': channel,
                    'arg_instId': inst_id,
                    'instId': instId,
                    'bestAskPx': best_ask_px,
                    'bestAskSz': best_ask_sz,
                    'bestBidPx': best_bid_px,
                    'bestBidSz': best_bid_sz,
                    'ts': item.get('ts'),
                    'seqId': item.get('seqId'),
                    'hlx_v': msg.get('hlx_v'),
                    'hlx_ts': msg.get('hlx_ts'),
                    'seq': msg.get('seq')
                })
    
    df = pd.DataFrame(rows)

    numeric_cols = ['bestAskPx', 'bestAskSz', 'bestBidPx', 'bestBidSz', 'ts', 'seqId', 'hlx_ts', 'seq']

    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col], errors='coerce')
    
    df['ts'] = pd.to_datetime(df['ts'], unit='ms', errors='coerce')
    df['hlx_ts'] = pd.to_datetime(df['hlx_ts'], unit='ms', errors='coerce')

    df['mid'] = (df['bestBidPx']+ df['bestAskPx']) / 2

    parts = df['instId'].str.split('-')
    df['baseCcy'] = parts.str[0]
    df['quoteCcy'] = parts.str[1]
    df['expiry_raw'] = parts.str[2]
    df['strike'] = pd.to_numeric(parts.str[3], errors='coerce')
    df['optionType'] = parts.str[4]
    df['expiry'] = pd.to_datetime(df['expiry_raw'], format='%y%m%d', errors='coerce')
    df['t_expiry_years'] = ((df["expiry"] - df["ts"]).dt.total_seconds() / (365.25 * 24 * 60 * 60))


    return df

futures_df = load_futures('data/okex_futures_20250813')
print(futures_df.head())
print(futures_df.columns.tolist())

options_df = load_options('data/okex_options_20250813')
print(options_df.head())
print(options_df.columns.tolist())

btc_futures = futures_df[futures_df["instId"].str.startswith("BTC-USD-")].copy()
btc_options = options_df[options_df["baseCcy"] == "BTC"].copy()

futures_for_merge = btc_futures[["expiry", "instId", "mid", "ts"]].copy()
futures_for_merge = futures_for_merge.rename(columns={
    "instId": "futureInstId",
    "mid": "futureMid",
    "ts": "futureTs"
})

options_merged = btc_options.merge(futures_for_merge, on="expiry", how="left")

print(options_merged[["instId", "strike", "optionType", "mid", "expiry", "futureInstId", "futureMid"]].head())