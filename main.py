import asyncio, hashlib, json, logging, os, re, time
from pathlib import Path
from typing import Any
import httpx
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, ContextTypes, filters
import config

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("prime-vps-hub")
app = FastAPI()
bot_app: Application | None = None
DATA_PATH = Path(config.DATA_FILE)
DATA_PATH.parent.mkdir(parents=True, exist_ok=True)

def load_db():
    if not DATA_PATH.exists():
        return {"users": {}, "orders": {}, "settings": {"payment_numbers": config.PAYMENT_NUMBERS.copy(), "force_join": config.FORCE_JOIN_CHANNEL}, "ref_paid": []}
    try:
        return json.loads(DATA_PATH.read_text())
    except Exception:
        log.exception("Could not read JSON database")
        return {"users": {}, "orders": {}, "settings": {"payment_numbers": config.PAYMENT_NUMBERS.copy(), "force_join": config.FORCE_JOIN_CHANNEL}, "ref_paid": []}

db = load_db()
def save_db():
    tmp = DATA_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(db, ensure_ascii=False, indent=2))
    tmp.replace(DATA_PATH)

def is_admin(uid: int) -> bool:
    return int(uid) == int(config.ADMIN_ID)

def user_name(u):
    return (u.full_name or "Customer")[:80]

async def api_request(method: str, path: str, **kwargs):
    if not config.KIDSVPS_API_KEY or "PUT_KIDSVPS" in config.KIDSVPS_API_KEY:
        raise RuntimeError("KidsVPS API key is not configured in config.py")
    headers = {"Authorization": f"Bearer {config.KIDSVPS_API_KEY}", "Accept": "application/json"}
    headers.update(kwargs.pop("headers", {}))
    async with httpx.AsyncClient(timeout=35) as client:
        r = await client.request(method, config.KIDSVPS_BASE_URL + path, headers=headers, **kwargs)
        try: data = r.json()
        except Exception: data = {"raw": r.text[:500]}
        if r.status_code >= 400:
            raise RuntimeError(f"KidsVPS API HTTP {r.status_code}: {data.get('error', data)}")
        return data

def unwrap_list(data):
    if isinstance(data, list): return data
    if isinstance(data, dict):
        for k in ("packages", "data", "items", "results"):
            if isinstance(data.get(k), list): return data[k]
    return []

async def get_packages():
    data = await api_request("GET", "/packages")
    rows = unwrap_list(data)
    result = []
    for p in rows:
        if not isinstance(p, dict): continue
        name = p.get("name") or p.get("package") or p.get("id")
        if not name: continue
        cost = p.get("your_price", p.get("price", p.get("amount")))
        try: cost = float(cost)
        except (TypeError, ValueError): cost = None
        retail = config.RETAIL_PRICES.get(str(name), cost)
        if retail is None: continue
        result.append({"name": str(name), "price": float(retail), "cost": cost, "raw": p})
    return result

def main_menu(uid):
    rows = [[InlineKeyboardButton("🛒 Buy VPS", callback_data="buy"),
             InlineKeyboardButton("📦 My Orders", callback_data="orders")],
            [InlineKeyboardButton("💳 Payment Methods", callback_data="payments"),
             InlineKeyboardButton("👥 Referral", callback_data="referral")]]
    if is_admin(uid): rows.append([InlineKeyboardButton("⚙️ Admin Panel", callback_data="admin")])
    return InlineKeyboardMarkup(rows)

async def joined(uid, context):
    channel = db["settings"].get("force_join", "")
    if not channel: return True
    try:
        m = await context.bot.get_chat_member(channel, uid)
        return m.status in ("member", "administrator", "creator")
    except Exception:
        return False

async def send_home(update_or_query, context, text="Welcome to PRIME VPS HUB"):
    uid = update_or_query.effective_user.id if hasattr(update_or_query, "effective_user") else update_or_query.from_user.id
    target = update_or_query.message if hasattr(update_or_query, "message") and update_or_query.message else update_or_query
    await target.reply_text(text, reply_markup=main_menu(uid))

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    db["users"].setdefault(str(u.id), {"name": user_name(u), "joined": int(time.time()), "ref_by": None})
    if context.args and context.args[0].startswith("ref_"):
        try:
            ref = int(context.args[0][4:])
            if ref != u.id and db["users"][str(u.id)].get("ref_by") is None:
                db["users"][str(u.id)]["ref_by"] = ref
        except ValueError: pass
    save_db()
    if not await joined(u.id, context):
        ch = db["settings"].get("force_join", "")
        await update.message.reply_text(f"প্রথমে {ch} চ্যানেলে Join করুন, তারপর /start দিন।")
        return
    await update.message.reply_text(
        f"👋 Welcome to PRIME VPS HUB\n\nআপনার VPS অর্ডার, পেমেন্ট ও ডেলিভারি এখানে হবে।",
        reply_markup=main_menu(u.id))

async def admin_command(update, context):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ Access denied.")
        return
    await show_admin(update.effective_chat.id, context)

async def show_admin(chat_id, context):
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📥 Pending Payments", callback_data="adm_pending"),
         InlineKeyboardButton("⏳ Provisioning / Retry", callback_data="adm_provisioning")],
        [InlineKeyboardButton("📊 Stats", callback_data="adm_stats")],
        [InlineKeyboardButton("💳 Payment Numbers", callback_data="adm_paynums"),
         InlineKeyboardButton("📦 Packages", callback_data="adm_packages")],
        [InlineKeyboardButton("📢 Broadcast", callback_data="adm_broadcast"),
         InlineKeyboardButton("🔗 Force Join", callback_data="adm_force")],
        [InlineKeyboardButton("🔙 Main Menu", callback_data="home")]])
    await context.bot.send_message(chat_id, "⚙️ PRIME VPS HUB — Admin Panel", reply_markup=kb)

async def list_packages(chat_id, context):
    try: packages = await get_packages()
    except Exception as e:
        await context.bot.send_message(chat_id, f"API error: {e}")
        return
    if not packages:
        await context.bot.send_message(chat_id, "Provider package list পাওয়া যায়নি। API response / config যাচাই করুন।")
        return
    kb = [[InlineKeyboardButton(f"{p['name']} — ৳{p['price']:g}", callback_data=f"pkg:{p['name']}")] for p in packages]
    kb.append([InlineKeyboardButton("🔙 Back", callback_data="home")])
    await context.bot.send_message(chat_id, "আপনার VPS Package নির্বাচন করুন:", reply_markup=InlineKeyboardMarkup(kb))

async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid, chat_id, data = q.from_user.id, q.message.chat_id, q.data
    if data == "home":
        await q.message.reply_text("Main Menu", reply_markup=main_menu(uid))
    elif data == "buy":
        if not await joined(uid, context):
            await q.message.reply_text(f"আগে {db['settings'].get('force_join')} Join করুন।")
        else: await list_packages(chat_id, context)
    elif data.startswith("pkg:"):
        name = data[4:]
        try: packages = await get_packages()
        except Exception as e:
            await q.message.reply_text(f"API error: {e}"); return
        p = next((x for x in packages if x["name"] == name), None)
        if not p: await q.message.reply_text("Package পাওয়া যায়নি।"); return
        db["users"].setdefault(str(uid), {"name": user_name(q.from_user), "joined": int(time.time()), "ref_by": None})
        db["users"][str(uid)]["flow"] = {"step": "vps_name", "package": name, "price": p["price"]}
        save_db()
        await q.message.reply_text("আপনার VPS name পাঠান (ইংরেজি অক্ষর/সংখ্যা, 3–24 characters):")
    elif data == "orders":
        orders = [o for o in db["orders"].values() if o["user_id"] == uid]
        if not orders: await q.message.reply_text("এখনও কোনো অর্ডার নেই।")
        else:
            for o in orders[-10:]:
                await q.message.reply_text(f"Order #{o['id']}\nPackage: {o['package']}\nStatus: {o['status']}\nVPS: {o.get('vps_name','—')}")
    elif data == "payments":
        nums = db["settings"].get("payment_numbers", {})
        await q.message.reply_text("Manual Payment Numbers:\n" + "\n".join(f"{k}: {v}" for k,v in nums.items()))
    elif data == "referral":
        me = await context.bot.get_me()
        link = f"https://t.me/{me.username}?start=ref_{uid}"
        await q.message.reply_text(f"আপনার Referral Link:\n{link}\nপ্রতি সফল ডেলিভারিতে ৳{config.REFERRAL_REWARD} reward।")
    elif data == "admin" and is_admin(uid):
        await show_admin(chat_id, context)
    elif data.startswith("adm_") and is_admin(uid):
        await admin_callback(q, context, data)
    elif data.startswith("pay:"):
        oid = data.split(":",1)[1]
        o = db["orders"].get(oid)
        if not o or o["user_id"] != uid: return
        db["users"].setdefault(str(uid), {})["flow"] = {"step":"payment_txn","order_id":oid}
        save_db()
        nums = db["settings"].get("payment_numbers", {})
        await q.message.reply_text("নিচের নম্বরে Send Money করুন:\n" + "\n".join(f"{k}: {v}" for k,v in nums.items()) + "\n\nতারপর Sender Number এবং Transaction ID একসাথে পাঠান। উদাহরণ:\n017XXXXXXXX TXN123456")
    elif data.startswith("approve:") and is_admin(uid):
        oid = data.split(":",1)[1]
        await approve_order(oid, q, context)
    elif data.startswith("reject:") and is_admin(uid):
        oid = data.split(":",1)[1]
        o = db["orders"].get(oid)
        if o:
            o["status"] = "rejected"; save_db()
            await context.bot.send_message(o["user_id"], f"❌ Order #{oid} rejected. Admin-এর সাথে যোগাযোগ করুন।")
            await q.message.reply_text(f"Order #{oid} rejected.")
    else:
        await q.message.reply_text("এই অপশনটি আপনার জন্য উপলভ্য নয়।")

async def admin_callback(q, context, data):
    if data == "adm_pending":
        pending = [o for o in db["orders"].values() if o["status"] == "payment_submitted"]
        if not pending: await q.message.reply_text("কোনো pending payment নেই।"); return
        for o in pending:
            kb = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Approve & Create VPS", callback_data=f"approve:{o['id']}"),
                                       InlineKeyboardButton("❌ Reject", callback_data=f"reject:{o['id']}")]])
            await q.message.reply_text(f"Order #{o['id']}\nUser: {o['user_id']}\nPackage: {o['package']}\nVPS Name: {o['vps_name']}\nDomain: {o.get('domain') or 'Not provided'}\nAmount: ৳{o['price']}\nMethod: {o.get('method')}\nSender: {o.get('sender')}\nTxn: {o.get('txn')}", reply_markup=kb)
    elif data == "adm_provisioning":
        active = [o for o in db["orders"].values() if o["status"] in ("provisioning", "create_failed")]
        if not active:
            await q.message.reply_text("কোনো provisioning/retry order নেই।")
            return
        for o in active:
            kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔄 Check / Retry VPS", callback_data=f"approve:{o['id']}")]])
            await q.message.reply_text(f"Order #{o['id']}\nName: {o['vps_name']}\nPackage: {o['package']}\nStatus: {o['status']}\nError: {o.get('error', '—')}", reply_markup=kb)
    elif data == "adm_stats":
        await q.message.reply_text(f"Users: {len(db['users'])}\nOrders: {len(db['orders'])}\nPending: {sum(o['status']=='payment_submitted' for o in db['orders'].values())}")
    elif data == "adm_paynums":
        context.user_data["admin_input"] = "paynums"
        await q.message.reply_text("bKash, Nagad, Rocket নম্বর তিনটি comma দিয়ে পাঠান। উদাহরণ: 017...,018...,019...")
    elif data == "adm_packages":
        try:
            ps = await get_packages()
            await q.message.reply_text("Provider packages:\n" + "\n".join(f"{p['name']} — cost {p['cost']} / customer price {p['price']}" for p in ps))
        except Exception as e: await q.message.reply_text(f"API error: {e}")
    elif data == "adm_force":
        context.user_data["admin_input"] = "force"
        await q.message.reply_text("Force Join channel username পাঠান (যেমন @channel), বন্ধ করতে OFF লিখুন।")
    elif data == "adm_broadcast":
        context.user_data["admin_input"] = "broadcast"
        await q.message.reply_text("Broadcast message পাঠান।")

async def approve_order(oid, q, context):
    o = db["orders"].get(oid)
    if not o: await q.message.reply_text("Order not found."); return
    if o["status"] == "delivered":
        await q.message.reply_text("এই order আগেই delivered হয়েছে।"); return
    if o["status"] not in ("payment_submitted", "creating", "provisioning"):
        await q.message.reply_text(f"এই order approve করা যাবে না: {o['status']}"); return
    # Persist the in-progress state before the external charge/create call.
    o["status"] = "creating"; save_db()
    await q.message.reply_text("⏳ Payment manually approved. VPS create request পাঠানো হচ্ছে...")
    try:
        idem = f"prime-vps-order-{oid}"
        body = {"package": o["package"], "name": o["vps_name"]}
        if o.get("domain"): body["domain"] = o["domain"]
        if o.get("sender"): body["contact"] = o["sender"]
        created = await api_request("POST", "/vps", json=body, headers={"Idempotency-Key": idem})
        vps = created.get("vps", created)
        o["status"] = "provisioning"; o["provider_response"] = created; save_db()
        details = None
        for _ in range(12):
            await asyncio.sleep(5)
            try:
                details = await api_request("GET", "/vps/" + o["vps_name"])
                v = details.get("vps", details)
                status = str(v.get("status", "")).lower()
                if status in ("running", "active", "online"):
                    break
            except Exception as poll_error:
                log.warning("VPS polling: %s", poll_error)
        v = details.get("vps", details) if details else vps
        o["provider_details"] = details or created
        status = str(v.get("status", "")).lower()
        if status not in ("running", "active", "online"):
            o["status"] = "provisioning"; save_db()
            await context.bot.send_message(o["user_id"], f"✅ Payment approved. VPS creation started.\nOrder: #{oid}\nStatus: Provisioning\nVPS Name: {o['vps_name']}\nDetails ready হলে বট পাঠাবে।")
            await q.message.reply_text("VPS provisioning চলছে। কিছুক্ষণ পর order status/poll আবার পরীক্ষা করুন।")
            return
        await deliver_vps(o, v, context)
        await q.message.reply_text(f"✅ VPS #{oid} তৈরি ও ডেলিভারি হয়েছে।")
    except Exception as e:
        o["status"] = "create_failed"; o["error"] = str(e); save_db()
        await context.bot.send_message(config.ADMIN_ID, f"⚠️ VPS create failed for order #{oid}\n{e}\nRetry করলে একই Idempotency-Key ব্যবহৃত হবে।")
        await q.message.reply_text(f"⚠️ VPS তৈরি হয়নি: {e}\nOrder create_failed রাখা হয়েছে; balance/API ঠিক করে retry করুন।")

async def deliver_vps(o, v, context):
    o["status"] = "delivered"; o["delivered_at"] = int(time.time()); save_db()
    fields = [
        ("VPS Name", v.get("name") or o["vps_name"]),
        ("Domain", v.get("domain") or o.get("domain") or "—"),
        ("IP Address", v.get("ip") or v.get("ip_address") or v.get("ipv4") or "Provisioning/API response-এ নেই"),
        ("Username", v.get("username") or v.get("root_username") or "root"),
        ("Root Password", v.get("root_password") or v.get("password") or "API response-এ নেই"),
        ("SSH Port", v.get("port") or v.get("ssh_port") or "22"),
        ("Panel URL", v.get("panel_url") or "—"),
        ("Package", v.get("package") or o["package"]),
        ("Status", v.get("status") or "running"),
        ("Expiry", v.get("expires_at") or v.get("expiry") or "—"),
    ]
    msg = "🎉 PRIME VPS HUB — VPS DELIVERY\n\n" + "\n".join(f"{k}: {val}" for k,val in fields) + f"\n\nOrder ID: #{o['id']}\nPassword গোপন রাখুন।"
    await context.bot.send_message(o["user_id"], msg)
    # Referral reward only once after successful delivery.
    ref = db["users"].get(str(o["user_id"]), {}).get("ref_by")
    if ref and str(o["id"]) not in db.get("ref_paid", []):
        db["ref_paid"].append(str(o["id"]))
        db["users"].setdefault(str(ref), {}).setdefault("ref_balance", 0)
        db["users"][str(ref)]["ref_balance"] += config.REFERRAL_REWARD
        save_db()
        await context.bot.send_message(ref, f"🎁 Referral reward ৳{config.REFERRAL_REWARD} যোগ হয়েছে।")

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid, text = update.effective_user.id, update.message.text.strip()
    if is_admin(uid) and context.user_data.get("admin_input"):
        mode = context.user_data.pop("admin_input")
        if mode == "paynums":
            parts = [x.strip() for x in text.split(",")]
            if len(parts) != 3: await update.message.reply_text("তিনটি নম্বর comma দিয়ে পাঠান।"); return
            db["settings"]["payment_numbers"] = dict(zip(("bKash","Nagad","Rocket"), parts)); save_db()
            await update.message.reply_text("Payment numbers updated.")
        elif mode == "force":
            db["settings"]["force_join"] = "" if text.upper() == "OFF" else text
            save_db(); await update.message.reply_text("Force Join updated.")
        elif mode == "broadcast":
            sent = 0
            for user_id in list(db["users"]):
                try: await context.bot.send_message(int(user_id), text); sent += 1
                except Exception: pass
            await update.message.reply_text(f"Broadcast sent: {sent}")
        return
    user = db["users"].setdefault(str(uid), {"name": user_name(update.effective_user), "joined": int(time.time()), "ref_by": None})
    flow = user.get("flow")
    if not flow:
        await update.message.reply_text("Menu থেকে একটি অপশন বেছে নিন।", reply_markup=main_menu(uid)); return
    if flow["step"] == "vps_name":
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{2,23}", text):
            await update.message.reply_text("VPS name 3–24 characters; English letters, numbers, hyphen ব্যবহার করুন।"); return
        flow["vps_name"] = text.lower()
        flow["step"] = "domain"
        await update.message.reply_text("Domain দিন (না থাকলে SKIP লিখুন):")
    elif flow["step"] == "domain":
        domain = "" if text.upper() == "SKIP" else text.lower()
        if domain and (len(domain) > 253 or not re.fullmatch(r"(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(\.([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?))+", domain)):
            await update.message.reply_text("সঠিক domain দিন অথবা SKIP লিখুন।"); return
        flow["domain"] = domain; flow["step"] = "method"
        nums = db["settings"].get("payment_numbers", {})
        kb = [[InlineKeyboardButton(k, callback_data=f"method:{k}")] for k in nums]
        await update.message.reply_text("Payment method নির্বাচন করুন:", reply_markup=InlineKeyboardMarkup(kb))
        # Save temporary flow; method callback handled below.
    elif flow["step"] == "payment_txn":
        parts = text.split()
        if len(parts) < 2:
            await update.message.reply_text("Sender Number এবং Transaction ID একসাথে দিন।"); return
        oid = flow["order_id"]; o = db["orders"].get(oid)
        if not o: await update.message.reply_text("Order পাওয়া যায়নি।"); return
        o["sender"], o["txn"] = parts[0], parts[1]
        o["status"] = "payment_submitted"
        user.pop("flow", None); save_db()
        await update.message.reply_text(f"✅ Payment details submitted. Order #{oid} — Admin যাচাই করবেন।")
        await context.bot.send_message(config.ADMIN_ID, f"💳 Payment submitted\nOrder #{oid}\nUser: {uid}\nMethod: {o['method']}\nSender: {o['sender']}\nTxn: {o['txn']}\nAmount: ৳{o['price']}\n/admin থেকে Pending Payments দেখুন।")

async def method_callback(update, context):
    q = update.callback_query; await q.answer()
    uid = q.from_user.id
    if not q.data.startswith("method:"): return
    user = db["users"].get(str(uid), {}); flow = user.get("flow")
    if not flow or flow.get("step") != "method": return
    method = q.data.split(":",1)[1]
    oid = str(int(time.time() * 1000))
    db["orders"][oid] = {"id": oid, "user_id": uid, "package": flow["package"], "price": flow["price"], "vps_name": flow["vps_name"], "domain": flow.get("domain",""), "method": method, "status": "awaiting_payment", "created_at": int(time.time())}
    flow.clear(); flow.update({"step":"payment_txn","order_id":oid})
    save_db()
    number = db["settings"].get("payment_numbers", {}).get(method, "Admin-এর সাথে যোগাযোগ করুন")
    await q.message.reply_text(f"Order #{oid}\nAmount: ৳{db['orders'][oid]['price']:g}\n{method}: {number}\n\nSend Money করে Sender Number + Transaction ID পাঠান।")

async def orders_command(update, context):
    await update.message.reply_text("Menu থেকে My Orders দেখুন।", reply_markup=main_menu(update.effective_user.id))

async def post_init(application):
    global bot_app
    bot_app = application
    await application.bot.set_webhook(
        url=f"{config.PUBLIC_BASE_URL.rstrip('/')}/telegram/webhook/{config.WEBHOOK_SECRET}",
        secret_token=config.WEBHOOK_SECRET,
        drop_pending_updates=False)
    log.info("Telegram webhook configured")

async def post_shutdown(application):
    await application.bot.delete_webhook(drop_pending_updates=False)

def build_app():
    application = Application.builder().token(config.BOT_TOKEN).post_init(post_init).post_shutdown(post_shutdown).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("admin", admin_command))
    application.add_handler(CommandHandler("orders", orders_command))
    application.add_handler(CallbackQueryHandler(method_callback, pattern=r"^method:"))
    application.add_handler(CallbackQueryHandler(callback))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    return application

@app.on_event("startup")
async def startup():
    global bot_app
    if not config.BOT_TOKEN or "PUT_TELEGRAM" in config.BOT_TOKEN:
        log.warning("Set BOT_TOKEN in config.py before using the bot")
        return
    bot_app = build_app()
    await bot_app.initialize()
    await bot_app.start()
    await bot_app.bot.set_webhook(
        url=f"{config.PUBLIC_BASE_URL.rstrip('/')}/telegram/webhook/{config.WEBHOOK_SECRET}",
        secret_token=config.WEBHOOK_SECRET,
        drop_pending_updates=False)

@app.on_event("shutdown")
async def shutdown():
    if bot_app:
        await bot_app.stop()
        await bot_app.shutdown()

@app.post("/telegram/webhook/{secret}")
async def telegram_webhook(secret: str, request: Request):
    if secret != config.WEBHOOK_SECRET:
        raise HTTPException(403, "Forbidden")
    if not bot_app: raise HTTPException(503, "Bot not ready")
    payload = await request.json()
    update = Update.de_json(payload, bot_app.bot)
    await bot_app.process_update(update)
    return JSONResponse({"ok": True})

@app.get("/")
async def health():
    return {"ok": True, "service": "PRIME VPS HUB Bot", "mini_app": False}
