import hmac
import hashlib
import json
import os
import requests

PAYSTACK_BASE_URL = "https://api.paystack.co"

def get_secret_key():
    return os.environ.get('PAYSTACK_SECRET_KEY', '').strip()

def get_public_key():
    return os.environ.get('PAYSTACK_PUBLIC_KEY', '').strip()

def is_paystack_configured():
    secret = get_secret_key()
    return bool(secret and secret.startswith('sk_'))

def to_kobo(amount):
    """Converts a standard currency float/int (e.g. 1500.50) into integer kobo/cents (150050)."""
    return int(round(float(amount) * 100))

def initialize_payment(email, amount_in_subunits, reference, callback_url, metadata=None):
    """
    Initializes a Paystack transaction.
    If secret key is not set, returns a mock simulation payload.
    """
    secret_key = get_secret_key()
    if not is_paystack_configured():
        return {
            'status': True,
            'message': 'Paystack simulated initialization',
            'data': {
                'authorization_url': None,
                'access_code': f'mock_acc_{reference}',
                'reference': reference,
                'is_mock': True
            }
        }

    headers = {
        'Authorization': f'Bearer {secret_key}',
        'Content-Type': 'application/json'
    }
    payload = {
        'email': email,
        'amount': amount_in_subunits,
        'reference': reference,
        'callback_url': callback_url,
    }
    if metadata:
        payload['metadata'] = metadata

    try:
        response = requests.post(
            f'{PAYSTACK_BASE_URL}/transaction/initialize',
            headers=headers,
            json=payload,
            timeout=15
        )
        return response.json()
    except Exception as e:
        return {
            'status': False,
            'message': f'Failed to connect to Paystack: {str(e)}'
        }

def verify_payment(reference):
    """
    Verifies a transaction by reference via Paystack REST API.
    If not configured, allows verification based on reference.
    """
    secret_key = get_secret_key()
    if not is_paystack_configured():
        # In mock mode, allow simulating success
        return {
            'status': True,
            'data': {
                'status': 'success',
                'reference': reference,
                'amount': 0,
                'channel': 'card_mock',
                'currency': os.environ.get('STORE_CURRENCY', 'NGN')
            }
        }

    headers = {
        'Authorization': f'Bearer {secret_key}',
        'Content-Type': 'application/json'
    }

    try:
        response = requests.get(
            f'{PAYSTACK_BASE_URL}/transaction/verify/{reference}',
            headers=headers,
            timeout=15
        )
        return response.json()
    except Exception as e:
        return {
            'status': False,
            'message': f'Verification request failed: {str(e)}'
        }

def verify_webhook_signature(payload_bytes, signature_header):
    """
    Verifies the HMAC SHA512 signature sent in X-Paystack-Signature header.
    """
    secret_key = get_secret_key()
    if not secret_key or not signature_header:
        return False
    
    computed_signature = hmac.new(
        secret_key.encode('utf-8'),
        payload_bytes,
        hashlib.sha512
    ).hexdigest()
    
    return hmac.compare_digest(computed_signature, signature_header)

