import numpy as np
import pandas as pd
import requests
import time
import os

# Keep all generated files next to this script.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Configuration
API_KEY = "69defbd036f260.69500382"  # Replace with your EODHD API key
OUTPUT_DIR = BASE_DIR
SYMBOLS_FILE = os.path.join(BASE_DIR, "pairs.txt")
TIMESTAMPS_FILE = os.path.join(BASE_DIR, "timestamps.npy")
OHLC_FILES = {
    'open': os.path.join(BASE_DIR, 'open.npz'),
    'high': os.path.join(BASE_DIR, 'high.npz'),
    'low': os.path.join(BASE_DIR, 'low.npz'),
    'close': os.path.join(BASE_DIR, 'close.npz')
}


def get_forex_symbols(api_token: str):
    """
    Fetch all available forex symbols from EODHD.
    """
    print("Fetching all available forex symbols...")
    url = "https://eodhd.com/api/exchange-symbol-list/FOREX"
    params = {
        "api_token": api_token,
        "fmt": "json",
    }

    response = requests.get(url, params=params, timeout=30)
    response.raise_for_status()
    tickers = response.json()

    all_symbols = []
    for ticker in tickers:
        symbol = ticker.get('Code') or ticker.get('code')
        if symbol and len(symbol) == 6 and symbol.isalpha():
            all_symbols.append(symbol.upper())

    all_symbols = sorted(set(all_symbols))
    print(f"\nTotal unique forex symbols: {len(all_symbols)}")

    with open(SYMBOLS_FILE, 'w') as f:
        for symbol in all_symbols:
            f.write(f"{symbol}\n")

    return all_symbols


def fetch_symbol_ohlc(api_token: str, symbol: str, from_date: str = "1999-01-01", to_date: str = "2026-12-31", max_retries: int = 3) -> pd.DataFrame | None:
    """
    Fetch one forex symbol from EODHD and return OHLC rows.
    """
    for attempt in range(max_retries):
        try:
            url = f"https://eodhd.com/api/eod/{symbol}.FOREX"
            params = {
                "api_token": api_token,
                "from": from_date,
                "to": to_date,
                "fmt": "json",
            }

            response = requests.get(url, params=params, timeout=30)
            response.raise_for_status()
            data = response.json()

            if not data:
                return None

            df = pd.DataFrame(data)
            if 'date' not in df.columns:
                return None

            df['date'] = pd.to_datetime(df['date'])
            df = df.sort_values('date')
            return df
                
        except Exception as e:
            if "429" in str(e):
                wait_time = (attempt + 1) * 30  # Exponential backoff
                print(f"  Rate limited. Waiting {wait_time}s...")
                time.sleep(wait_time)
            elif "404" in str(e):
                return None
            else:
                print(f"  Error fetching {symbol}: {e}")
                return None
    
    return None


def create_time_aligned_matrix(all_dfs, all_symbols):
    """
    Align all time series data into a unified time index and create OHLC matrices.
    """
    print("\nAligning time series data across all symbols...")
    
    # Get unique timestamps from all dataframes
    all_timestamps = set()
    for df in all_dfs:
        if df is not None:
            all_timestamps.update(pd.to_datetime(df['date']).dt.strftime('%Y-%m-%d').values)
    
    unique_timestamps = sorted(list(all_timestamps))
    timestamp_array = np.array(unique_timestamps, dtype='datetime64[D]')
    
    # Save timestamps
    np.save(TIMESTAMPS_FILE, timestamp_array)
    print(f"Total time points: {len(timestamp_array)}")
    
    # Create timestamp to index mapping
    timestamp_to_idx = {ts: idx for idx, ts in enumerate(unique_timestamps)}
    
    # Initialize matrices with NaN
    num_pairs = len(all_symbols)
    num_dates = len(unique_timestamps)
    
    ohlc_matrices = {
        'open': np.full((num_pairs, num_dates), np.nan),
        'high': np.full((num_pairs, num_dates), np.nan),
        'low': np.full((num_pairs, num_dates), np.nan),
        'close': np.full((num_pairs, num_dates), np.nan)
    }
    
    # Fill matrices
    for pair_idx, (symbol, df) in enumerate(zip(all_symbols, all_dfs)):
        if df is not None:
            for _, row in df.iterrows():
                date_str = row['date'].strftime('%Y-%m-%d')
                if date_str in timestamp_to_idx:
                    date_idx = timestamp_to_idx[date_str]
                    ohlc_matrices['open'][pair_idx, date_idx] = row.get('open', np.nan)
                    ohlc_matrices['high'][pair_idx, date_idx] = row.get('high', np.nan)
                    ohlc_matrices['low'][pair_idx, date_idx] = row.get('low', np.nan)
                    ohlc_matrices['close'][pair_idx, date_idx] = row.get('close', np.nan)
        
        # Progress indicator
        if (pair_idx + 1) % 100 == 0:
            print(f"  Processed {pair_idx + 1}/{num_pairs} symbols")
    
    return ohlc_matrices


def save_ohlc_files(ohlc_matrices):
    """
    Save OHLC matrices to npz files.
    """
    print("\nSaving OHLC data files...")
    
    for ohlc_type, matrix in ohlc_matrices.items():
        filename = OHLC_FILES[ohlc_type]
        np.savez_compressed(filename, data=matrix)
        print(f"  Saved {filename}: shape {matrix.shape}")
        
        # Verify file integrity
        loaded = np.load(filename)
        print(f"    Verified: {loaded['data'].shape}")


def main():
    """
    Main execution function.
    """
    # Create output directory
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    
    # Step 1: Get all symbols
    symbols = get_forex_symbols(API_KEY)
    
    # Step 2: Fetch historical data for each symbol
    print("\nFetching historical data for all symbols...")
    all_data = []
    
    for i, symbol in enumerate(symbols):
        print(f"  [{i+1}/{len(symbols)}] Fetching {symbol}...")
        df = fetch_symbol_ohlc(API_KEY, symbol)
        all_data.append(df)
        
        # Rate limiting: 1 request per second to stay within limits
        # Adjust based on your subscription plan
        time.sleep(1)
    
    # Step 3: Create time-aligned matrices
    ohlc_matrices = create_time_aligned_matrix(all_data, symbols)
    
    # Step 4: Save to files
    save_ohlc_files(ohlc_matrices)
    
    print(f"\n✅ Complete! Files saved to '{OUTPUT_DIR}/'")
    print(f"  - {SYMBOLS_FILE}: {len(symbols)} symbols")
    print(f"  - {TIMESTAMPS_FILE}: {ohlc_matrices['close'].shape[1]} timestamps")
    print(f"  - OHLC npz files: shape ({ohlc_matrices['close'].shape[0]}, {ohlc_matrices['close'].shape[1]})")


if __name__ == "__main__":
    main()
