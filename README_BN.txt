PRIME VPS HUB — TELEGRAM BOT ONLY

কোনো Mini App বা Admin Website নেই।
User /start এবং Admin /admin ব্যবহার করবে।

SETUP
1) ZIP extract করে GitHub repo-তে ফাইলগুলো upload/replace করুন।
2) config.py-তে BOT_TOKEN, ADMIN_ID, ADMIN_USERNAME, KIDSVPS_API_KEY,
   WEBHOOK_SECRET, PUBLIC_BASE_URL এবং PAYMENT_NUMBERS বসান।
3) RETAIL_PRICES-এ provider package name অনুযায়ী customer price দিন।
   উদাহরণ: {"99VPS": 120, "179VPS": 180}
   {} রাখলে API-এর your_price-ই customer price হবে।
4) Render-এ Web Service deploy করুন:
   Build: pip install -r requirements.txt
   Start: uvicorn main:app --host 0.0.0.0 --port $PORT
5) BotFather-এ bot username সঠিক রাখুন। Webhook startup-এ নিজে configure হবে।

FLOW
User package -> VPS name -> optional domain -> payment method ->
manual Send Money -> sender number + transaction ID ->
Admin /admin -> Pending Payments -> Approve & Create VPS ->
KidsVPS API -> poll status -> details delivered.

KIDSVPS API
- Authorization: Bearer <KIDSVPS_API_KEY>
- POST /v1/vps with package, name, optional domain/contact
- Idempotency-Key: prime-vps-order-<order id>
- GET /v1/vps/{name} polls details/status

IMPORTANT
- Payment is NOT auto-verified. Admin must independently verify payment.
- Approval triggers an actual VPS purchase and deducts reseller API balance.
- Keep enough KidsVPS reseller balance before approving.
- API package names must match exactly. The bot fetches packages from GET /v1/packages.
- API may return provisioning first. Current code polls for about 60 seconds; if not running,
  it leaves status provisioning and informs the user/admin. Do not approve the same order as a
  new order. The idempotency key is stable for retries.
- JSON storage on Render Free may be lost on restart/redeploy. Use a persistent disk or
  external database for production. Keep one instance/worker.
- Do not share config.py, bot token, API key, webhook secret, or VPS passwords publicly.
- Before replacing the existing Render service, back up the current repository. Same URL means
  the existing live app will be replaced by this bot-only version.
