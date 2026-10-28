import time
import requests
import os

# Fallback exchange rates against USD (base = USD)
# Updated realistic market rates for local/offline dev:
# 1 USD = ~1500 NGN, 0.78 GBP, 0.92 EUR, 15.5 GHS, 3.75 SAR, 155 JPY, 1.35 CAD, 1.50 AUD
DEFAULT_RATES = {
    'USD': {'rate': 1.0, 'symbol': '$', 'name': 'US Dollar'},
    'NGN': {'rate': 1500.0, 'symbol': '₦', 'name': 'Nigerian Naira'},
    'GBP': {'rate': 0.78, 'symbol': '£', 'name': 'British Pound'},
    'EUR': {'rate': 0.92, 'symbol': '€', 'name': 'Euro'},
    'GHS': {'rate': 15.5, 'symbol': 'GH₵', 'name': 'Ghanaian Cedi'},
    'SAR': {'rate': 3.75, 'symbol': '﷼', 'name': 'Saudi Riyal'},
    'CAD': {'rate': 1.35, 'symbol': 'CA$', 'name': 'Canadian Dollar'},
    'AED': {'rate': 3.67, 'symbol': 'AED', 'name': 'UAE Dirham'},
    'ZAR': {'rate': 18.2, 'symbol': 'R', 'name': 'South African Rand'}
}

# Cache exchange rates in memory for 1 hour
_cached_rates = {}
_last_fetch_time = 0
CACHE_DURATION = 3600  # 1 hour

def fetch_exchange_rates():
    """
    Fetches real-time exchange rates from public API (open.er-api.com).
    Falls back gracefully to DEFAULT_RATES if offline or request fails.
    """
    global _cached_rates, _last_fetch_time
    now = time.time()
    
    if _cached_rates and (now - _last_fetch_time) < CACHE_DURATION:
        return _cached_rates

    rates = {}
    for code, info in DEFAULT_RATES.items():
        rates[code] = {
            'rate': info['rate'],
            'symbol': info['symbol'],
            'name': info['name']
        }

    try:
        # Free open exchange rates endpoint (base USD)
        resp = requests.get('https://open.er-api.com/v6/latest/USD', timeout=3)
        if resp.status_code == 200:
            data = resp.json()
            if data.get('result') == 'success' and 'rates' in data:
                api_rates = data['rates']
                for code in rates:
                    if code in api_rates and api_rates[code] > 0:
                        rates[code]['rate'] = float(api_rates[code])
                _cached_rates = rates
                _last_fetch_time = now
                return rates
    except Exception:
        # Offline or network blocked — use default offline dev rates
        pass

    _cached_rates = rates
    _last_fetch_time = now
    return rates

def get_supported_currencies():
    return fetch_exchange_rates()

def convert_price(amount_in_usd, target_currency):
    """
    Converts a base amount (stored in USD in products table) to the target currency.
    """
    rates = fetch_exchange_rates()
    curr_info = rates.get(target_currency, rates.get('USD'))
    rate = curr_info['rate']
    return round(float(amount_in_usd) * rate, 2)

def get_currency_info(target_currency):
    rates = fetch_exchange_rates()
    return rates.get(target_currency, rates.get('USD'))

