"""
TradeMaster Pro - Real-time Market Worker
Runs 24/7 on Railway, generates ticks and candles every second
"""

import pymysql
import time
import random
import os
from datetime import datetime, timedelta

# Database connection (Railway will provide these)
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

# Current prices (start with base prices)
current_prices = BASE_PRICES.copy()

# Market state
market_states = ['bullish', 'bearish', 'sideways', 'volatile', 'calm']
current_market_state = 'sideways'
state_switch_counter = 0

def get_market_bias_from_db(connection):
    """Get current market bias from database (set by admin or risk engine)"""
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT market_bias, volatility FROM market_controls WHERE id = 1")
        result = cursor.fetchone()
        cursor.close()
        if result:
            return result[0], result[1]
        return 0, 100
    except:
        return 0, 100

def update_market_state(connection):
    """Update market state based on bias"""
    global current_market_state, state_switch_counter
    bias, _ = get_market_bias_from_db(connection)
    
    state_switch_counter += 1
    
    # Change state every ~50 ticks (about 50 seconds)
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
            states = ['sideways', 'calm']
            current_market_state = random.choice(states)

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
    elif current_market_state == 'volatile':
        return random.uniform(-0.8, 0.8)
    elif current_market_state == 'calm':
        return random.uniform(-0.05, 0.05)
    else:
        return random.uniform(-0.1, 0.1)

def generate_price_change(symbol, bias):
    """Generate realistic price change"""
    volatility = VOLATILITY[symbol]
    trend = get_trend_factor(symbol)
    
    # Add random noise
    noise = (random.random() - 0.5) * volatility * 0.5
    
    # Add bias effect from admin
    bias_effect = (bias / 100) * volatility * 1.2
    
    # Add trend
    trend_effect = trend * volatility
    
    change = noise + bias_effect + trend_effect
    
    return change

def update_current_prices(connection, bias):
    """Update all current prices"""
    global current_prices
    
    for symbol in SYMBOLS:
        change = generate_price_change(symbol, bias)
        new_price = current_prices[symbol] + change
        # Keep within reasonable bounds
        if symbol == 'BTCUSD':
            new_price = max(30000, min(100000, new_price))
        elif symbol == 'XAUUSD':
            new_price = max(1800, min(3000, new_price))
        else:
            new_price = max(0.01, min(2.0, new_price))
        
        current_prices[symbol] = round(new_price, 5)
        
        # Update database
        ask_price = current_prices[symbol] + SPREAD[symbol]
        cursor = connection.cursor()
        cursor.execute("""
            REPLACE INTO current_market_prices (symbol, bid, ask) 
            VALUES (%s, %s, %s)
        """, (symbol, current_prices[symbol], ask_price))
        connection.commit()
        cursor.close()

def get_or_create_candle(connection, symbol, timeframe, candle_time):
    """Get existing candle or None if doesn't exist"""
    cursor = connection.cursor()
    cursor.execute("""
        SELECT open_price, high_price, low_price, close_price 
        FROM candles 
        WHERE symbol = %s AND timeframe = %s AND candle_time = %s
    """, (symbol, timeframe, candle_time))
    result = cursor.fetchone()
    cursor.close()
    return result

def update_candle(connection, symbol, timeframe, candle_time, price):
    """Update or create a candle"""
    existing = get_or_create_candle(connection, symbol, timeframe, candle_time)
    
    if existing:
        # Update existing candle
        open_price = existing[0]
        high_price = max(existing[1], price)
        low_price = min(existing[2], price)
        close_price = price
        
        cursor = connection.cursor()
        cursor.execute("""
            UPDATE candles 
            SET high_price = %s, low_price = %s, close_price = %s
            WHERE symbol = %s AND timeframe = %s AND candle_time = %s
        """, (high_price, low_price, close_price, symbol, timeframe, candle_time))
        connection.commit()
        cursor.close()
    else:
        # Create new candle
        cursor = connection.cursor()
        cursor.execute("""
            INSERT INTO candles (symbol, timeframe, open_price, high_price, low_price, close_price, candle_time)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (symbol, timeframe, price, price, price, price, candle_time))
        connection.commit()
        cursor.close()

def process_all_candles(connection, price, symbol, current_time):
    """Update all timeframes for a symbol"""
    # Round down to minute
    current_minute = current_time.replace(second=0, microsecond=0)
    
    # 1-minute candle
    update_candle(connection, symbol, '1m', current_minute, price)
    
    # 5-minute candle
    five_min_time = current_time.replace(minute=(current_time.minute // 5) * 5, second=0, microsecond=0)
    update_candle(connection, symbol, '5m', five_min_time, price)
    
    # 15-minute candle
    fifteen_min_time = current_time.replace(minute=(current_time.minute // 15) * 15, second=0, microsecond=0)
    update_candle(connection, symbol, '15m', fifteen_min_time, price)
    
    # 1-hour candle
    hour_time = current_time.replace(minute=0, second=0, microsecond=0)
    update_candle(connection, symbol, '1h', hour_time, price)

def update_platform_profit(connection):
    """Calculate platform profit and adjust market bias"""
    cursor = connection.cursor()
    
    # Get totals
    cursor.execute("SELECT COALESCE(SUM(amount), 0) FROM deposits WHERE status = 'success'")
    total_deposits = cursor.fetchone()[0]
    
    cursor.execute("SELECT COALESCE(SUM(amount), 0) FROM withdrawals WHERE status = 'completed'")
    total_withdrawals = cursor.fetchone()[0]
    
    cursor.execute("SELECT COALESCE(SUM(balance), 0) FROM users")
    total_user_balance = cursor.fetchone()[0]
    
    # Calculate profit
    platform_profit = total_deposits - total_withdrawals - total_user_balance
    profit_percent = (platform_profit / total_deposits * 100) if total_deposits > 0 else 0
    
    # Get win ratio from last 7 days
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
    
    # Update platform_profit table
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
    connection.commit()
    
    # Adjust market bias based on profit
    cursor.execute("SELECT market_bias FROM market_controls WHERE id = 1")
    current_bias = cursor.fetchone()[0] or 0
    
    new_bias = current_bias
    
    # Rule 1: If profit < 10% -> make more bearish (users lose more)
    if profit_percent < 10 and total_deposits > 0:
        new_bias -= 2
    
    # Rule 2: If profit > 30% -> make more bullish (give users some wins)
    if profit_percent > 30 and total_deposits > 0:
        new_bias += 2
    
    # Rule 3: If win ratio > 55% -> too many winners, make bearish
    if win_ratio > 55 and total_trades > 10:
        new_bias -= 1
    
    # Rule 4: If win ratio < 40% -> too many losers, make bullish
    if win_ratio < 40 and total_trades > 10:
        new_bias += 1
    
    # Keep bias between -100 and 100
    new_bias = max(-100, min(100, new_bias))
    
    if new_bias != current_bias:
        cursor.execute("UPDATE market_controls SET market_bias = %s WHERE id = 1", (new_bias,))
        connection.commit()
    
    cursor.close()
    
    return profit_percent, win_ratio, new_bias

def main_loop():
    """Main worker loop - runs forever"""
    print("TradeMaster Worker Started")
    print("Connecting to database...")
    
    # First, try to connect without database to see if we have credentials
    if not DB_HOST or not DB_USER or not DB_PASSWORD or not DB_NAME:
        print("ERROR: Database credentials not set!")
        print("You need to set these environment variables in Railway:")
        print("  DB_HOST - your database host (from Namecheap)")
        print("  DB_USER - your database username")
        print("  DB_PASSWORD - your database password")
        print("  DB_NAME - your database name")
        return
    
    try:
        connection = pymysql.connect(
            host=DB_HOST,
            user=DB_USER,
            password=DB_PASSWORD,
            database=DB_NAME,
            charset='utf8mb4',
            cursorclass=pymysql.cursors.Cursor
        )
        print("Database connected successfully!")
    except Exception as e:
        print(f"Database connection failed: {e}")
        print("Please check your credentials in Railway environment variables")
        return
    
    tick_count = 0
    last_profit_update = time.time()
    
    while True:
        try:
            start_time = time.time()
            
            # Get current market bias
            bias, _ = get_market_bias_from_db(connection)
            
            # Update market state
            update_market_state(connection)
            
            # Update all prices
            update_current_prices(connection, bias)
            
            # Get current time
            now = datetime.now()
            
            # Update candles for each symbol
            for symbol in SYMBOLS:
                current_price = current_prices[symbol]
                process_all_candles(connection, current_price, symbol, now)
            
            # Update platform profit every minute
            if time.time() - last_profit_update > 60:
                profit, win_ratio, new_bias = update_platform_profit(connection)
                last_profit_update = time.time()
                print(f"Platform profit: {profit:.2f}% | Win ratio: {win_ratio:.1f}% | Bias: {new_bias}")
            
            tick_count += 1
            if tick_count % 60 == 0:
                print(f"Ticks generated: {tick_count} | Market state: {current_market_state}")
            
            # Sleep exactly 1 second (minus execution time)
            elapsed = time.time() - start_time
            sleep_time = 1 - elapsed
            if sleep_time > 0:
                time.sleep(sleep_time)
                
        except Exception as e:
            print(f"Error in main loop: {e}")
            time.sleep(5)
            # Try to reconnect
            try:
                connection.ping(reconnect=True)
            except:
                connection = pymysql.connect(
                    host=DB_HOST,
                    user=DB_USER,
                    password=DB_PASSWORD,
                    database=DB_NAME,
                    charset='utf8mb4'
                )
                print("Reconnected to database")

if __name__ == "__main__":
    main_loop()