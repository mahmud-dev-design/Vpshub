# PRIME VPS HUB - Bot only configuration
BOT_TOKEN = "PUT_TELEGRAM_BOT_TOKEN_HERE"
ADMIN_ID = 123456789
ADMIN_USERNAME = "your_admin_username"

# KidsVPS Reseller API
KIDSVPS_BASE_URL = "https://api.reseller.wabsite.top/v1"
KIDSVPS_API_KEY = "PUT_KIDSVPS_RESELLER_API_KEY_HERE"

# Telegram webhook. Keep this secret private.
WEBHOOK_SECRET = "CHANGE_TO_A_LONG_RANDOM_SECRET"
PUBLIC_BASE_URL = "https://prime-vps-hub-24u6.onrender.com"

# Payment is MANUAL. Admin must verify the transaction before approval.
PAYMENT_NUMBERS = {
    "bKash": "017XXXXXXXX",
    "Nagad": "017XXXXXXXX",
    "Rocket": "017XXXXXXXX",
}

# Customer-facing prices in BDT. Keys must exactly match KidsVPS package names.
# Leave {} to use the provider's your_price as the displayed price.
RETAIL_PRICES = {}

REFERRAL_REWARD = 2
FORCE_JOIN_CHANNEL = ""  # Example: "@yourchannel"; leave empty to disable
CURRENCY = "৳"
DATA_FILE = "data/store.json"
