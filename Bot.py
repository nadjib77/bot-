import urllib.request
import urllib.parse
import json
import time
import hmac
import hashlib
import math
import os
from datetime import datetime

# ==========================================
# 1. API Settings (Read from Environment Variables)
# ==========================================
API_KEY = os.environ.get("BINANCE_API_KEY", "")
API_SECRET = os.environ.get("BINANCE_API_SECRET", "")

# REAL Binance API URL (for Real Money)
BASE_URL = "https://fapi.binance.com"

# Top Winning Coins from our 1H Backtest
SYMBOLS = ["DOGEUSDT", "ADAUSDT", "XRPUSDT", "UNIUSDT", "LINKUSDT"]
TIMEFRAME = "1h"
RISK_PER_TRADE = 0.02 # 2% risk

def send_request(method, path, params=None, signed=False):
    if params is None: params = {}
    if signed:
        params['timestamp'] = int(time.time() * 1000)
        params['recvWindow'] = 5000
        query_string = urllib.parse.urlencode(params)
        signature = hmac.new(API_SECRET.encode('utf-8'), query_string.encode('utf-8'), hashlib.sha256).hexdigest()
        params['signature'] = signature
        
    query_string = urllib.parse.urlencode(params)
    url = f"{BASE_URL}{path}?{query_string}"
    
    req = urllib.request.Request(url, method=method)
    req.add_header('X-MBX-APIKEY', API_KEY)
    req.add_header('User-Agent', 'Mozilla/5.0')
    
    try:
        with urllib.request.urlopen(req) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as e:
        print(f"Error: {e.code} - {e.read().decode()}")
        return None

def get_balance():
    res = send_request('GET', '/fapi/v2/balance', signed=True)
    if res:
        for asset in res:
            if asset['asset'] == 'USDT':
                return float(asset['balance'])
    return 0.0

def has_open_position():
    res = send_request('GET', '/fapi/v2/positionRisk', signed=True)
    if res:
        for pos in res:
            if float(pos['positionAmt']) != 0:
                return True
    return False

def get_klines(symbol, limit=200):
    return send_request('GET', '/fapi/v1/klines', params={'symbol': symbol, 'interval': TIMEFRAME, 'limit': limit})

def format_quantity(symbol, quantity):
    info = send_request('GET', '/fapi/v1/exchangeInfo')
    if info:
        for s in info['symbols']:
            if s['symbol'] == symbol:
                for f in s['filters']:
                    if f['filterType'] == 'LOT_SIZE':
                        step_size = float(f['stepSize'])
                        precision = int(round(-math.log(step_size, 10), 0))
                        return round(quantity, precision)
    return quantity

def format_price(symbol, price):
    info = send_request('GET', '/fapi/v1/exchangeInfo')
    if info:
        for s in info['symbols']:
            if s['symbol'] == symbol:
                for f in s['filters']:
                    if f['filterType'] == 'PRICE_FILTER':
                        tick_size = float(f['tickSize'])
                        precision = int(round(-math.log(tick_size, 10), 0))
                        return round(price, precision)
    return price

def check_ict_signal(symbol):
    klines = get_klines(symbol, 200)
    if not klines: return 0, 0, 0, 0
    highs = [float(k[2]) for k in klines]
    lows = [float(k[3]) for k in klines]
    closes = [float(k[4]) for k in klines]
    
    i = len(closes) - 2 
    SWING_LOOKBACK = 10
    FVG_LOOKAHEAD = 15
    
    recent_lows = lows[i-SWING_LOOKBACK:i]
    recent_highs = highs[i-SWING_LOOKBACK:i]
    min_low = min(recent_lows)
    max_high = max(recent_highs)
    
    is_bull_sweep = lows[i] < min_low and closes[i] > min_low
    if is_bull_sweep:
        for j in range(i+1, min(i+FVG_LOOKAHEAD, len(closes)-1)):
            if closes[j] > max_high and lows[j] > highs[j-2]:
                return 1, (lows[j] + highs[j-2]) / 2, lows[i], max_high
                
    is_bear_sweep = highs[i] > max_high and closes[i] < max_high
    if is_bear_sweep:
        for j in range(i+1, min(i+FVG_LOOKAHEAD, len(closes)-1)):
            if closes[j] < min_low and highs[j] < lows[j-2]:
                return -1, (lows[j-2] + highs[j]) / 2, highs[i], min_low
    return 0, 0, 0, 0

def execute_trade(symbol, direction, entry, sl, tp):
    balance = get_balance()
    print(f"Balance: {balance} USDT")
    if balance < 10: return

    risk_amount = balance * RISK_PER_TRADE
    risk_dist = abs(entry - sl)
    if risk_dist == 0: return
        
    qty = format_quantity(symbol, risk_amount / risk_dist)
    if (qty * entry) < 5.0:
        print(f"Trade skipped: Position value less than $5 minimum.")
        return

    entry_fmt = format_price(symbol, entry)
    sl_fmt = format_price(symbol, sl)
    tp_fmt = format_price(symbol, tp)
    
    side = 'BUY' if direction == 1 else 'SELL'
    sl_side = 'SELL' if direction == 1 else 'BUY'
    
    print(f"EXECUTING {symbol} {side} | Entry: {entry_fmt} | SL: {sl_fmt} | TP: {tp_fmt} | Qty: {qty}")
    
    res1 = send_request('POST', '/fapi/v1/order', params={
        'symbol': symbol, 'side': side, 'type': 'LIMIT',
        'timeInForce': 'GTC', 'quantity': qty, 'price': entry_fmt
    }, signed=True)
    if not res1: return
    
    send_request('POST', '/fapi/v1/order', params={
        'symbol': symbol, 'side': sl_side, 'type': 'STOP_MARKET',
        'stopPrice': sl_fmt, 'closePosition': 'true'
    }, signed=True)
    send_request('POST', '/fapi/v1/order', params={
        'symbol': symbol, 'side': sl_side, 'type': 'TAKE_PROFIT_MARKET',
        'stopPrice': tp_fmt, 'closePosition': 'true'
    }, signed=True)
    print("Stop Loss and Take Profit placed.")

if __name__ == "__main__":
    print("Multi-Coin REAL Trading Bot started on 1H timeframe...")
    print(f"Current Balance: {get_balance()} USDT")
    
    while True:
        try:
            if has_open_position():
                print(f"\n[{datetime.now().strftime('%H:%M:%S')}] Trade active. Waiting...")
                time.sleep(3600)
                continue

            print(f"\n[{datetime.now().strftime('%H:%M:%S')}] Scanning {len(SYMBOLS)} coins...")
            signal_found = False
            for sym in SYMBOLS:
                direction, entry, sl, tp = check_ict_signal(sym)
                if direction != 0:
                    print(f"Signal Found on {sym}!")
                    execute_trade(sym, direction, entry, sl, tp)
                    signal_found = True
                    break 
            
            if not signal_found: print("No signals found.")
            time.sleep(3600)
        except KeyboardInterrupt: break
        except Exception as e:
            print(f"Error: {e}")
            time.sleep(60)
