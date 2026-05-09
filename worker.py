"""
TradeMaster Pro - Real-time Market Worker for Render.com
Runs 24/7, generates ticks and candles every second
"""

import pymysql
import time
import random
import os
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler

# ============ DATABASE CONNECTION ============
DB_HOST = os.environ.get('DB_HOST', '')
DB_USER = os.environ.get('DB_USER', '')
DB_PASSWORD = os.environ.get('DB_PASSWORD', '')
DB_NAME = os.environ.get('DB_NAME', '')

# Symbols to track
SYMBOLS = ['EURUSD', 'GBPUSD', 'USDJPY', 'XAUUSD', 'BTCUSD', 'AAPL', 'MSFT', 'TSLA']

# Base prices for each symbol
BASE_PRICES = {
    'EURUSD': 1.09250, 'GBPUSD': 1.26840, 'USDJPY': 148.25,
    'XAUUSD': 2350.50, 'BTCUSD': 62450, 'AAPL': 187.32,
    'MSFT': 415.20, 'TSLA': 178.50
}

# Volatility for each symbol
VOLATILITY = {
    'EURUSD': 0.0009, 'GBPUSD': 0.0010, 'USDJPY': 0.12,
    'XAUUSD': 6.5, 'BTCUSD': 95, 'AAPL': 1.1,
    'MSFT': 1.0, 'TSLA': 1.3
}

# Spread for each symbol
SPREAD = {
    'EURUSD': 0.00018, 'GBPUSD': 0.00020, 'USDJPY': 0.018,
    'XAUUSD': 0.35, 'BTCUSD': 35, 'AAPL': 0.08,
    'MSFT': 0.08, 'TSLA': 0.10
}

# Current prices
current_prices = BASE_PRICES.copy()

# Market state
current_market_state = 'sideways'
state_switch_counter = 0

# Database connection
connection = None

# ============ HELPER FUNCTIONS ============

def get_db_connection():
    """Get or create database connection"""
    global connection
    try:
        if connection is None:
            connection = pymysql.connect(
                host=DB_HOST,
                user=DB_USER,
                password=DB_PASSWORD,
                database=DB_NAME,
                charset='utf8mb4',
                cursorclass=pymysql.cursors.Cursor,
                connect_timeout=30
            )
            print("Database connected!")
        else:
            connection.ping(reconnect=True)
        return connection
    except Exception as e:
        print(f"Database connection error: {e}")
        time.sleep(5)
        connection = None
        return None

def get_market_bias_from_db(conn):
    """Get current market bias from database"""
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT market_bias, volatility FROM market_controls WHERE id = 1")
        result = cursor.fetchone()
        cursor.close()
        if result:
            return result[0], result[1]
        return 0, 100
    except:
        return 0, 100

def update_market_state(conn):
    """Update market state based on bias"""
    global current_market_state, state_switch_counter
    bias, _ = get_market_bias_from_db(conn)
    
    state_switch_counter += 1
    
    if state_switch_counter > 50:
        state_switch_counter = 0
        if bias > 20:
            current_market_state = 'bullish'
        elif bias < -20:
            current_market_state = 'bearish'
        elif bias > 5:
            current_market_state = 'mild_bullish'
        elif bias < -5:
            current_market_state = 'mild_bearish'
        else:
            current_market_state = 'sideways'

def get_trend_factor(symbol):
    """Get trend factor based on market state"""
    if current_market_state == 'bullish':
        return 0.6
    elif current_market_state == 'bearish':
        return -0.6
    elif current_market_state == 'mild_bullish':
        return 0.2
    elif current_market_state == 'mild_bearish':
        return -0.2
    else:
        return random.uniform(-0.1, 0.1)

def generate_price_change(symbol, bias):
    """Generate realistic price change"""
    volatility = VOLATILITY[symbol]
    trend = get_trend_factor(symbol)
    
    noise = (random.random() - 0.5) * volatility * 0.5
    bias_effect = (bias / 100) * volatility * 1.2
    trend_effect = trend * volatility
    
    return noise + bias_effect + trend_effect

def update_current_prices(conn, bias):
    """Update all current prices"""
    global current_prices
    
    for symbol in SYMBOLS:
        change = generate_price_change(symbol, bias)
        new_price = current_prices[symbol] + change
        
        if symbol == 'BTCUSD':
            new_price = max(30000, min(100000, new_price))
        elif symbol == 'XAUUSD':
            new_price = max(1800, min(3000, new_price))
        else:
            new_price = max(0.01, min(2.0, new_price))
        
        current_prices[symbol] = round(new_price, 5)
        
        ask_price = current_prices[symbol] + SPREAD[symbol]
        cursor = conn.cursor()
        cursor.execute("""
            REPLACE INTO current_market_prices (symbol, bid, ask) 
            VALUES (%s, %s, %s)
        """, (symbol, current_prices[symbol], ask_price))
        conn.commit()
        cursor.close()

def get_or_create_candle(conn, symbol, timeframe, candle_time):
    """Get existing candle or None if doesn't exist"""
    cursor = conn.cursor()
    cursor.execute("""
        SELECT open_price, high_price, low_price, close_price 
        FROM candles 
        WHERE symbol = %s AND timeframe = %s AND candle_time = %s
    """, (symbol, timeframe, candle_time))
    result = cursor.fetchone()
    cursor.close()
    return result

def update_candle(conn, symbol, timeframe, candle_time, price):
    """Update or create a candle"""
    existing = get_or_create_candle(conn, symbol, timeframe, candle_time)
    
    if existing:
        open_price = existing[0]
        high_price = max(existing[1], price)
        low_price = min(existing[2], price)
        close_price = price
        
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE candles 
            SET high_price = %s, low_price = %s, close_price = %s
            WHERE symbol = %s AND timeframe = %s AND candle_time = %s
        """, (high_price, low_price, close_price, symbol, timeframe, candle_time))
        conn.commit()
        cursor.close()
    else:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO candles (symbol, timeframe, open_price, high_price, low_price, close_price, candle_time)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (symbol, timeframe, price, price, price, price, candle_time))
        conn.commit()
        cursor.close()

def process_all_candles(conn, price, symbol, current_time):
    """Update all timeframes for a symbol"""
    current_minute = current_time.replace(second=0, microsecond=0)
    update_candle(conn, symbol, '1m', current_minute, price)
    
    five_min_time = current_time.replace(minute=(current_time.minute // 5) * 5, second=0, microsecond=0)
    update_candle(conn, symbol, '5m', five_min_time, price)
    
    fifteen_min_time = current_time.replace(minute=(current_time.minute // 15) * 15, second=0, microsecond=0)
    update_candle(conn, symbol, '15m', fifteen_min_time, price)
    
    hour_time = current_time.replace(minute=0, second=0, microsecond=0)
    update_candle(conn, symbol, '1h', hour_time, price)

def update_platform_profit(conn):
    """Calculate platform profit and adjust market bias"""
    cursor = conn.cursor()
    
    cursor.execute("SELECT COALESCE(SUM(amount), 0) FROM deposits WHERE status = 'success'")
    total_deposits = cursor.fetchone()[0]
    
    cursor.execute("SELECT COALESCE(SUM(amount), 0) FROM withdrawals WHERE status = 'completed'")
    total_withdrawals = cursor.fetchone()[0]
    
    cursor.execute("SELECT COALESCE(SUM(balance), 0) FROM users")
    total_user_balance = cursor.fetchone()[0]
    
    platform_profit = total_deposits - total_withdrawals - total_user_balance
    profit_percent = (platform_profit / total_deposits * 100) if total_deposits > 0 else 0
    
    cursor.execute("""
        SELECT 
            COUNT(*) as total,
            SUM(CASE WHEN pnl > 0 THEN 1 ELSE 0 END) as wins
        FROM trades
        WHERE status = 'closed' AND closed_at > DATE_SUB(NOW(), INTERVAL 7 DAY)
    """)
    result = cursor.fetchone()
    total_trades = result[0] or 0
    win_ratio = (result[1] / total_trades * 100) if total_trades > 0 else 50
    
    cursor.execute("""
        UPDATE platform_profit SET
            total_deposits = %s,
            total_withdrawals = %s,
            total_user_balance = %s,
            total_platform_profit = %s,
            recent_win_ratio = %s,
            last_calculated = NOW()
        WHERE id = 1
    """, (total_deposits, total_withdrawals, total_user_balance, platform_profit, win_ratio))
    conn.commit()
    
    cursor.execute("SELECT market_bias FROM market_controls WHERE id = 1")
    current_bias = cursor.fetchone()[0] or 0
    
    new_bias = current_bias
    
    if profit_percent < 10 and total_deposits > 0:
        new_bias -= 2
    if profit_percent > 30 and total_deposits > 0:
        new_bias += 2
    if win_ratio > 55 and total_trades > 10:
        new_bias -= 1
    if win_ratio < 40 and total_trades > 10:
        new_bias += 1
    
    new_bias = max(-100, min(100, new_bias))
    
    if new_bias != current_bias:
        cursor.execute("UPDATE market_controls SET market_bias = %s WHERE id = 1", (new_bias,))
        conn.commit()
    
    cursor.close()
    return profit_percent, win_ratio, new_bias

# ============ SIMPLE HTTP SERVER (keeps Render alive) ============
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-type', 'text/plain')
        self.end_headers()
        self.wfile.write(b'OK')
    
    def log_message(self, format, *args):
        pass  # Suppress log messages

def run_health_server():
    """Run a simple HTTP server on port 10000 (Render expects this)"""
    port = int(os.environ.get('PORT', 10000))
    server = HTTPServer(('0.0.0.0', port), HealthHandler)
    print(f"Health server running on port {port}")
    server.serve_forever()

# ============ MAIN WORKER LOOP ============
def main_worker_loop():
    """Main worker loop - runs forever generating ticks"""
    print("=" * 50)
    print("TradeMaster Worker Started")
    print("=" * 50)
    
    # Wait for database credentials
    if not DB_HOST or not DB_USER or not DB_PASSWORD or not DB_NAME:
        print("ERROR: Database credentials not set!")
        print("Please set these environment variables in Render:")
        print("  DB_HOST - your database host")
        print("  DB_USER - your database username")
        print("  DB_PASSWORD - your database password")
        print("  DB_NAME - your database name")
        return
    
    print(f"Database Host: {DB_HOST}")
    print(f"Database Name: {DB_NAME}")
    
    tick_count = 0
    last_profit_update = time.time()
    
    while True:
        try:
            start_time = time.time()
            
            conn = get_db_connection()
            if conn is None:
                time.sleep(5)
                continue
            
            bias, _ = get_market_bias_from_db(conn)
            update_market_state(conn)
            update_current_prices(conn, bias)
            
            now = datetime.now()
            for symbol in SYMBOLS:
                current_price = current_prices[symbol]
                process_all_candles(conn, current_price, symbol, now)
            
            if time.time() - last_profit_update > 60:
                profit, win_ratio, new_bias = update_platform_profit(conn)
                last_profit_update = time.time()
                print(f"[{datetime.now().strftime('%H:%M:%S')}] Profit: {profit:.1f}% | Win: {win_ratio:.0f}% | Bias: {new_bias} | State: {current_market_state}")
            
            tick_count += 1
            if tick_count % 60 == 0:
                print(f"✓ {tick_count} ticks generated")
            
            elapsed = time.time() - start_time
            sleep_time = 1 - elapsed
            if sleep_time > 0:
                time.sleep(sleep_time)
                
        except Exception as e:
            print(f"Error: {e}")
            time.sleep(5)

if __name__ == "__main__":
    import threading
    # Start health server in background thread
    health_thread = threading.Thread(target=run_health_server, daemon=True)
    health_thread.start()
    # Start main worker
    main_worker_loop()
