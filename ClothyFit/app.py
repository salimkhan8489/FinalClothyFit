from flask import (
    Flask, render_template, request, redirect,
    url_for, session, flash, jsonify, abort
)
import json
import re
import secrets
import time
from pathlib import Path
from functools import wraps
import uuid
import os
import logging
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import smtplib
import ssl
import urllib.parse
import urllib.request
import urllib.error
from email.message import EmailMessage
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
from flask import send_file, render_template_string
from werkzeug.utils import secure_filename

try:
    from pymongo import MongoClient, ReturnDocument
except ImportError:
    MongoClient = None
    ReturnDocument = None

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # Environment variables can also be configured by the host directly.


# =========================================================
# APP CONFIGURATION
# =========================================================

app = Flask(__name__)
# Production secrets and credentials must be supplied through environment variables.
app.secret_key = os.environ.get("GENFIT_SECRET_KEY", "dev-only-change-this-secret")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("GENFIT_HTTPS", "0") == "1",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 8,
)

BASE_DIR = Path(__file__).resolve().parent

PRODUCTS_FILE = BASE_DIR / "products.json"
SETTINGS_FILE = BASE_DIR / "site_settings.json"
CUSTOMERS_FILE = BASE_DIR / "customers.json"
ORDERS_FILE = BASE_DIR / "orders.json"

UPLOAD_FOLDER = BASE_DIR / "static" / "uploads"
UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
ALLOWED_VIDEO_EXTENSIONS = {"mp4", "webm"}
REVIEWS_FILE = BASE_DIR / "reviews.json"
VIDEOS_FILE = BASE_DIR / "videos.json"
VIDEO_UPLOAD_FOLDER = UPLOAD_FOLDER / "videos"
VIDEO_UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
ALLOWED_SIZES = ["S", "M", "L", "XL", "XXL", "28", "30", "32", "34", "36", "38", "40"]

app.config["UPLOAD_FOLDER"] = str(UPLOAD_FOLDER)
# A single video may be up to 500 MB. Leave headroom for multipart overhead and
# multiple image files; each image is separately limited to 100 MB below.
MAX_IMAGE_BYTES = 100 * 1024 * 1024
MAX_VIDEO_BYTES = 500 * 1024 * 1024
app.config["MAX_CONTENT_LENGTH"] = 650 * 1024 * 1024

@app.errorhandler(413)
def upload_too_large(_error):
    flash("Upload is too large. Images are limited to 100 MB each and videos to 500 MB.")
    return redirect(request.referrer or url_for("admin")), 413

# MongoDB is the production datastore. JSON remains a local-development fallback
# so an unconfigured clone can still be opened without silently losing data.
MONGO_URI = os.environ.get("MONGODB_URI", "").strip()
MONGO_DB_NAME = os.environ.get("MONGODB_DATABASE", "genfit")
_mongo_client = None
_mongo_db = None

def mongo_db():
    global _mongo_client, _mongo_db
    if not MONGO_URI or MongoClient is None:
        return None
    if _mongo_db is None:
        _mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000,
                                    connectTimeoutMS=5000, tz_aware=True, tls=True if MONGO_URI.startswith("mongodb+srv://") else None)
        _mongo_db = _mongo_client[MONGO_DB_NAME]
        _mongo_client.admin.command("ping")
    return _mongo_db

def _mongo_get_list(collection_name, key_field="_id"):
    db = mongo_db()
    if db is None:
        return None
    docs = list(db[collection_name].find({}, {"_id": 0}))
    return docs

def _mongo_replace_list(collection_name, values, key_field):
    db = mongo_db()
    if db is None:
        return False
    collection = db[collection_name]
    docs = []
    for index, value in enumerate(values):
        item = dict(value)
        item["_id"] = str(item.get(key_field) or item.get("id") or index)
        docs.append(item)
        collection.replace_one({"_id": item["_id"]}, item, upsert=True)
    keep_ids = [item["_id"] for item in docs]
    if keep_ids:
        collection.delete_many({"_id": {"$nin": keep_ids}})
    else:
        collection.delete_many({})
    return True

def _mongo_get_document(collection_name, doc_id="main"):
    db = mongo_db()
    return db[collection_name].find_one({"_id": doc_id}) if db is not None else None

def _mongo_save_document(collection_name, data, doc_id="main"):
    db = mongo_db()
    if db is None:
        return False
    db[collection_name].replace_one({"_id": doc_id}, {"_id": doc_id, **data}, upsert=True)
    return True

def file_size_bytes(file_storage):
    try:
        stream = file_storage.stream
        current = stream.tell()
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(current)
        return size
    except Exception:
        return 0


_local_otp_challenges = {}


def _otp_digest(otp):
    return hmac.new(str(app.secret_key).encode(), str(otp).encode(), hashlib.sha256).hexdigest()


def store_otp_challenge(challenge_id, otp, channel, destination):
    now = datetime.now(timezone.utc)
    challenge = {
        "_id": str(challenge_id),
        "otp_hash": _otp_digest(otp),
        "attempts": 0,
        "channel": channel,
        "destination": destination,
        "created_at": now,
        "expires_at": now + timedelta(seconds=OTP_EXPIRY_SECONDS),
    }
    db = mongo_db()
    if db is not None:
        collection = db["otp_challenges"]
        collection.create_index("expires_at", expireAfterSeconds=0)
        collection.replace_one({"_id": str(challenge_id)}, challenge, upsert=True)
    else:
        _local_otp_challenges[str(challenge_id)] = challenge


def get_otp_challenge(challenge_id):
    db = mongo_db()
    if db is not None:
        return db["otp_challenges"].find_one({"_id": str(challenge_id)})
    return _local_otp_challenges.get(str(challenge_id))


def update_otp_attempts(challenge_id, attempts):
    db = mongo_db()
    if db is not None:
        db["otp_challenges"].update_one({"_id": str(challenge_id)}, {"$set": {"attempts": attempts}})
    elif str(challenge_id) in _local_otp_challenges:
        _local_otp_challenges[str(challenge_id)]["attempts"] = attempts


def clear_otp_challenge(challenge_id):
    db = mongo_db()
    if db is not None:
        db["otp_challenges"].delete_one({"_id": str(challenge_id)})
    else:
        _local_otp_challenges.pop(str(challenge_id), None)


def send_msg91_otp(mobile, otp):
    """Send a generated OTP using the MSG91 OTP API and an approved template."""
    authkey = os.environ.get("MSG91_AUTHKEY", "").strip()
    template_id = os.environ.get("MSG91_TEMPLATE_ID", "").strip()
    if not authkey or not template_id:
        return False, "MSG91 is not configured. Add MSG91_AUTHKEY and MSG91_TEMPLATE_ID."

    params = urllib.parse.urlencode({
        "template_id": template_id,
        "mobile": "91" + mobile,
        "otp": otp,
        "otp_length": "6",
        "otp_expiry": str(max(1, OTP_EXPIRY_SECONDS // 60)),
    })
    req = urllib.request.Request(
        "https://control.msg91.com/api/v5/otp?" + params,
        data=b"{}",
        headers={"authkey": authkey, "Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            payload = response.read().decode("utf-8", errors="replace")
            if response.status < 200 or response.status >= 300:
                app.logger.warning("MSG91 returned HTTP %s", response.status)
                return False, "SMS provider could not send the OTP. Please try again."
            try:
                result = json.loads(payload)
            except json.JSONDecodeError:
                result = {}
            if str(result.get("type", "success")).lower() not in {"success", ""}:
                app.logger.warning("MSG91 rejected an OTP request: %s", result.get("message", "provider error"))
                return False, "SMS provider could not send the OTP. Please try again."
            return True, "OTP sent by SMS."
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        app.logger.warning("MSG91 OTP delivery failed: %s", exc)
        return False, "SMS delivery is temporarily unavailable. Please try again."


def send_email_otp(recipient, otp):
    """Send a branded plain-text/HTML verification email using configured SMTP."""
    host = os.environ.get("SMTP_HOST", "").strip()
    username = os.environ.get("SMTP_USERNAME", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "")
    sender = os.environ.get("SMTP_FROM_EMAIL", username).strip()
    port = safe_int(os.environ.get("SMTP_PORT", "587"), 587)
    if not host or not username or not password or not sender:
        return False, "Email OTP is not configured. Add the SMTP settings first."

    message = EmailMessage()
    message["Subject"] = "Your GenFit verification code"
    message["From"] = sender
    message["To"] = recipient
    message.set_content(
        f"Your GenFit verification code is {otp}. It expires in 5 minutes. "
        "Do not share this code with anyone. If you did not request it, ignore this email."
    )
    message.add_alternative(
        "<div style='font-family:Arial,sans-serif;color:#4B3328;max-width:520px;margin:auto;padding:28px;'>"
        "<h2 style='letter-spacing:2px;'>GENFIT</h2><h3>Your verification code</h3>"
        f"<p style='font-size:30px;font-weight:bold;letter-spacing:8px;color:#4B3328;'>{otp}</p>"
        "<p>This code expires in <b>5 minutes</b>. Do not share it with anyone.</p>"
        "<p>If you did not request this code, you can safely ignore this email.</p></div>",
        subtype="html",
    )
    try:
        context = ssl.create_default_context()
        if os.environ.get("SMTP_USE_SSL", "0") == "1":
            with smtplib.SMTP_SSL(host, port, context=context, timeout=15) as server:
                server.login(username, password)
                server.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=15) as server:
                server.ehlo()
                server.starttls(context=context)
                server.ehlo()
                server.login(username, password)
                server.send_message(message)
        return True, "OTP sent to your email address."
    except (smtplib.SMTPException, OSError) as exc:
        app.logger.warning("Email OTP delivery failed: %s", exc)
        return False, "Email delivery is temporarily unavailable. Please try again."


def find_customer_mobile_by_email(email):
    normalized = str(email or "").strip().casefold()
    if not normalized:
        return None
    for mobile, customer in get_customers().items():
        if str(customer.get("email", "")).strip().casefold() == normalized:
            return mobile
    return None


def issue_customer_otp(channel, destination, mobile):
    challenge_id = f"{channel}:{destination}"
    previous = get_otp_challenge(challenge_id)
    previous_created = (previous or {}).get("created_at")
    if previous_created:
        if previous_created.tzinfo is None:
            previous_created = previous_created.replace(tzinfo=timezone.utc)
        elapsed = (datetime.now(timezone.utc) - previous_created).total_seconds()
        if elapsed < OTP_RESEND_COOLDOWN_SECONDS:
            flash(f"Please wait {int(OTP_RESEND_COOLDOWN_SECONDS - elapsed)} seconds before requesting another OTP.")
            return False

    otp = str(secrets.randbelow(900000) + 100000)
    if channel == "sms":
        delivered, message = send_msg91_otp(mobile, otp)
    else:
        delivered, message = send_email_otp(destination, otp)

    demo_allowed = os.environ.get("GENFIT_ALLOW_DEMO_OTP", "0") == "1"
    if not delivered and demo_allowed:
        flash(f"LOCAL TEST OTP (do not use in production): {otp}")
        delivered = True
        message = "Local testing mode: OTP is shown in this message."
    if not delivered:
        flash(message)
        return False

    store_otp_challenge(challenge_id, otp, channel, destination)
    session["pending_otp_id"] = challenge_id
    session["pending_customer_mobile"] = mobile
    session["pending_otp_channel"] = channel
    session["pending_otp_destination"] = destination
    flash(message)
    return True


@app.context_processor
def inject_genfit_nav_context():
    return {"categories": get_categories()}

ADMIN_USERNAME = os.environ.get("GENFIT_ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("GENFIT_ADMIN_PASSWORD", "")
BUSINESS_RETURN_PASSWORD = os.environ.get("BUSINESS_RETURN_PASSWORD", "").strip()
BUSINESS_RETURN_IDLE_SECONDS = 15 * 60
if not ADMIN_PASSWORD:
    # Keep local development usable without silently shipping a known password.
    ADMIN_PASSWORD = secrets.token_urlsafe(18)
    logging.warning("GENFIT_ADMIN_PASSWORD is unset. Temporary admin password: %s", ADMIN_PASSWORD)


OTP_EXPIRY_SECONDS = 300
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN_SECONDS = 45

ORDER_STATUSES = [
    "Payment Pending",
    "Confirmed",
    "Processing",
    "Packed",
    "Shipped",
    "Out for Delivery",
    "Delivered",
    "RTO Initiated",
    "RTO In Transit",
    "RTO Delivered",
    "RTO Received & Checked",
    "Cancelled"
]

DEFAULT_CATEGORIES = [
    "Premium T-Shirts",
    "Bonkers Corner Men Relaxed Fit Cotton Track",
    "Baggy Slim Fit Pants",
    "Henley T-Shirts"
]


# =========================================================
# GENERAL HELPERS
# =========================================================

def safe_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def safe_float(value, default=0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def make_variant_id(color):
    value = re.sub(
        r"[^a-z0-9]+",
        "-",
        str(color).strip().lower()
    ).strip("-")

    return value or uuid.uuid4().hex[:10]


def allowed_file(filename):
    return (
        bool(filename)
        and "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


def upload_banner_image(file, prefix):
    if not file or not file.filename:
        return None

    if not allowed_file(file.filename):
        return None
    if file_size_bytes(file) > MAX_IMAGE_BYTES:
        return None

    extension = file.filename.rsplit(".", 1)[1].lower()
    filename = f"{prefix}-{uuid.uuid4().hex}.{extension}"

    file.save(UPLOAD_FOLDER / filename)
    return filename


def get_uploaded_images():
    files = request.files.getlist("images")

    return [
        file for file in files
        if file and file.filename.strip()
    ]


def get_next_product_id(products):
    if not products:
        return 1

    return max(
        safe_int(product.get("id", 0))
        for product in products
    ) + 1


def calculate_selling_price(mrp, discount):
    return round(mrp - (mrp * discount / 100), 2)


def calculate_discount(mrp, selling_price):
    if mrp <= 0:
        return 0

    discount = ((mrp - selling_price) / mrp) * 100
    return round(max(0, min(100, discount)), 2)


def get_stock_status(product):
    stock = safe_int(product.get("stock", 0))

    if stock == 0:
        return "Out of Stock"

    if stock <= 5:
        return "Low Stock"

    return "Available"


def get_size_stock_from_form(sizes):
    size_stock = {}

    for size in sizes:
        stock = request.form.get(f"stock_{size}", type=int)

        if stock is None or stock < 0:
            return None

        size_stock[size] = stock

    return size_stock


def save_json_file(file_path, data):
    """Save JSON safely using UTF-8."""
    with open(file_path, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=4, ensure_ascii=False)


# =========================================================
# CUSTOMER STORAGE
# =========================================================

def get_customers():
    docs = _mongo_get_list("customers")
    if docs is not None:
        return {
            str(item.get("customer_id") or item.get("mobile")): item
            for item in docs
            if item.get("customer_id") or item.get("mobile")
        }
    try:
        with open(CUSTOMERS_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
        if isinstance(data, dict):
            customers = data.get("customers", {})
            return customers if isinstance(customers, dict) else {}
        return {}
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_customers(customers):
    # customer_id is the login identity: a verified mobile number OR email identity.
    # Existing mobile-based customer records are migrated in place on next save.
    records = []
    for identity, customer in customers.items():
        item = dict(customer)
        item["customer_id"] = str(item.get("customer_id") or identity)
        records.append(item)
    if _mongo_replace_list("customers", records, "customer_id"):
        return
    save_json_file(CUSTOMERS_FILE, {"customers": customers})


def get_current_customer():
    mobile = session.get("customer_mobile")

    if not mobile:
        return None

    customers = get_customers()
    return customers.get(mobile)


def customer_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if not session.get("customer_mobile"):
            flash("Please login to continue.")
            return redirect(url_for("customer_login", next=request.full_path.rstrip("?")))

        return function(*args, **kwargs)

    return wrapper


def normalize_mobile(mobile):
    mobile = re.sub(r"\D", "", str(mobile or ""))

    if len(mobile) == 12 and mobile.startswith("91"):
        mobile = mobile[2:]

    if len(mobile) != 10 or not mobile.isdigit():
        return None

    if mobile[0] not in "6789":
        return None

    return mobile


# =========================================================
# ORDER STORAGE
# =========================================================

def get_orders():
    docs = _mongo_get_list("orders")
    if docs is not None:
        return docs
    try:
        with open(ORDERS_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
        if isinstance(data, dict):
            orders = data.get("orders", [])
            return orders if isinstance(orders, list) else []
        if isinstance(data, list):
            return data
        return []
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def save_orders(orders):
    if _mongo_replace_list("orders", orders, "order_id"):
        return
    save_json_file(ORDERS_FILE, {"orders": orders})


def generate_order_id():
    return "GF" + time.strftime("%y%m%d") + uuid.uuid4().hex[:6].upper()


def get_customer_orders(mobile):
    orders = [
        order for order in get_orders()
        if str(order.get("customer_mobile", "")) == str(mobile)
    ]

    return sorted(
        orders,
        key=lambda item: item.get("created_at", ""),
        reverse=True
    )




# PRODUCT SIZE CHARTS
SIZE_CHART_ORDER = ["S", "M", "L", "XL", "XXL"]
SIZE_CHART_TYPES = {
    "tops": {"label": "T-shirts / Henley / Shirts", "fields": [("chest", "Chest"), ("shoulder", "Shoulder"), ("length", "Length")], "defaults": {"S": [96,42,68], "M": [102,44,70], "L": [108,46,72], "XL": [114,48,74], "XXL": [120,50,76]}},
    "hoodie": {"label": "Hoodies / Sweatshirts", "fields": [("chest", "Chest"), ("shoulder", "Shoulder"), ("length", "Length")], "defaults": {"S": [102,44,66], "M": [108,46,68], "L": [114,48,70], "XL": [120,50,72], "XXL": [126,52,74]}},
    "bottoms": {"label": "Pants / Track Pants / Jeans", "fields": [("waist", "Waist"), ("hip", "Hip"), ("length", "Length")], "defaults": {"S": [72,96,98], "M": [77,101,100], "L": [82,106,102], "XL": [87,111,104], "XXL": [92,116,106]}}
}

def infer_size_chart_type(category_name):
    value = str(category_name or "").casefold()
    if any(word in value for word in ("pant", "trouser", "jean", "track", "jogger", "short")): return "bottoms"
    if any(word in value for word in ("hoodie", "sweatshirt", "sweater")): return "hoodie"
    return "tops"

def default_size_chart(category_name="", chart_type=None):
    chart_type = chart_type if chart_type in SIZE_CHART_TYPES else infer_size_chart_type(category_name)
    config = SIZE_CHART_TYPES[chart_type]
    rows = {size: {field[0]: config["defaults"][size][i] for i, field in enumerate(config["fields"])} for size in SIZE_CHART_ORDER}
    return {"type": chart_type, "unit": "cm", "measurements": [f[0] for f in config["fields"]], "rows": rows}

def normalize_size_chart(raw_chart, category_name=""):
    if not isinstance(raw_chart, dict): return default_size_chart(category_name)
    chart_type = raw_chart.get("type") if raw_chart.get("type") in SIZE_CHART_TYPES else infer_size_chart_type(category_name)
    template = default_size_chart(category_name, chart_type)
    incoming_rows = raw_chart.get("rows") if isinstance(raw_chart.get("rows"), dict) else {}
    for size in SIZE_CHART_ORDER:
        incoming = incoming_rows.get(size, {}) if isinstance(incoming_rows.get(size, {}), dict) else {}
        for field in template["measurements"]:
            value = incoming.get(field, template["rows"][size].get(field))
            if value in ("", None, "-"): template["rows"][size][field] = None
            else:
                try:
                    number = float(value); template["rows"][size][field] = round(number, 2) if 0 <= number <= 500 else None
                except (TypeError, ValueError): template["rows"][size][field] = None
    return template

def parse_size_chart_form(raw_json, category_name="", fallback=None):
    if not raw_json: return normalize_size_chart(fallback, category_name) if fallback else default_size_chart(category_name)
    try: parsed = json.loads(raw_json)
    except (TypeError, ValueError): raise ValueError("Size chart data is invalid. Please review the measurements and try again.")
    if not isinstance(parsed, dict): raise ValueError("Size chart data is invalid.")
    return normalize_size_chart(parsed, category_name)


# =========================================================
# PRODUCT VARIANT HELPERS
# =========================================================

def normalize_product_variants(product):
    """
    Supports old single-colour products and new multi-colour products.
    """

    raw_variants = product.get("variants")

    if isinstance(raw_variants, list) and raw_variants:
        variants = []

        for original in raw_variants:
            if not isinstance(original, dict):
                continue

            variant = dict(original)

            color = str(
                variant.get("color", "")
            ).strip() or "Default"

            images = variant.get("images", [])

            if not isinstance(images, list):
                images = []

            images = [
                str(image).strip()
                for image in images
                if image and str(image).strip()
            ]

            if not images and variant.get("image"):
                images = [variant["image"]]

            sizes = variant.get("sizes", [])

            if not isinstance(sizes, list):
                sizes = []

            sizes = [
                str(size).strip().upper()
                for size in sizes
                if str(size).strip()
            ]

            old_size_stock = variant.get("size_stock", {})

            if not isinstance(old_size_stock, dict):
                old_size_stock = {}

            size_stock = {}

            for size in sizes:
                size_stock[size] = max(
                    0,
                    safe_int(old_size_stock.get(size, 0))
                )

            stock = sum(size_stock.values())

            if not sizes:
                stock = max(0, safe_int(variant.get("stock", 0)))

            variant["id"] = str(
                variant.get("id") or make_variant_id(color)
            )
            variant["color"] = color
            variant["color_hex"] = str(
                variant.get("color_hex", "#A4B99A")
            )
            variant["images"] = images
            variant["image"] = images[0] if images else ""
            variant["sizes"] = sizes
            variant["size_stock"] = size_stock
            variant["stock"] = stock

            variants.append(variant)

        if variants:
            return variants

    color = str(product.get("color", "")).strip() or "Default"

    images = product.get("images", [])

    if not isinstance(images, list):
        images = []

    images = [
        str(image).strip()
        for image in images
        if image and str(image).strip()
    ]

    if not images and product.get("image"):
        images = [product["image"]]

    sizes = product.get("sizes", [])

    if not isinstance(sizes, list):
        sizes = []

    sizes = [
        str(size).strip().upper()
        for size in sizes
        if str(size).strip()
    ]

    old_size_stock = product.get("size_stock", {})

    if not isinstance(old_size_stock, dict):
        old_size_stock = {}

    size_stock = {
        size: max(0, safe_int(old_size_stock.get(size, 0)))
        for size in sizes
    }

    stock = (
        sum(size_stock.values())
        if sizes
        else max(0, safe_int(product.get("stock", 0)))
    )

    return [{
        "id": make_variant_id(color),
        "color": color,
        "color_hex": "#A4B99A",
        "images": images,
        "image": images[0] if images else "",
        "sizes": sizes,
        "size_stock": size_stock,
        "stock": stock
    }]


def sync_product_from_variants(product, variants):
    """
    Stores variants and mirrors the first variant into old fields.
    """

    if not variants:
        return product

    product["variants"] = variants

    first = variants[0]

    product["color"] = first.get("color", "")
    product["images"] = list(first.get("images", []))
    product["image"] = (
        product["images"][0]
        if product["images"]
        else ""
    )
    product["sizes"] = list(first.get("sizes", []))
    product["size_stock"] = dict(first.get("size_stock", {}))

    product["stock"] = sum(
        safe_int(variant.get("stock", 0))
        for variant in variants
    )

    return product


def process_variant_form(raw_json, existing_variants=None):
    """Process multi-colour product form data and image ordering."""

    try:
        submitted = json.loads(raw_json)
    except (TypeError, json.JSONDecodeError):
        return None, "Invalid colour variant data."

    if not isinstance(submitted, list) or not submitted:
        return None, "Please add at least one colour variant."

    existing_variants = existing_variants or []

    existing_by_id = {
        str(variant.get("id", "")): variant
        for variant in existing_variants
    }

    existing_by_color = {
        str(variant.get("color", "")).casefold(): variant
        for variant in existing_variants
    }

    processed = []
    used_ids = set()

    for variant_index, item in enumerate(submitted):

        if not isinstance(item, dict):
            return None, "Invalid colour variant details."

        color = str(item.get("color", "")).strip()

        if not color:
            return None, "Every variant must have a colour name."

        color_hex = str(
            item.get("color_hex", "#A4B99A")
        ).strip()

        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color_hex):
            return None, f"Invalid colour code for {color}."

        sizes = item.get("sizes", [])

        if not isinstance(sizes, list) or not sizes:
            return None, f"Select at least one size for {color}."

        sizes = list(dict.fromkeys(
            str(size).strip().upper()
            for size in sizes
            if str(size).strip()
        ))

        if any(size not in ALLOWED_SIZES for size in sizes):
            return None, f"Invalid size selected for {color}."

        raw_stock = item.get("size_stock", {})

        if not isinstance(raw_stock, dict):
            return None, f"Invalid stock details for {color}."

        size_stock = {}

        for size in sizes:
            stock_value = raw_stock.get(size)

            if (
                isinstance(stock_value, bool)
                or not str(stock_value).isdigit()
            ):
                return None, f"Enter valid stock for {color} - {size}."

            size_stock[size] = int(stock_value)

        image_descriptors = item.get("images", [])

        if not isinstance(image_descriptors, list):
            return None, f"Invalid image list for {color}."

        if not image_descriptors:
            return None, f"Upload at least one image for {color}."

        variant_id = str(
            item.get("id") or make_variant_id(color)
        ).strip()

        if variant_id in used_ids:
            variant_id = f"{variant_id}-{uuid.uuid4().hex[:6]}"

        used_ids.add(variant_id)

        old_variant = (
            existing_by_id.get(variant_id)
            or existing_by_color.get(color.casefold())
        )

        old_images = (
            old_variant.get("images", [])
            if old_variant
            else []
        )

        if not isinstance(old_images, list):
            old_images = []

        processed.append({
            "id": variant_id,
            "color": color,
            "color_hex": color_hex,
            "sizes": sizes,
            "size_stock": size_stock,
            "stock": sum(size_stock.values()),
            "images": [],
            "_image_descriptors": image_descriptors,
            "_old_images": old_images,
            "_variant_index": variant_index
        })

    for variant in processed:

        variant_index = variant["_variant_index"]

        uploaded_files = request.files.getlist(
            f"variant_{variant_index}_images"
        )

        clean_files = [
            file for file in uploaded_files
            if file and file.filename.strip()
        ]

        if any(
            not allowed_file(file.filename)
            for file in clean_files
        ):
            return None, (
                f"Only PNG, JPG, JPEG and WEBP images are allowed "
                f"for {variant['color']}."
            )

        ordered_images = []

        for descriptor in variant["_image_descriptors"]:

            if not isinstance(descriptor, dict):
                return None, "Invalid image ordering data."

            image_type = descriptor.get("type")

            if image_type == "existing":

                filename = str(
                    descriptor.get("filename", "")
                ).strip()

                if filename not in variant["_old_images"]:
                    return None, "Invalid existing image reference."

                ordered_images.append(filename)

            elif image_type == "new":

                image_index = descriptor.get("index")

                if (
                    isinstance(image_index, bool)
                    or not isinstance(image_index, int)
                    or image_index < 0
                    or image_index >= len(clean_files)
                ):
                    return None, "Invalid new image reference."

                file = clean_files[image_index]
                filename = upload_banner_image(file, "product")

                if not filename:
                    return None, "Unable to upload product images."

                ordered_images.append(filename)

            else:
                return None, "Unknown image type in variant."

        if not ordered_images:
            return None, (
                f"At least one image is required for {variant['color']}."
            )

        variant["images"] = ordered_images
        variant["image"] = ordered_images[0]

        variant.pop("_image_descriptors", None)
        variant.pop("_old_images", None)
        variant.pop("_variant_index", None)

    return processed, None


# =========================================================
# PRODUCTS STORAGE
# =========================================================

def get_products():
    mongo_products = _mongo_get_list("products")
    if mongo_products is not None:
        products = mongo_products
    else:
        try:
            with open(PRODUCTS_FILE, "r", encoding="utf-8") as file:
                data = json.load(file)
            products = data.get("products", []) if isinstance(data, dict) else []
        except (FileNotFoundError, json.JSONDecodeError):
            return []

    if not isinstance(products, list):
        return []

    for product in products:
        if not isinstance(product, dict):
            continue
        old_price = safe_float(product.get("price", 0))
        product.setdefault("mrp", old_price)
        product.setdefault("discount", 0)
        mrp = safe_float(product.get("mrp", 0))
        discount = max(0, min(100, safe_float(product.get("discount", 0))))
        product["mrp"] = mrp
        product["discount"] = discount
        selling_price = calculate_selling_price(mrp, discount)
        product["selling_price"] = selling_price
        product["price"] = selling_price
        product.setdefault("rating", 0)
        product.setdefault("review_count", 0)
        product.setdefault("is_new_arrival", False)
        product.setdefault("is_best_seller", False)
        product.setdefault("description", "")
        product.setdefault("gender", "")
        product.setdefault("brand", "")
        product.setdefault("color", "")
        product.setdefault("sizes", [])
        product.setdefault("size_stock", {})
        product.setdefault("images", [])
        variants = normalize_product_variants(product)
        sync_product_from_variants(product, variants)
    return [product for product in products if isinstance(product, dict)]


def save_products(products):
    if _mongo_replace_list("products", products, "id"):
        return
    save_json_file(PRODUCTS_FILE, {"products": products})


# =========================================================
# WEBSITE SETTINGS
# =========================================================

def get_site_settings():
    mongo_settings = _mongo_get_document("site_settings")
    if mongo_settings is not None:
        mongo_settings.pop("_id", None)
        return mongo_settings
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as file:
            settings = json.load(file)
        return settings if isinstance(settings, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_site_settings(settings):
    if _mongo_save_document("site_settings", settings):
        return
    save_json_file(SETTINGS_FILE, settings)


def read_list_file(path, key):
    collection_name = {"reviews.json": "reviews", "videos.json": "videos"}.get(Path(path).name)
    if collection_name:
        docs = _mongo_get_list(collection_name)
        if docs is not None:
            return docs
    try:
        with open(path, "r", encoding="utf-8") as file:
            data = json.load(file)
        values = data.get(key, []) if isinstance(data, dict) else []
        return values if isinstance(values, list) else []
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def get_reviews():
    return read_list_file(REVIEWS_FILE, "reviews")


def save_reviews(reviews):
    if _mongo_replace_list("reviews", reviews, "id"):
        return
    save_json_file(REVIEWS_FILE, {"reviews": reviews})


def get_videos():
    return read_list_file(VIDEOS_FILE, "videos")


def save_videos(videos):
    if _mongo_replace_list("videos", videos, "id"):
        return
    save_json_file(VIDEOS_FILE, {"videos": videos})


def get_hero_slides():
    settings = get_site_settings()
    slides = settings.get("hero_slides", [])
    if isinstance(slides, list) and slides:
        # One shared banner image is used on every screen size. Ignore legacy mobile_image fields.
        cleaned = []
        for item in slides[:6]:
            if isinstance(item, dict):
                item = dict(item)
                item.pop("mobile_image", None)
                cleaned.append(item)
        return cleaned
    old_banner = settings.get("banner")
    if old_banner:
        return [{"id": "legacy", "image": old_banner,
                 "heading": "WEAR YOUR OWN STYLE.",
                 "description": "Discover premium essentials and modern streetwear designed for everyday confidence and comfort.",
                 "button_text": "SHOP COLLECTION", "product_id": ""}]
    return []


def delete_uploaded_image(filename):
    if not filename:
        return
    safe_name = Path(str(filename)).name
    image_path = UPLOAD_FOLDER / safe_name
    if image_path.is_file():
        image_path.unlink()


def save_hero_slides(slides):
    settings = get_site_settings()
    settings["hero_slides"] = [
        {k: v for k, v in slide.items() if k != "mobile_image"}
        for slide in slides[:6]
    ]
    if slides:
        settings["banner"] = slides[0].get("image", settings.get("banner", ""))
    save_site_settings(settings)


# =========================================================
# CATEGORY MANAGEMENT
# =========================================================

def get_categories():
    settings = get_site_settings()
    categories = settings.get("categories")

    if not isinstance(categories, list):
        categories = DEFAULT_CATEGORIES.copy()
        settings["categories"] = categories
        save_site_settings(settings)

    clean_categories = []
    seen = set()

    for category_name in categories:

        if not isinstance(category_name, str):
            continue

        category_name = category_name.strip()
        key = category_name.casefold()

        if category_name and key not in seen:
            clean_categories.append(category_name)
            seen.add(key)

    if clean_categories != categories:
        settings["categories"] = clean_categories
        save_site_settings(settings)

    return clean_categories


def save_categories(categories):
    settings = get_site_settings()
    settings["categories"] = categories
    save_site_settings(settings)


def get_category_images():
    settings = get_site_settings()
    images = settings.get("category_images", {})
    return images if isinstance(images, dict) else {}


def save_category_images(images):
    settings = get_site_settings()
    settings["category_images"] = images
    save_site_settings(settings)


def delete_category_image_file(filename):
    if not filename:
        return

    images = get_category_images()

    if filename in images.values():
        return

    safe_filename = Path(filename).name

    if safe_filename != filename:
        return

    image_path = UPLOAD_FOLDER / safe_filename

    if image_path.is_file():
        image_path.unlink()


def category_exists(category_name, categories=None):
    if categories is None:
        categories = get_categories()

    return any(
        item.casefold() == category_name.casefold()
        for item in categories
    )


def get_banner():
    return get_site_settings().get("banner", "default-banner.jpg")


def save_banner(filename):
    settings = get_site_settings()
    settings["banner"] = filename
    save_site_settings(settings)


def get_brand_banner():
    return get_site_settings().get("brand_banner")


def save_brand_banner(filename):
    settings = get_site_settings()
    settings["brand_banner"] = filename
    save_site_settings(settings)


# =========================================================
# ADMIN SECURITY
# =========================================================

def admin_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):

        if not session.get("admin_logged_in"):
            return redirect(url_for("admin_login"))

        return function(*args, **kwargs)

    return wrapper


def business_return_required(function):
    """Protect Business Return pages and automatically lock after 15 minutes idle."""
    @wraps(function)
    def wrapper(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return redirect(url_for("admin_login"))
        last_activity = session.get("business_return_last_activity", 0)
        if (not session.get("business_return_unlocked") or
                time.time() - float(last_activity or 0) > BUSINESS_RETURN_IDLE_SECONDS):
            session.pop("business_return_unlocked", None)
            session.pop("business_return_last_activity", None)
            flash("Business Return is locked. Enter its password to continue.")
            return redirect(url_for("business_return_login"))
        session["business_return_last_activity"] = time.time()
        return function(*args, **kwargs)
    return wrapper


# =========================================================
# CUSTOMER LOGIN - SMS OR EMAIL OTP
# =========================================================

@app.route("/login", methods=["GET", "POST"])
def customer_login():
    requested_next = request.values.get("next") or session.get("after_login_next")
    if requested_next and requested_next.startswith("/") and not requested_next.startswith("//"):
        session["after_login_next"] = requested_next
    if session.get("customer_mobile"):
        destination = session.pop("after_login_next", None) or url_for("account")
        return redirect(destination)

    error = None
    if request.method == "POST":
        requested_next = request.form.get("next") or session.get("after_login_next")
        if requested_next and requested_next.startswith("/") and not requested_next.startswith("//"):
            session["after_login_next"] = requested_next
        channel = request.form.get("otp_channel", "sms").strip().lower()
        if channel == "sms":
            mobile = normalize_mobile(request.form.get("mobile", ""))
            if not mobile:
                error = "Please enter a valid 10-digit Indian mobile number."
            elif issue_customer_otp("sms", mobile, mobile):
                return redirect(url_for("verify_otp"))
        elif channel == "email":
            email = request.form.get("email", "").strip().lower()
            if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
                error = "Please enter a valid email address."
            else:
                # Existing linked email accounts keep their original identity.
                # A new email-only customer gets a stable email-based customer_id.
                identity = find_customer_mobile_by_email(email) or f"email:{email}"
                if issue_customer_otp("email", email, identity):
                    return redirect(url_for("verify_otp"))
        else:
            error = "Please choose SMS OTP or Email OTP."

    return render_template("customer_login.html", error=error)


@app.route("/verify-otp", methods=["GET", "POST"])
def verify_otp():
    challenge_id = session.get("pending_otp_id")
    mobile = session.get("pending_customer_mobile")
    channel = session.get("pending_otp_channel", "sms")
    destination = session.get("pending_otp_destination", mobile or "")
    if not challenge_id or not mobile:
        flash("Please request an OTP first.")
        return redirect(url_for("customer_login"))

    if request.method == "POST":
        entered_otp = request.form.get("otp", "").strip()
        challenge = get_otp_challenge(challenge_id)
        attempts = safe_int((challenge or {}).get("attempts", 0))
        now = datetime.now(timezone.utc)
        expires_at = (challenge or {}).get("expires_at")
        if not challenge or not expires_at or expires_at <= now:
            clear_otp_challenge(challenge_id)
            for key in ("pending_otp_id", "pending_customer_mobile", "pending_otp_channel", "pending_otp_destination"):
                session.pop(key, None)
            flash("OTP expired. Please request a new OTP.")
            return redirect(url_for("customer_login"))

        if attempts >= OTP_MAX_ATTEMPTS:
            clear_otp_challenge(challenge_id)
            for key in ("pending_otp_id", "pending_customer_mobile", "pending_otp_channel", "pending_otp_destination"):
                session.pop(key, None)
            flash("Too many incorrect attempts. Please login again.")
            return redirect(url_for("customer_login"))

        attempts += 1
        update_otp_attempts(challenge_id, attempts)
        if (not entered_otp.isdigit() or len(entered_otp) != 6
                or not hmac.compare_digest(_otp_digest(entered_otp), str(challenge.get("otp_hash", "")))):
            flash("Incorrect OTP. Please try again.")
            return redirect(url_for("verify_otp"))

        customers = get_customers()
        customer = customers.get(mobile, {
            "customer_id": mobile,
            "mobile": "" if str(mobile).startswith("email:") else mobile,
            "first_name": "", "last_name": "",
            "email": destination if channel == "email" else "",
            "address": "", "city": "", "state": "", "pincode": "",
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S")
        })
        customer["customer_id"] = mobile
        if channel == "email":
            customer["email"] = destination
        customers[mobile] = customer
        save_customers(customers)
        clear_otp_challenge(challenge_id)
        next_destination = session.get("after_login_next")
        session.clear()
        session["customer_mobile"] = mobile
        if next_destination and next_destination.startswith("/") and not next_destination.startswith("//"):
            session["after_login_next"] = next_destination
        flash("Email address verified successfully!" if channel == "email" else "Mobile number verified successfully!")
        return redirect(next_destination if next_destination and next_destination.startswith("/") and not next_destination.startswith("//") else url_for("account"))

    contact_display = ("+91 " + mobile) if channel == "sms" else destination
    return render_template("verify_otp.html", mobile=mobile, contact_display=contact_display, otp_channel=channel)


@app.route("/resend-otp", methods=["POST"])
def resend_otp():
    challenge_id = session.get("pending_otp_id")
    mobile = session.get("pending_customer_mobile")
    channel = session.get("pending_otp_channel", "sms")
    destination = session.get("pending_otp_destination", mobile or "")
    if not challenge_id or not mobile:
        flash("Please request an OTP first.")
        return redirect(url_for("customer_login"))

    previous = get_otp_challenge(challenge_id)
    created_at = (previous or {}).get("created_at")
    if created_at:
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        elapsed = (datetime.now(timezone.utc) - created_at).total_seconds()
        if elapsed < OTP_RESEND_COOLDOWN_SECONDS:
            wait = int(OTP_RESEND_COOLDOWN_SECONDS - elapsed)
            flash(f"Please wait {wait} seconds before requesting another OTP.")
            return redirect(url_for("verify_otp"))

    if issue_customer_otp(channel, destination, mobile):
        flash("A new OTP has been sent.")
    return redirect(url_for("verify_otp"))


# CUSTOMER ACCOUNT / PROFILE
# =========================================================

@app.route("/account", methods=["GET", "POST"])
@customer_required
def account():

    customer_identity = session.get("customer_mobile")
    customers = get_customers()
    customer = customers.get(customer_identity)

    if not customer:
        customer = {
            "customer_id": customer_identity,
            "mobile": "",
            "first_name": "",
            "last_name": "",
            "email": "",
            "address": "",
            "city": "",
            "state": "",
            "pincode": ""
        }

    if request.method == "POST":

        first_name = request.form.get("first_name", "").strip()
        last_name = request.form.get("last_name", "").strip()
        email = request.form.get("email", "").strip()
        address = request.form.get("address", "").strip()
        city = request.form.get("city", "").strip()
        state = request.form.get("state", "").strip()
        pincode = request.form.get("pincode", "").strip()

        if not first_name or not last_name:
            flash("Please enter your first name and last name.")

        elif email and not re.fullmatch(
            r"[^@\s]+@[^@\s]+\.[^@\s]+",
            email
        ):
            flash("Please enter a valid email address.")

        elif pincode and not re.fullmatch(r"\d{6}", pincode):
            flash("Please enter a valid 6-digit PIN code.")

        else:
            customer.update({
                "customer_id": customer_identity,
                "mobile": customer.get("mobile", ""),
                "first_name": first_name,
                "last_name": last_name,
                "email": email,
                "address": address,
                "city": city,
                "state": state,
                "pincode": pincode
            })

            customers[customer_identity] = customer
            save_customers(customers)

            flash("Your profile has been updated successfully!")
            return redirect(url_for("account"))

    return render_template(
        "account.html",
        customer=customer,
        orders=get_customer_orders(customer_identity),
        active_tab="profile"
    )


@app.route("/my-orders")
@customer_required
def my_orders():
    customer_identity = session.get("customer_mobile")
    customers = get_customers()
    customer = customers.get(customer_identity, {})
    return render_template(
        "account.html",
        customer=customer,
        orders=get_customer_orders(customer_identity),
        active_tab="orders"
    )


@app.route("/order/<order_id>/tracking")
@customer_required
def order_tracking(order_id):
    customer_identity = session.get("customer_mobile")
    order = next(
        (item for item in get_customer_orders(customer_identity)
         if str(item.get("order_id", "")) == order_id),
        None
    )
    if not order:
        abort(404)
    return render_template("order_tracking.html", order=order)


@app.route("/account/logout", methods=["POST"])
def customer_logout():

    session.pop("customer_mobile", None)
    session.pop("customer_otp_hash", None)
    session.pop("pending_mobile", None)
    session.pop("otp_created_at", None)
    session.pop("otp_attempts", None)

    flash("You have been logged out.")
    return redirect(url_for("home"))


# =========================================================
# HOME
# =========================================================

@app.route("/")
def home():

    products = get_products()

    new_arrivals = [
        product for product in products
        if product.get("is_new_arrival") is True
    ]

    new_arrivals = sorted(
        new_arrivals,
        key=lambda item: safe_int(item.get("id", 0)),
        reverse=True
    )[:6]

    best_sellers = [p for p in products if p.get("is_best_seller") is True][:8]
    reviews = [r for r in get_reviews() if r.get("active", True)]
    videos = get_videos()

    return render_template(
        "index.html",
        new_arrivals=new_arrivals,
        categories=get_categories(),
        category_images=get_category_images(),
        banner_image=get_banner(),
        hero_slides=get_hero_slides(),
        best_sellers=best_sellers,
        customer_reviews=reviews,
        product_videos=videos,
        brand_banner_image=get_brand_banner()
    )


# =========================================================
# CATEGORY
# =========================================================

@app.route("/category")
def category():
    products = get_products()
    gender = request.args.get("gender", "").strip()
    selected_category = request.args.get("type", "").strip()
    search_query = request.args.get("q", "").strip()

    min_price = max(299.0, min(999.0, safe_float(request.args.get("min_price", 299), 299)))
    max_price = max(299.0, min(999.0, safe_float(request.args.get("max_price", 999), 999)))
    if min_price > max_price:
        min_price, max_price = max_price, min_price

    if gender:
        products = [p for p in products if str(p.get("gender", "")).strip().casefold() == gender.casefold()]
    if selected_category:
        products = [p for p in products if str(p.get("category", "")).strip().casefold() == selected_category.casefold()]
    if search_query:
        search_fields = ("name", "category", "brand", "description", "gender", "color")
        search_words = search_query.casefold().split()
        products = [p for p in products if all(
            word in " ".join(str(p.get(field, "") or "") for field in search_fields).casefold()
            for word in search_words
        )]

    products = [p for p in products if min_price <= safe_float(p.get("selling_price", p.get("price", 0))) <= max_price]

    return render_template(
        "category.html", products=products, categories=get_categories(),
        selected_category=selected_category, selected_gender=gender,
        search_query=search_query, min_price=int(min_price), max_price=int(max_price)
    )


# =========================================================
# PRODUCT DETAILS
# =========================================================

@app.route("/product/<int:product_id>")
def product(product_id):

    products = get_products()

    selected_product = next(
        (
            item for item in products
            if safe_int(item.get("id", 0)) == product_id
        ),
        None
    )

    if selected_product is None:
        return "Product Not Found", 404

    product_reviews = [r for r in get_reviews() if r.get("active", False) and safe_int(r.get("product_id")) == product_id]
    selected_category = str(selected_product.get("category", "")).strip().casefold()
    related_products = [
        item for item in products
        if safe_int(item.get("id")) != product_id
        and str(item.get("category", "")).strip().casefold() == selected_category
    ][:4]
    return render_template(
        "product.html",
        product=selected_product,
        product_reviews=product_reviews,
        related_products=related_products,
        size_chart=normalize_size_chart(selected_product.get("size_chart"), selected_product.get("category", ""))
    )


@app.route("/product/<int:product_id>/review", methods=["POST"])
def submit_product_review(product_id):
    products = get_products()
    product_item = next((p for p in products if safe_int(p.get("id")) == product_id), None)
    if product_item is None:
        return "Product Not Found", 404
    name = request.form.get("customer_name", "").strip()
    review_text = request.form.get("review_text", "").strip()
    rating = safe_int(request.form.get("rating"), 5)
    if not name or not review_text or not 1 <= rating <= 5:
        flash("Please enter your name, a review and a rating from 1 to 5.")
        return redirect(url_for("product", product_id=product_id) + "#customer-reviews")
    reviews = get_reviews()
    reviews.append({"id": uuid.uuid4().hex, "product_id": product_id, "product_name": product_item.get("name", "GENFIT product"),
                    "customer_name": name[:80], "rating": rating, "review_text": review_text[:600],
                    "active": False, "submitted_at": time.strftime("%Y-%m-%dT%H:%M:%S")})
    save_reviews(reviews)
    flash("Thank you! Your review was submitted and is waiting for admin approval.")
    return redirect(url_for("product", product_id=product_id) + "#customer-reviews")


@app.route("/admin/approve-review/<review_id>", methods=["POST"])
@admin_required
def admin_approve_review(review_id):
    reviews = get_reviews()
    for review in reviews:
        if str(review.get("id")) == review_id:
            review["active"] = True
            break
    save_reviews(reviews)
    flash("Review approved and published.")
    return admin_section_redirect("reviews")


# =========================================================
# ABOUT
# =========================================================

@app.route("/about")
def about():
    return render_template("about.html")


# =========================================================
# CONTACT
# =========================================================

@app.route("/contact", methods=["GET", "POST"])
def contact():

    success = None
    error = None

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        subject = request.form.get("subject", "").strip()

        if not all([name, phone, subject]):
            error = "Please fill in all fields."

        elif not (phone.isdigit() and len(phone) == 10):
            error = "Please enter a valid 10-digit mobile number."

        else:
            success = "Thank you! Your message has been submitted."

    return render_template(
        "contact.html",
        success=success,
        error=error
    )


# =========================================================
# WISHLIST
# =========================================================

@app.route("/wishlist")
def wishlist():
    return render_template("wishlist.html")


# =========================================================
# CART
# =========================================================

@app.route("/cart")
def cart():
    return render_template("cart.html")


# =========================================================
# CHECKOUT
# =========================================================

@app.route("/checkout")
def checkout():

    customer = None
    customer_mobile = session.get("customer_mobile")

    if customer_mobile:
        customers = get_customers()
        customer = customers.get(customer_mobile)

    return render_template(
        "checkout.html",
        customer=customer
    )


# =========================================================
# SAVE CHECKOUT ADDRESS TO CUSTOMER PROFILE
# =========================================================

@app.route("/checkout/save-address", methods=["POST"])
def checkout_save_address():

    mobile = session.get("customer_mobile")

    if not mobile:
        return jsonify({
            "success": False,
            "message": "Please login again to save your address."
        }), 401

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "message": "Invalid address information."
        }), 400

    first_name = str(data.get("firstName", "")).strip()
    last_name = str(data.get("lastName", "")).strip()
    address = str(data.get("address", "")).strip()
    city = str(data.get("city", "")).strip()
    state = str(data.get("state", "")).strip()
    pincode = str(data.get("pincode", "")).strip()

    if not all([
        first_name,
        last_name,
        address,
        city,
        state,
        pincode
    ]):
        return jsonify({
            "success": False,
            "message": "Please fill in all delivery address fields."
        }), 400

    if not re.fullmatch(r"\d{6}", pincode):
        return jsonify({
            "success": False,
            "message": "Please enter a valid 6-digit PIN code."
        }), 400

    customers = get_customers()
    customer = customers.get(mobile)

    if not isinstance(customer, dict):
        return jsonify({
            "success": False,
            "message": "Customer profile not found. Please login again."
        }), 404

    customer.update({
        "mobile": mobile,
        "first_name": first_name,
        "last_name": last_name,
        "address": address,
        "city": city,
        "state": state,
        "pincode": pincode
    })

    customers[mobile] = customer

    try:
        save_customers(customers)
    except OSError:
        return jsonify({
            "success": False,
            "message": "Unable to save your address right now. Please try again."
        }), 500

    return jsonify({
        "success": True,
        "message": "Your delivery address has been saved to your account."
    }), 200



# =========================================================
# PLACE ORDER - COD CHECKOUT
# =========================================================

@app.route("/checkout/place-order", methods=["POST"])
def place_order():

    mobile = session.get("customer_mobile")

    if not mobile:
        return jsonify({
            "success": False,
            "message": "Please login before placing your order."
        }), 401

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        data = request.form.to_dict()

    customers = get_customers()
    customer = customers.get(mobile)

    if not isinstance(customer, dict):
        return jsonify({
            "success": False,
            "message": "Customer profile not found. Please login again."
        }), 404

    # Support both nested address and older top-level formats.
    address_data = data.get("address", {})

    if not isinstance(address_data, dict):
        address_data = {}

    first_name = str(
        address_data.get(
            "firstName",
            data.get("firstName", customer.get("first_name", ""))
        )
    ).strip()

    last_name = str(
        address_data.get(
            "lastName",
            data.get("lastName", customer.get("last_name", ""))
        )
    ).strip()

    address = str(
        address_data.get(
            "address",
            data.get("address", customer.get("address", ""))
            if not isinstance(data.get("address"), dict)
            else customer.get("address", "")
        )
    ).strip()

    city = str(
        address_data.get(
            "city",
            data.get("city", customer.get("city", ""))
        )
    ).strip()

    state = str(
        address_data.get(
            "state",
            data.get("state", customer.get("state", ""))
        )
    ).strip()

    pincode = str(
        address_data.get(
            "pincode",
            data.get("pincode", customer.get("pincode", ""))
        )
    ).strip()

    # Mobile number always comes from the verified login session.
    payment_method = str(
        data.get(
            "payment_method",
            data.get("paymentMethod", "COD")
        )
    ).strip().upper()

    if not all([
        first_name,
        last_name,
        address,
        city,
        state,
        pincode
    ]):
        return jsonify({
            "success": False,
            "message": "Please complete all delivery address fields."
        }), 400

    if not re.fullmatch(r"\d{6}", pincode):
        return jsonify({
            "success": False,
            "message": "Please enter a valid 6-digit PIN code."
        }), 400

    delivery_mobile = normalize_mobile(
        address_data.get("mobile") or data.get("mobile") or customer.get("mobile", "")
    )
    if not delivery_mobile:
        return jsonify({
            "success": False,
            "message": "Please enter a valid 10-digit delivery mobile number."
        }), 400

    # Save a delivery contact number for email-only accounts after checkout.
    if not customer.get("mobile"):
        customer["mobile"] = delivery_mobile
        customers[mobile] = customer
        save_customers(customers)

    if payment_method not in ["COD", "CASH ON DELIVERY", "ONLINE_DEMO"]:
        return jsonify({"success": False, "message": "Please select a valid payment method."}), 400

    is_demo_online = payment_method == "ONLINE_DEMO"
    payment_method = "Online Payment (Demo)" if is_demo_online else "Cash on Delivery"
    cod_fee = 0 if is_demo_online else 49

    # Support both current checkout format and older cart format.
    items = data.get("items")

    if items is None:
        items = data.get("cart", [])

    if isinstance(items, str):
        try:
            items = json.loads(items)
        except json.JSONDecodeError:
            items = []

    if not isinstance(items, list) or not items:
        return jsonify({
            "success": False,
            "message": "Your cart is empty."
        }), 400

    products = get_products()

    # Keep a backup so products can be restored if order saving fails.
    original_products = json.loads(json.dumps(products))

    order_items = []
    subtotal = 0

    # Track reserved quantities to prevent duplicate cart lines
    # from exceeding available stock.
    reserved_stock = {}

    for cart_item in items:

        if not isinstance(cart_item, dict):
            return jsonify({
                "success": False,
                "message": "Invalid cart item."
            }), 400

        product_id = safe_int(
            cart_item.get("product_id", cart_item.get("id", 0))
        )

        variant_id = str(
            cart_item.get("variant_id", "")
        ).strip()

        size = str(
            cart_item.get("size", "")
        ).strip().upper()

        quantity = safe_int(
            cart_item.get("quantity", 0)
        )

        if product_id <= 0 or quantity <= 0:
            return jsonify({
                "success": False,
                "message": "Invalid product or quantity in your cart."
            }), 400

        if quantity > 20:
            return jsonify({
                "success": False,
                "message": "Maximum 20 units are allowed per cart item."
            }), 400

        selected_product = next(
            (
                item for item in products
                if safe_int(item.get("id", 0)) == product_id
            ),
            None
        )

        if not selected_product:
            return jsonify({
                "success": False,
                "message": "A product in your cart is no longer available."
            }), 400

        variants = normalize_product_variants(selected_product)

        selected_variant = next(
            (
                variant for variant in variants
                if str(variant.get("id", "")) == variant_id
            ),
            None
        )

        if selected_variant is None and not variant_id and len(variants) == 1:
            selected_variant = variants[0]

        if not selected_variant:
            return jsonify({
                "success": False,
                "message": "A selected product colour is no longer available."
            }), 400

        if size not in selected_variant.get("sizes", []):
            return jsonify({
                "success": False,
                "message": "A selected product size is unavailable."
            }), 400

        stock_key = (product_id, str(selected_variant.get("id")), size)

        available_stock = safe_int(
            selected_variant.get("size_stock", {}).get(size, 0)
        )

        already_reserved = reserved_stock.get(stock_key, 0)

        if quantity > available_stock - already_reserved:
            remaining_stock = max(
                0,
                available_stock - already_reserved
            )

            return jsonify({
                "success": False,
                "message": (
                    f"Only {remaining_stock} item(s) available for "
                    f"{selected_product.get('name', 'this product')} "
                    f"({selected_variant.get('color')} / {size})."
                )
            }), 400

        reserved_stock[stock_key] = already_reserved + quantity

        # Always calculate price from the server-side product record.
        price = safe_float(
            selected_product.get("selling_price", 0)
        )

        mrp = safe_float(
            selected_product.get("mrp", price)
        )

        if price <= 0:
            return jsonify({
                "success": False,
                "message": "Invalid product price."
            }), 400

        line_total = round(price * quantity, 2)
        subtotal += line_total

        images = selected_variant.get("images", [])
        image_name = images[0] if images else ""

        order_items.append({
            "product_id": product_id,
            "variant_id": selected_variant.get("id"),
            "name": selected_product.get("name", ""),
            "color": selected_variant.get("color", ""),
            "color_hex": selected_variant.get("color_hex", ""),
            "size": size,
            "image": image_name,
            "price": price,
            "mrp": mrp,
            "quantity": quantity,
            "line_total": line_total,
            "cost_price": safe_float(selected_product.get("cost_price", 0)),
            "hsn_code": selected_product.get("hsn_code", ""),
            "gst_rate": safe_float(selected_product.get("gst_rate", 0))
        })

    # Free shipping; COD handling fee applies only to Cash on Delivery.
    shipping = 0
    subtotal = round(subtotal, 2)
    coupon_code = str(data.get("coupon_code") or session.get("applied_coupon") or "").upper()
    coupon_discount = 0
    applied_coupon_record = None
    if coupon_code:
        applied_coupon_record = next((c for c in feature_list("coupons") if c.get("code") == coupon_code and c.get("active")), None)
        valid_coupon = bool(applied_coupon_record)
        if valid_coupon and subtotal < safe_float(applied_coupon_record.get("minimum_order")): valid_coupon = False
        if valid_coupon and applied_coupon_record.get("expires_on") and applied_coupon_record["expires_on"] < datetime.now().date().isoformat(): valid_coupon = False
        if valid_coupon and safe_int(applied_coupon_record.get("usage_limit")) and safe_int(applied_coupon_record.get("used_count")) >= safe_int(applied_coupon_record.get("usage_limit")): valid_coupon = False
        if not valid_coupon:
            return jsonify({"success": False, "message": "Coupon is invalid, expired, or minimum order value is not met."}), 400
        raw_discount = subtotal * safe_float(applied_coupon_record.get("value")) / 100 if applied_coupon_record.get("kind") == "percent" else safe_float(applied_coupon_record.get("value"))
        coupon_discount = round(min(subtotal, raw_discount), 2)
    total = round(subtotal - coupon_discount + shipping + cod_fee, 2)

    # Deduct stock only after every cart item has passed validation.
    for (product_id, variant_id, size), quantity in reserved_stock.items():

        selected_product = next(
            item for item in products
            if safe_int(item.get("id", 0)) == product_id
        )

        variants = normalize_product_variants(selected_product)

        selected_variant = next(
            variant for variant in variants
            if str(variant.get("id", "")) == variant_id
        )

        selected_variant["size_stock"][size] = (
            safe_int(selected_variant["size_stock"].get(size, 0))
            - quantity
        )

        selected_variant["stock"] = sum(
            safe_int(value)
            for value in selected_variant["size_stock"].values()
        )

        sync_product_from_variants(
            selected_product,
            variants
        )

    order = {
        "order_id": generate_order_id(),
        "customer_mobile": mobile,
        "customer_email": str(customer.get("email", "") if customer else "").strip(),
        "mobile": delivery_mobile,
        "customer_name": f"{first_name} {last_name}".strip(),

        "delivery_address": {
            "first_name": first_name,
            "last_name": last_name,
            "address": address,
            "city": city,
            "state": state,
            "pincode": pincode,
            "mobile": delivery_mobile
        },

        "items": order_items,

        "item_count": sum(
            item["quantity"] for item in order_items
        ),

        "subtotal": subtotal,
        "discount": coupon_discount,
        "coupon_code": coupon_code if coupon_discount else "",
        "shipping": shipping,
        "cod_fee": cod_fee,
        "total": total,

        "payment_method": payment_method,
        "payment_status": "Demo Success (No Money)" if is_demo_online else "Pending",
        "payment_demo": bool(is_demo_online),
        "order_status": "Confirmed",
        "tracking_id": "",
        "courier_name": "",
        "tracking_url": "",

        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),

        "stock_reserved": True
    }

    orders = get_orders()
    orders.append(order)

    try:
        # Save updated stock first.
        save_products(products)

        # Then save the order.
        save_orders(orders)
        if applied_coupon_record and coupon_discount:
            try:
                coupon_rows = feature_list("coupons")
                current_coupon = next((c for c in coupon_rows if c.get("code") == coupon_code), None)
                if current_coupon:
                    current_coupon["used_count"] = safe_int(current_coupon.get("used_count")) + 1
                    save_feature_list("coupons", coupon_rows)
            except Exception:
                app.logger.exception("Coupon usage counter could not be updated after order save")
        session.pop("applied_coupon", None)

    except (OSError, TypeError, ValueError):

        # Restore the original product stock if saving fails.
        try:
            save_products(original_products)
        except Exception:
            pass

        return jsonify({
            "success": False,
            "message": (
                "Unable to complete your order right now. "
                "Please try again."
            )
        }), 500

    return jsonify({
        "success": True,
        "message": "Your order has been placed successfully!",
        "order": order,
        "order_id": order["order_id"],
        "total": total,
        "payment_method": payment_method,
        "payment_status": order["payment_status"],
        "order_status": order["order_status"]
    }), 200



# =========================================================
# PRIVATE CUSTOMER EXPORT (NEVER EXPORT OTPs OR CREDENTIALS)
# =========================================================

@app.route("/admin/export-customers.xlsx")
@admin_required
def admin_export_customers():
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
    except ImportError:
        flash("Excel export dependency is missing. Run pip install -r requirements.txt.")
        return admin_section_redirect()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Customers"
    headers = ["Mobile", "First Name", "Last Name", "Email", "Address", "City", "State", "PIN Code", "Registered At"]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="4B3328")
        cell.alignment = Alignment(horizontal="center")
    for mobile, customer in get_customers().items():
        sheet.append([mobile, customer.get("first_name", ""), customer.get("last_name", ""),
                      customer.get("email", ""), customer.get("address", ""), customer.get("city", ""), customer.get("state", ""),
                      customer.get("pincode", ""), customer.get("created_at", "")])
    for column, width in {"A":16,"B":20,"C":20,"D":32,"E":36,"F":20,"G":20,"H":14,"I":22}.items():
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    from flask import send_file
    return send_file(output, as_attachment=True, download_name="genfit_customers.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# =========================================================
# MONTHLY ORDERS EXCEL EXPORT
# =========================================================

@app.route("/admin/export-monthly-orders.xlsx", methods=["GET"])
@admin_required
def admin_export_monthly_orders():
    month_value = request.args.get("month", "").strip()

    try:
        selected_month = datetime.strptime(month_value, "%Y-%m")
    except (TypeError, ValueError):
        flash("Please select a valid month for the report.")
        return admin_section_redirect("monthly-report")

    month_start = selected_month.replace(day=1)
    if month_start.month == 12:
        month_end = month_start.replace(year=month_start.year + 1, month=1)
    else:
        month_end = month_start.replace(month=month_start.month + 1)

    def parse_order_datetime(value):
        if isinstance(value, datetime):
            parsed = value
        elif isinstance(value, str) and value.strip():
            raw_value = value.strip()
            try:
                parsed = datetime.fromisoformat(raw_value.replace("Z", "+00:00"))
            except ValueError:
                parsed = None
                for date_format in (
                    "%Y-%m-%d %H:%M:%S",
                    "%Y-%m-%d",
                    "%d-%m-%Y %H:%M:%S",
                    "%d-%m-%Y",
                ):
                    try:
                        parsed = datetime.strptime(raw_value, date_format)
                        break
                    except ValueError:
                        continue
                if parsed is None:
                    return None
        else:
            return None

        # Compare calendar dates consistently, regardless of timezone-aware storage.
        if parsed.tzinfo is not None:
            parsed = parsed.replace(tzinfo=None)
        return parsed

    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
    except ImportError:
        flash("Excel export dependency is missing. Run pip install -r requirements.txt.")
        return admin_section_redirect("monthly-report")

    matching_orders = []
    for order in get_orders():
        created = parse_order_datetime(order.get("created_at", order.get("date", "")))
        if created and month_start <= created < month_end:
            matching_orders.append((created, order))

    matching_orders.sort(key=lambda entry: entry[0])

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Orders"

    headers = [
        "Order ID", "Order Date", "Customer Name", "Mobile",
        "Delivery Address", "City", "State", "PIN Code",
        "Products", "Item Count", "Subtotal", "Shipping",
        "Order Total", "Payment Method", "Payment Status", "Order Status"
    ]
    sheet.append(headers)

    header_fill = PatternFill("solid", fgColor="4B3328")
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    order_value_total = 0.0
    collected_total = 0.0
    items_sold = 0

    for created, order in matching_orders:
        address = order.get("delivery_address", {})
        if not isinstance(address, dict):
            address = {}

        items = order.get("items", [])
        if not isinstance(items, list):
            items = []

        product_lines = []
        item_count = 0
        for item in items:
            if not isinstance(item, dict):
                continue
            quantity = safe_int(item.get("quantity", 1))
            item_count += quantity
            product_name = item.get("name", item.get("product_name", "Product"))
            variant_parts = [
                str(item.get("color", "")).strip(),
                str(item.get("size", "")).strip()
            ]
            variant_text = " / ".join(part for part in variant_parts if part)
            line = f"{product_name}"
            if variant_text:
                line += f" ({variant_text})"
            line += f" x {quantity}"
            product_lines.append(line)

        subtotal = safe_float(order.get("subtotal", 0))
        shipping = safe_float(order.get("shipping", 0))
        total = safe_float(order.get("total", order.get("total_amount", order.get("amount", 0))))
        order_status = str(order.get("order_status", order.get("status", "")))
        payment_status = str(order.get("payment_status", ""))
        payment_method = str(order.get("payment_method", ""))

        if order_status.strip().lower() != "cancelled":
            order_value_total += total
        if (order_status.strip().lower() == "delivered"
                or payment_status.strip().lower() in ("paid", "captured", "success")):
            collected_total += total

        items_sold += item_count

        sheet.append([
            order.get("order_id", order.get("id", "")),
            created.strftime("%Y-%m-%d %H:%M:%S"),
            order.get("customer_name", order.get("name", "")),
            order.get("customer_mobile", order.get("mobile", address.get("mobile", ""))),
            ", ".join(str(address.get(key, "")).strip() for key in ("address", "landmark") if address.get(key)),
            address.get("city", ""),
            address.get("state", ""),
            address.get("pincode", address.get("pin_code", "")),
            "\n".join(product_lines),
            item_count,
            subtotal,
            shipping,
            total,
            payment_method,
            payment_status,
            order_status
        ])

    # A second sheet gives a quick monthly summary.
    summary = workbook.create_sheet("Summary")
    summary.append(["GenFit Monthly Sales Report"])
    summary.append(["Month", selected_month.strftime("%B %Y")])
    summary.append(["Orders in selected month", len(matching_orders)])
    summary.append(["Non-cancelled order value (₹)", round(order_value_total, 2)])
    summary.append(["Collected / delivered value (₹)", round(collected_total, 2)])
    summary.append(["Items sold (units)", items_sold])
    summary["A1"].font = Font(bold=True, size=16, color="4B3328")
    for row in summary.iter_rows(min_row=2, max_col=2):
        row[0].font = Font(bold=True, color="4B3328")
    summary.column_dimensions["A"].width = 38
    summary.column_dimensions["B"].width = 24

    for column_index, width in enumerate(
        [22, 21, 24, 17, 42, 18, 18, 14, 42, 13, 14, 14, 15, 18, 18, 20],
        start=1
    ):
        sheet.column_dimensions[get_column_letter(column_index)].width = width

    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    sheet.row_dimensions[1].height = 28

    output = BytesIO()
    workbook.save(output)
    output.seek(0)

    from flask import send_file
    filename = f"genfit_monthly_orders_{selected_month.strftime('%Y_%m')}.xlsx"
    return send_file(
        output,
        as_attachment=True,
        download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )


# =========================================================
# KEEP ADMIN PANEL ON THE SECTION THAT WAS JUST UPDATED
# =========================================================
def admin_section_redirect(default_section="dashboard"):
    """Return to the admin section that initiated the action and remember it."""
    allowed_sections = {
        "dashboard", "banners", "best-sellers", "reviews", "videos",
        "categories", "products", "stock", "orders", "monthly-report"
    }
    section = (
        request.form.get("return_to")
        or request.args.get("section")
        or request.args.get("_anchor")
        or session.get("admin_active_section")
        or default_section
    )
    section = str(section).strip().lstrip("#")
    if section not in allowed_sections:
        section = default_section if default_section in allowed_sections else "dashboard"
    session["admin_active_section"] = section
    return redirect(url_for("admin", section=section) + "#" + section)

# =========================================================
# ADMIN LOGIN
# =========================================================

@app.route("/admin-login", methods=["GET", "POST"])
def admin_login():

    if request.method == "GET" and session.get("admin_logged_in"):
        return admin_section_redirect()

    error = None

    if request.method == "POST":

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if (secrets.compare_digest(username, ADMIN_USERNAME)
                and secrets.compare_digest(password, ADMIN_PASSWORD)):

            session.clear()
            session.permanent = True
            session["admin_logged_in"] = True
            session["admin_username"] = username

            return admin_section_redirect()

        error = "Invalid username or password!"

    return render_template(
        "admin_login.html",
        error=error
    )


# =========================================================
# CATEGORY ADMIN ROUTES
# =========================================================

@app.route("/admin/add-category", methods=["POST"])
@admin_required
def admin_add_category():

    category_name = request.form.get("category_name", "").strip()
    file = request.files.get("category_image")

    if not category_name:
        flash("Please enter a category name.")
        return admin_section_redirect()

    if not file or not file.filename:
        flash("Please select a category image.")
        return admin_section_redirect()

    if not allowed_file(file.filename):
        flash("Only PNG, JPG, JPEG, and WEBP images are allowed.")
        return admin_section_redirect()

    categories = get_categories()

    if category_exists(category_name, categories):
        flash("This category already exists.")
        return admin_section_redirect()

    filename = upload_banner_image(file, "category")

    if not filename:
        flash("Unable to upload category image.")
        return admin_section_redirect()

    categories.append(category_name)
    save_categories(categories)

    images = get_category_images()
    images[category_name] = filename
    save_category_images(images)

    flash(f'"{category_name}" category added successfully!')
    return admin_section_redirect()


@app.route("/admin/edit-category/<int:category_index>", methods=["POST"])
@admin_required
def admin_edit_category(category_index):

    categories = get_categories()

    if category_index < 0 or category_index >= len(categories):
        flash("Category not found.")
        return admin_section_redirect()

    new_name = request.form.get("new_name", "").strip()

    if not new_name:
        flash("Category name cannot be empty.")
        return admin_section_redirect()

    old_name = categories[category_index]

    if new_name.casefold() != old_name.casefold():
        if category_exists(new_name, categories):
            flash("A category with this name already exists.")
            return admin_section_redirect()

    categories[category_index] = new_name
    save_categories(categories)

    images = get_category_images()

    if old_name in images:
        images[new_name] = images.pop(old_name)
        save_category_images(images)

    products = get_products()
    updated_count = 0

    for product in products:

        current_category = str(product.get("category", "")).strip()

        if current_category.casefold() == old_name.casefold():
            product["category"] = new_name
            updated_count += 1

    save_products(products)

    flash(
        f'Category renamed to "{new_name}". '
        f'{updated_count} existing product(s) updated.'
    )

    return admin_section_redirect()


@app.route("/admin/delete-category/<int:category_index>", methods=["POST"])
@admin_required
def admin_delete_category(category_index):

    categories = get_categories()

    if category_index < 0 or category_index >= len(categories):
        flash("Category not found.")
        return admin_section_redirect()

    category_name = categories[category_index]
    products = get_products()

    assigned_products = [
        product for product in products
        if str(product.get("category", "")).strip().casefold()
        == category_name.casefold()
    ]

    if assigned_products:
        flash(
            f'Cannot delete "{category_name}". '
            f'{len(assigned_products)} product(s) are using this category. '
            'Move those products to another category first.'
        )
        return admin_section_redirect()

    images = get_category_images()
    old_image = images.pop(category_name, None)

    categories.pop(category_index)

    save_categories(categories)
    save_category_images(images)

    delete_category_image_file(old_image)

    flash(f'"{category_name}" category deleted successfully!')
    return admin_section_redirect()


@app.route("/admin/update-category-image/<int:category_index>", methods=["POST"])
@admin_required
def admin_update_category_image(category_index):

    categories = get_categories()

    if category_index < 0 or category_index >= len(categories):
        flash("Category not found.")
        return admin_section_redirect()

    category_name = categories[category_index]
    file = request.files.get("category_image")

    if not file or not file.filename:
        flash("Please select a category image.")
        return admin_section_redirect()

    if not allowed_file(file.filename):
        flash("Only PNG, JPG, JPEG, and WEBP images are allowed.")
        return admin_section_redirect()

    filename = upload_banner_image(file, "category")

    if not filename:
        flash("Unable to upload category image.")
        return admin_section_redirect()

    images = get_category_images()
    old_image = images.get(category_name)

    images[category_name] = filename
    save_category_images(images)

    delete_category_image_file(old_image)

    flash(f'"{category_name}" image updated successfully!')
    return admin_section_redirect()


# =========================================================
# UPDATE HERO BANNER
# =========================================================

@app.route("/admin/update-banner", methods=["POST"])
@admin_required
def update_banner():

    file = request.files.get("banner")

    if not file or not file.filename:
        flash("Please choose a homepage banner image.")
        return admin_section_redirect()

    if not allowed_file(file.filename):
        flash("Only PNG, JPG, JPEG, and WEBP images are allowed.")
        return admin_section_redirect()

    filename = upload_banner_image(file, "homepage-banner")

    if not filename:
        flash("Unable to upload homepage banner.")
        return admin_section_redirect()

    save_banner(filename)
    slides = get_hero_slides()
    if slides:
        slides[0]["image"] = filename
        save_hero_slides(slides)
    flash("Homepage hero banner updated successfully!")

    return admin_section_redirect()


# =========================================================
# UPDATE BRAND BANNER
# =========================================================

@app.route("/admin/update-brand-banner", methods=["POST"])
@admin_required
def update_brand_banner():

    file = request.files.get("brand_banner")

    if not file or not file.filename:
        flash("Please choose a brand banner image.")
        return admin_section_redirect()

    if not allowed_file(file.filename):
        flash("Only PNG, JPG, JPEG, and WEBP images are allowed.")
        return admin_section_redirect()

    filename = upload_banner_image(file, "brand-banner")

    if not filename:
        flash("Unable to upload brand banner.")
        return admin_section_redirect()

    save_brand_banner(filename)
    flash("Brand banner updated successfully!")

    return admin_section_redirect()


# =========================================================
# GENFIT HOMEPAGE CONTENT MANAGEMENT
# =========================================================

@app.route("/admin/add-hero-slide", methods=["POST"])
@admin_required
def admin_add_hero_slide():
    slides = get_hero_slides()
    if len(slides) >= 6:
        flash("You can keep a maximum of 6 hero banners.")
        return admin_section_redirect("banners")

    file = request.files.get("slide_image")
    if not file or not file.filename or not allowed_file(file.filename):
        flash("Choose a valid JPG, PNG or WEBP banner image.")
        return admin_section_redirect("banners")

    filename = upload_banner_image(file, "hero-slide")
    if not filename:
        flash("Banner upload failed. Check the 100 MB per-image limit.")
        return admin_section_redirect("banners")

    slides.append({
        "id": uuid.uuid4().hex,
        "image": filename,
        "heading": request.form.get("heading", "WEAR YOUR OWN STYLE.").strip()[:120],
        "description": request.form.get("description", "Discover premium essentials and modern streetwear.").strip()[:300],
        "button_text": request.form.get("button_text", "SHOP NOW").strip()[:40] or "SHOP NOW",
        "product_id": request.form.get("product_id", "").strip()
    })
    save_hero_slides(slides)
    flash("Hero slide added successfully!")
    return admin_section_redirect("banners")


@app.route("/admin/update-hero-slide/<slide_id>", methods=["POST"])
@admin_required
def admin_update_hero_slide(slide_id):
    slides = get_hero_slides()
    slide = next((item for item in slides if str(item.get("id")) == str(slide_id)), None)
    if slide is None:
        flash("Banner slide not found.")
        return admin_section_redirect("banners")

    file = request.files.get("slide_image")
    new_filename = None
    if file and file.filename:
        if not allowed_file(file.filename):
            flash("Banner must be JPG, PNG or WEBP.")
            return admin_section_redirect("banners")
        new_filename = upload_banner_image(file, "hero-slide")
        if not new_filename:
            flash("Banner upload failed. Check the 100 MB per-image limit.")
            return admin_section_redirect("banners")

    old_filename = slide.get("image", "")
    if new_filename:
        slide["image"] = new_filename
    # Remove obsolete mobile-image metadata; the single image is shared across devices.
    slide.pop("mobile_image", None)
    slide["heading"] = request.form.get("heading", slide.get("heading", "")).strip()[:120]
    slide["description"] = request.form.get("description", slide.get("description", "")).strip()[:300]
    slide["button_text"] = request.form.get("button_text", slide.get("button_text", "SHOP NOW")).strip()[:40] or "SHOP NOW"
    slide["product_id"] = request.form.get("product_id", slide.get("product_id", "")).strip()
    save_hero_slides(slides)

    if new_filename and old_filename and old_filename != new_filename:
        delete_uploaded_image(old_filename)
    flash("Hero slide updated successfully!")
    return admin_section_redirect("banners")


@app.route("/admin/delete-hero-slide/<slide_id>", methods=["POST"])
@admin_required
def admin_delete_hero_slide(slide_id):
    slides = get_hero_slides()
    remaining = [slide for slide in slides if str(slide.get("id")) != slide_id]
    if len(remaining) != len(slides):
        removed = next((x for x in slides if str(x.get("id")) == slide_id), {})
        save_hero_slides(remaining)
        delete_uploaded_image(removed.get("image"))
        flash("Hero slide deleted.")
    return admin_section_redirect("banners")


@app.route("/admin/toggle-best-seller/<int:product_id>", methods=["POST"])
@admin_required
def admin_toggle_best_seller(product_id):
    products = get_products()
    for product in products:
        if safe_int(product.get("id")) == product_id:
            product["is_best_seller"] = request.form.get("is_best_seller") == "1"
            save_products(products)
            flash("Best Seller status updated.")
            break
    return admin_section_redirect("best-sellers")


@app.route("/admin/toggle-new-arrival/<int:product_id>", methods=["POST"])
@admin_required
def admin_toggle_new_arrival(product_id):
    products = get_products()
    for product in products:
        if safe_int(product.get("id")) == product_id:
            product["is_new_arrival"] = request.form.get("is_new_arrival") == "1"
            save_products(products)
            flash("New Arrival status updated.")
            break
    return admin_section_redirect("best-sellers")


@app.route("/admin/add-review", methods=["POST"])
@admin_required
def admin_add_review():
    name = request.form.get("customer_name", "").strip()
    review_text = request.form.get("review_text", "").strip()
    rating = safe_int(request.form.get("rating"), 5)
    if not name or not review_text or rating < 1 or rating > 5:
        flash("Enter customer name, review and a rating from 1 to 5.")
        return admin_section_redirect("reviews")
    reviews = get_reviews()
    reviews.append({"id": uuid.uuid4().hex, "customer_name": name[:80],
                    "rating": rating, "review_text": review_text[:600], "active": True})
    save_reviews(reviews)
    flash("Customer review added.")
    return admin_section_redirect("reviews")


@app.route("/admin/delete-review/<review_id>", methods=["POST"])
@admin_required
def admin_delete_review(review_id):
    reviews = get_reviews()
    save_reviews([r for r in reviews if str(r.get("id")) != review_id])
    flash("Review deleted.")
    return admin_section_redirect("reviews")


@app.route("/admin/update-review/<review_id>", methods=["POST"])
@admin_required
def admin_update_review(review_id):
    reviews = get_reviews()
    for review in reviews:
        if str(review.get("id")) == review_id:
            review["customer_name"] = request.form.get("customer_name", "").strip()[:80]
            review["review_text"] = request.form.get("review_text", "").strip()[:600]
            review["rating"] = max(1, min(5, safe_int(request.form.get("rating"), 5)))
            break
    save_reviews(reviews)
    flash("Review updated.")
    return admin_section_redirect("reviews")


@app.route("/admin/add-video", methods=["POST"])
@admin_required
def admin_add_video():
    file = request.files.get("video_file")
    product_id = request.form.get("product_id", "").strip()
    valid_extension = bool(file and file.filename and "." in file.filename and file.filename.rsplit(".", 1)[1].lower() in ALLOWED_VIDEO_EXTENSIONS)
    valid_mimetype = bool(file and file.mimetype in {"video/mp4", "video/webm", "application/octet-stream"})
    if not valid_extension or not valid_mimetype:
        flash("Only valid MP4 and WebM video files are allowed.")
        return admin_section_redirect("videos")
    if file_size_bytes(file) > MAX_VIDEO_BYTES:
        flash("Video is larger than the 500 MB limit.")
        return admin_section_redirect("videos")
    products = get_products()
    product = next((p for p in products if str(p.get("id")) == product_id), None)
    if not product:
        flash("Select a valid product for this video.")
        return admin_section_redirect("videos")
    extension = file.filename.rsplit(".", 1)[1].lower()
    filename = f"product-video-{uuid.uuid4().hex}.{extension}"
    file.save(VIDEO_UPLOAD_FOLDER / filename)
    videos = get_videos()
    videos.append({"id": uuid.uuid4().hex, "filename": filename,
                   "product_id": product.get("id"), "product_name": product.get("name", "Product"),
                   "created_at": time.strftime("%Y-%m-%d %H:%M:%S")})
    save_videos(videos)
    flash("Product video uploaded successfully.")
    return admin_section_redirect("videos")


@app.route("/admin/delete-video/<video_id>", methods=["POST"])
@admin_required
def admin_delete_video(video_id):
    videos = get_videos()
    removed = next((v for v in videos if str(v.get("id")) == video_id), None)
    save_videos([v for v in videos if str(v.get("id")) != video_id])
    if removed:
        safe_name = Path(str(removed.get("filename", ""))).name
        video_path = VIDEO_UPLOAD_FOLDER / safe_name
        if video_path.is_file():
            video_path.unlink()
        flash("Product video deleted.")
    return admin_section_redirect("videos")


# =========================================================
# ADMIN DASHBOARD
# =========================================================

@app.route("/admin")
@admin_required
def admin():

    products = get_products()
    orders = get_orders()

    total_products = len(products)

    available_products = sum(
        1 for product in products
        if safe_int(product.get("stock", 0)) > 5
    )

    low_stock_products = sum(
        1 for product in products
        if 0 < safe_int(product.get("stock", 0)) <= 5
    )

    out_of_stock_products = sum(
        1 for product in products
        if safe_int(product.get("stock", 0)) == 0
    )

    orders = sorted(
        orders,
        key=lambda item: item.get("created_at", ""),
        reverse=True
    )

    total_orders = len(orders)
    total_customers = len(get_customers())
    total_revenue = round(sum(
        safe_float(order.get("total", 0))
        for order in orders
        if (order.get("order_status") == "Delivered" and not order.get("payment_demo"))
        or (not order.get("payment_demo") and order.get("payment_status") in ["Paid", "Captured", "Success"])
    ), 2)

    pending_orders = sum(
        1 for order in orders
        if order.get("order_status") in [
            "Payment Pending", "Confirmed", "Processing"
        ]
    )

    completed_orders = sum(
        1 for order in orders
        if order.get("order_status") == "Delivered"
    )

    allowed_admin_sections = {
        "dashboard", "banners", "best-sellers", "reviews", "videos",
        "categories", "products", "stock", "orders", "monthly-report"
    }
    requested_admin_section = (
        request.args.get("section") or request.args.get("_anchor")
        or session.get("admin_active_section") or "dashboard"
    ).lstrip("#")
    if requested_admin_section not in allowed_admin_sections:
        requested_admin_section = "dashboard"
    session["admin_active_section"] = requested_admin_section

    return render_template(
        "admin.html",
        initial_admin_section=requested_admin_section,
        products=products,
        categories=get_categories(),
        category_images=get_category_images(),
        total_products=total_products,
        available_products=available_products,
        low_stock_products=low_stock_products,
        out_of_stock_products=out_of_stock_products,
        banner_image=get_banner(),
        hero_slides=get_hero_slides(),
        brand_banner_image=get_brand_banner(),
        reviews=get_reviews(),
        videos=get_videos(),
        orders=orders,
        total_orders=total_orders,
        total_customers=total_customers,
        total_revenue=total_revenue,
        pending_orders=pending_orders,
        completed_orders=completed_orders,
        order_statuses=ORDER_STATUSES
    )


# =========================================================
# ADD NEW PRODUCT
# =========================================================

@app.route("/admin/add-product", methods=["GET", "POST"])
@admin_required
def admin_add_product():

    categories = get_categories()

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        category_name = request.form.get("category", "").strip()
        gender = request.form.get("gender", "").strip()
        brand = request.form.get("brand", "").strip()
        description = request.form.get("description", "").strip()

        mrp = request.form.get("mrp", type=float)
        selling_price = request.form.get("selling_price", type=float)

        rating = request.form.get("rating", type=float)
        review_count = request.form.get("review_count", type=int)

        if (
            not name
            or not category_name
            or mrp is None
            or selling_price is None
        ):
            flash("Please fill in all required fields.")
            return redirect(url_for("admin_add_product"))

        cost_price_input = safe_float(request.form.get("cost_price", 0), -1)
        gst_rate_input = safe_float(request.form.get("gst_rate", 0), -1)
        if cost_price_input < 0 or gst_rate_input not in [0, 5, 12, 18, 28]:
            flash("Enter a valid non-negative cost price and GST rate.")
            return redirect(url_for("admin_add_product"))

        if not category_exists(category_name, categories):
            flash("Please select a valid category.")
            return redirect(url_for("admin_add_product"))

        if (
            mrp <= 0
            or selling_price <= 0
            or selling_price > mrp
        ):
            flash(
                "Selling Price must be greater than 0 "
                "and cannot exceed MRP."
            )
            return redirect(url_for("admin_add_product"))

        if rating is None or not 0 <= rating <= 5:
            flash("Rating must be between 0 and 5.")
            return redirect(url_for("admin_add_product"))

        if review_count is None or review_count < 0:
            flash("Please enter a valid review count.")
            return redirect(url_for("admin_add_product"))

        if "variants_json" in request.form:

            variants, error = process_variant_form(
                request.form.get("variants_json", "")
            )

            if error:
                flash(error)
                return redirect(url_for("admin_add_product"))

        else:

            color = request.form.get("color", "").strip()
            sizes = request.form.getlist("sizes")
            image_files = get_uploaded_images()

            if not sizes:
                flash("Please select at least one product size.")
                return redirect(url_for("admin_add_product"))

            if not image_files:
                flash("Please upload at least one product image.")
                return redirect(url_for("admin_add_product"))

            if any(
                not allowed_file(file.filename)
                for file in image_files
            ):
                flash(
                    "Only PNG, JPG, JPEG, and WEBP images are allowed."
                )
                return redirect(url_for("admin_add_product"))

            size_stock = get_size_stock_from_form(sizes)

            if size_stock is None:
                flash(
                    "Please enter valid stock for every selected size."
                )
                return redirect(url_for("admin_add_product"))

            uploaded_images = []

            for file in image_files:

                filename = upload_banner_image(file, "product")

                if not filename:
                    flash("Unable to upload product images.")
                    return redirect(url_for("admin_add_product"))

                uploaded_images.append(filename)

            variants = [{
                "id": make_variant_id(color),
                "color": color or "Default",
                "color_hex": "#A4B99A",
                "images": uploaded_images,
                "image": uploaded_images[0],
                "sizes": sizes,
                "size_stock": size_stock,
                "stock": sum(size_stock.values())
            }]

        discount = calculate_discount(mrp, selling_price)
        products = get_products()

        new_product = {
            "id": get_next_product_id(products),
            "name": name,
            "category": category_name,
            "gender": gender,
            "brand": brand,
            "description": description,
            "cost_price": safe_float(request.form.get("cost_price", 0)),
            "hsn_code": request.form.get("hsn_code", "").strip()[:20],
            "gst_rate": safe_float(request.form.get("gst_rate", 0)),
            "mrp": mrp,
            "discount": discount,
            "selling_price": selling_price,
            "price": selling_price,
            "rating": rating,
            "review_count": review_count,
            "is_new_arrival": (
                request.form.get("is_new_arrival") == "true"
            )
        }

        try:
            new_product["size_chart"] = parse_size_chart_form(request.form.get("size_chart_json", ""), category_name)
        except ValueError as error:
            flash(str(error))
            return redirect(url_for("admin_add_product"))

        sync_product_from_variants(new_product, variants)

        products.append(new_product)
        save_products(products)
        audit_event("Product added", name)

        flash("New product added successfully!")

        return admin_section_redirect("products")

    return render_template(
        "admin_add_product.html",
        categories=categories,
        size_chart_types=SIZE_CHART_TYPES
    )


# =========================================================
# EDIT PRODUCT
# =========================================================

@app.route("/admin/edit-product/<int:product_id>", methods=["GET", "POST"])
@admin_required
def admin_edit_product(product_id):

    products = get_products()
    categories = get_categories()

    selected_product = next(
        (
            product for product in products
            if safe_int(product.get("id", 0)) == product_id
        ),
        None
    )

    if selected_product is None:
        flash("Product not found.")
        return admin_section_redirect()

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        category_name = request.form.get("category", "").strip()
        gender = request.form.get("gender", "").strip()
        brand = request.form.get("brand", "").strip()
        description = request.form.get("description", "").strip()

        mrp = request.form.get("mrp", type=float)
        selling_price = request.form.get("selling_price", type=float)

        if selling_price is None:

            discount_input = request.form.get(
                "discount",
                type=float
            )

            if mrp is None:
                mrp = request.form.get("price", type=float)
                discount_input = 0

            if discount_input is None:
                discount_input = 0

            if mrp is not None:
                selling_price = calculate_selling_price(
                    mrp,
                    discount_input
                )

        rating = request.form.get(
            "rating",
            type=float,
            default=selected_product.get("rating", 0)
        )

        review_count = request.form.get(
            "review_count",
            type=int,
            default=selected_product.get("review_count", 0)
        )

        if (
            not name
            or not category_name
            or mrp is None
            or selling_price is None
        ):
            flash("Please fill in all required fields.")
            return redirect(
                url_for(
                    "admin_edit_product",
                    product_id=product_id
                )
            )

        cost_price_input = safe_float(request.form.get("cost_price", selected_product.get("cost_price", 0)), -1)
        gst_rate_input = safe_float(request.form.get("gst_rate", selected_product.get("gst_rate", 0)), -1)
        if cost_price_input < 0 or gst_rate_input not in [0, 5, 12, 18, 28]:
            flash("Enter a valid non-negative cost price and GST rate.")
            return redirect(url_for("admin_edit_product", product_id=product_id))

        if not category_exists(category_name, categories):
            flash("Please select a valid category.")
            return redirect(
                url_for(
                    "admin_edit_product",
                    product_id=product_id
                )
            )

        if (
            mrp <= 0
            or selling_price <= 0
            or selling_price > mrp
        ):
            flash("Please enter a valid MRP and Selling Price.")
            return redirect(
                url_for(
                    "admin_edit_product",
                    product_id=product_id
                )
            )

        if rating is None or not 0 <= rating <= 5:
            flash("Rating must be between 0 and 5.")
            return redirect(
                url_for(
                    "admin_edit_product",
                    product_id=product_id
                )
            )

        if review_count is None or review_count < 0:
            flash("Please enter a valid review count.")
            return redirect(
                url_for(
                    "admin_edit_product",
                    product_id=product_id
                )
            )

        existing_variants = normalize_product_variants(
            selected_product
        )

        if "variants_json" in request.form:

            variants, error = process_variant_form(
                request.form.get("variants_json", ""),
                existing_variants=existing_variants
            )

            if error:
                flash(error)
                return redirect(
                    url_for(
                        "admin_edit_product",
                        product_id=product_id
                    )
                )

        else:

            color = request.form.get(
                "color",
                selected_product.get("color", "")
            ).strip()

            submitted_sizes = request.form.getlist("sizes")

            first_variant = dict(existing_variants[0])

            sizes = (
                submitted_sizes
                if submitted_sizes
                else first_variant.get("sizes", [])
            )

            size_stock = first_variant.get("size_stock", {})

            if submitted_sizes:

                size_stock = get_size_stock_from_form(sizes)

                if size_stock is None:
                    flash(
                        "Please enter valid stock for every selected size."
                    )
                    return redirect(
                        url_for(
                            "admin_edit_product",
                            product_id=product_id
                        )
                    )

            image_files = get_uploaded_images()
            images = list(first_variant.get("images", []))

            if image_files:

                if any(
                    not allowed_file(file.filename)
                    for file in image_files
                ):
                    flash(
                        "Only PNG, JPG, JPEG, and WEBP images are allowed."
                    )
                    return redirect(
                        url_for(
                            "admin_edit_product",
                            product_id=product_id
                        )
                    )

                uploaded_images = []

                for file in image_files:

                    filename = upload_banner_image(file, "product")

                    if not filename:
                        flash("Unable to upload product images.")
                        return redirect(
                            url_for(
                                "admin_edit_product",
                                product_id=product_id
                            )
                        )

                    uploaded_images.append(filename)

                images = uploaded_images

            first_variant.update({
                "id": first_variant.get("id")
                or make_variant_id(color),
                "color": color or "Default",
                "images": images,
                "image": images[0] if images else "",
                "sizes": sizes,
                "size_stock": size_stock,
                "stock": sum(
                    safe_int(value)
                    for value in size_stock.values()
                )
            })

            variants = [first_variant] + existing_variants[1:]

        discount = calculate_discount(mrp, selling_price)

        selected_product.update({
            "name": name,
            "category": category_name,
            "gender": gender,
            "brand": brand,
            "description": description,
            "cost_price": safe_float(request.form.get("cost_price", selected_product.get("cost_price", 0))),
            "hsn_code": request.form.get("hsn_code", selected_product.get("hsn_code", "")).strip()[:20],
            "gst_rate": safe_float(request.form.get("gst_rate", selected_product.get("gst_rate", 0))),
            "mrp": mrp,
            "discount": discount,
            "selling_price": selling_price,
            "price": selling_price,
            "rating": rating,
            "review_count": review_count,
            "is_new_arrival": (
                request.form.get("is_new_arrival") == "true"
                if "is_new_arrival" in request.form
                else selected_product.get("is_new_arrival", False)
            )
        })

        try:
            selected_product["size_chart"] = parse_size_chart_form(
                request.form.get("size_chart_json", ""), category_name, selected_product.get("size_chart")
            )
        except ValueError as error:
            flash(str(error))
            return redirect(url_for("admin_edit_product", product_id=product_id))

        sync_product_from_variants(selected_product, variants)

        save_products(products)
        audit_event("Product updated", f"{product_id}: {name}")

        flash("Product updated successfully!")

        return admin_section_redirect("products")

    return render_template(
        "admin_edit_product.html",
        product=selected_product,
        categories=categories,
        size_chart_types=SIZE_CHART_TYPES,
        size_chart=normalize_size_chart(selected_product.get("size_chart"), selected_product.get("category", ""))
    )


# =========================================================
# DELETE PRODUCT
# =========================================================

@app.route("/admin/delete-product/<int:product_id>", methods=["POST"])
@admin_required
def admin_delete_product(product_id):

    products = get_products()

    updated_products = [
        product for product in products
        if safe_int(product.get("id", 0)) != product_id
    ]

    if len(updated_products) == len(products):
        flash("Product not found.")

    else:
        save_products(updated_products)
        flash("Product deleted successfully!")

    return admin_section_redirect()


# =========================================================
# UPDATE PRODUCT STOCK - OLD AGGREGATE ROUTE
# =========================================================

@app.route("/admin/update-stock", methods=["POST"])
@admin_required
def update_stock():

    product_id = request.form.get("product_id", type=int)
    new_stock = request.form.get("stock", type=int)

    if (
        product_id is None
        or new_stock is None
        or new_stock < 0
    ):
        flash("Please enter a valid stock quantity.")
        return admin_section_redirect()

    products = get_products()

    for product in products:

        if safe_int(product.get("id", 0)) != product_id:
            continue

        variants = normalize_product_variants(product)

        current_stock = sum(
            safe_int(variant.get("stock", 0))
            for variant in variants
        )

        difference = new_stock - current_stock

        if difference > 0:

            first = variants[0]

            if first.get("sizes"):
                first_size = first["sizes"][0]
                first["size_stock"][first_size] = (
                    safe_int(first["size_stock"].get(first_size, 0))
                    + difference
                )
            else:
                first["stock"] = (
                    safe_int(first.get("stock", 0))
                    + difference
                )

        elif difference < 0:

            remaining = abs(difference)

            for variant in variants:

                for size in variant.get("sizes", []):

                    available = safe_int(
                        variant.get("size_stock", {}).get(size, 0)
                    )

                    reduction = min(available, remaining)

                    variant["size_stock"][size] = (
                        available - reduction
                    )

                    remaining -= reduction

                    if remaining == 0:
                        break

                if remaining == 0:
                    break

                if not variant.get("sizes"):

                    available = safe_int(
                        variant.get("stock", 0)
                    )

                    reduction = min(available, remaining)

                    variant["stock"] = available - reduction
                    remaining -= reduction

                if remaining == 0:
                    break

        for variant in variants:

            if variant.get("sizes"):
                variant["stock"] = sum(
                    safe_int(value)
                    for value in variant.get("size_stock", {}).values()
                )

        sync_product_from_variants(product, variants)

        save_products(products)

        flash("Product stock updated successfully!")
        break

    else:
        flash("Product not found.")

    return admin_section_redirect()


# =========================================================
# UPDATE STOCK - COLOUR AND SIZE WISE
# =========================================================

@app.route("/admin/update-variant-stock", methods=["POST"])
@admin_required
def update_variant_stock():

    product_id = request.form.get("product_id", type=int)
    variant_id = request.form.get("variant_id", "").strip()
    size = request.form.get("size", "").strip().upper()
    new_stock = request.form.get("stock", type=int)

    if (
        product_id is None
        or not variant_id
        or size not in ALLOWED_SIZES
        or new_stock is None
        or new_stock < 0
    ):
        flash("Please enter valid variant stock details.")
        return admin_section_redirect()

    products = get_products()

    selected_product = next(
        (
            item for item in products
            if safe_int(item.get("id", 0)) == product_id
        ),
        None
    )

    if not selected_product:
        flash("Product not found.")
        return admin_section_redirect()

    variants = normalize_product_variants(selected_product)

    selected_variant = next(
        (
            variant for variant in variants
            if str(variant.get("id", "")) == variant_id
        ),
        None
    )

    if not selected_variant:
        flash("Colour variant not found.")
        return admin_section_redirect()

    if size not in selected_variant.get("sizes", []):
        flash("This size is not available for the selected colour.")
        return admin_section_redirect()

    selected_variant.setdefault("size_stock", {})
    selected_variant["size_stock"][size] = new_stock

    selected_variant["stock"] = sum(
        safe_int(value)
        for value in selected_variant["size_stock"].values()
    )

    sync_product_from_variants(selected_product, variants)
    save_products(products)

    flash(
        f"Stock updated: {selected_product.get('name')} - "
        f"{selected_variant.get('color')} - {size}."
    )

    return admin_section_redirect()


# =========================================================
# UPDATE ORDER STATUS
# =========================================================

@app.route("/admin/update-order-status", methods=["POST"])
@admin_required
def admin_update_order_status():

    order_id = request.form.get("order_id", "").strip()
    new_status = request.form.get("order_status", "").strip()

    return_to_business = request.form.get("return_to_business") == "1"
    if not order_id or new_status not in ORDER_STATUSES:
        flash("Please select a valid order status.")
        return redirect(url_for("business_center", tab="rto")) if return_to_business else admin_section_redirect()

    orders = get_orders()

    selected_order = next(
        (
            order for order in orders
            if str(order.get("order_id", "")) == order_id
        ),
        None
    )

    if not selected_order:
        flash("Order not found.")
        return redirect(url_for("business_center", tab="rto")) if return_to_business else admin_section_redirect()

    selected_order["order_status"] = new_status
    selected_order["status_updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    if new_status == "Delivered":
        selected_order["delivered_at"] = selected_order["status_updated_at"]
    selected_order["tracking_id"] = request.form.get("tracking_id", "").strip()[:100]
    selected_order["courier_name"] = request.form.get("courier_name", "").strip()[:100]
    tracking_url = request.form.get("tracking_url", "").strip()
    if tracking_url and not re.match(r"^https://", tracking_url, re.I):
        flash("Tracking link must start with https://")
        return redirect(url_for("business_center", tab="rto")) if return_to_business else admin_section_redirect()
    selected_order["tracking_url"] = tracking_url[:500]

    # Payment status is intentionally not changed here.
    save_orders(orders)
    audit_event("Order status updated", f"{order_id} → {new_status}")

    flash(f"Order {order_id} status updated to {new_status}.")

    return redirect(url_for("business_center", tab="rto")) if return_to_business else admin_section_redirect()


# =========================================================
# ADMIN LOGOUT
# =========================================================

@app.route("/admin-logout", methods=["POST"])
@admin_required
def admin_logout():

    session.pop("admin_logged_in", None)
    session.pop("admin_username", None)
    session.pop("admin_active_section", None)
    session.pop("business_return_unlocked", None)
    session.pop("business_return_last_activity", None)

    return redirect(url_for("home"))


# =========================================================
# PREVENT ADMIN PAGE CACHING
# =========================================================

@app.after_request
def prevent_admin_cache(response):

    if request.path.startswith("/admin"):
        response.headers["Cache-Control"] = (
            "no-store, no-cache, must-revalidate"
        )
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"

    return response


# =========================================================
# FILE SIZE ERROR
# =========================================================

@app.errorhandler(413)
def file_too_large(error):

    flash(
        "Uploaded files are too large. "
        "Maximum total upload size is 25 MB."
    )

    return admin_section_redirect()


# =========================================================
# 404 ERROR
# =========================================================

@app.errorhandler(404)
def page_not_found(error):

    return """
    <h1>404 - Page Not Found</h1>
    <a href="/">Go to Home Page</a>
    """, 404



# =========================================================
# CLOTHYFIT BUSINESS OPERATIONS (returns, coupons, analytics, backup, support)
# =========================================================


FEATURE_DATA_DIR = Path("/tmp/data") if os.environ.get("VERCEL") else BASE_DIR / "data"
BACKUP_DIR = Path("/tmp/backups") if os.environ.get("VERCEL") else BASE_DIR / "backups"

FEATURE_DATA_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_DIR.mkdir(parents=True, exist_ok=True)



def feature_list(name):
    """Load a feature collection from MongoDB when configured, else JSON."""
    docs = _mongo_get_list(name)
    if docs is not None:
        return docs
    path = FEATURE_DATA_DIR / (name + ".json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_feature_list(name, values):
    if _mongo_replace_list(name, values, "id"):
        return
    save_json_file(FEATURE_DATA_DIR / (name + ".json"), values)


def audit_event(action, details=""):
    logs = feature_list("admin_activity")
    logs.insert(0, {"id": uuid.uuid4().hex, "admin": session.get("admin_username", "admin"),
                    "action": str(action)[:100], "details": str(details)[:500],
                    "created_at": time.strftime("%Y-%m-%d %H:%M:%S")})
    save_feature_list("admin_activity", logs[:2000])


def create_backup():
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = BACKUP_DIR / f"clothyfit_backup_{stamp}.zip"
    with ZipFile(target, "w", ZIP_DEFLATED) as zf:
        for path in [PRODUCTS_FILE, CUSTOMERS_FILE, ORDERS_FILE, SETTINGS_FILE, REVIEWS_FILE, VIDEOS_FILE]:
            if path.exists(): zf.write(path, arcname=path.name)
        if FEATURE_DATA_DIR.exists():
            for path in FEATURE_DATA_DIR.glob("*.json"): zf.write(path, arcname=f"data/{path.name}")
        db = mongo_db()
        if db is not None:
            for collection in ["products", "customers", "orders", "reviews", "videos", "site_settings", "returns", "coupons", "complaints", "admin_activity"]:
                docs = list(db[collection].find({}, {"_id": 0}))
                if docs:
                    zf.writestr(f"mongodb_export/{collection}.json", json.dumps(docs, ensure_ascii=False, indent=2, default=str))
        if UPLOAD_FOLDER.exists():
            for path in UPLOAD_FOLDER.rglob("*"):
                if path.is_file(): zf.write(path, arcname=str(Path("static/uploads") / path.relative_to(UPLOAD_FOLDER)))
    # Retain the latest 30 automatic/manual archives.
    archives = sorted(BACKUP_DIR.glob("clothyfit_backup_*.zip"), key=lambda x: x.stat().st_mtime, reverse=True)
    for old in archives[30:]:
        try: old.unlink()
        except OSError: pass
    return target


def maybe_daily_backup():
    marker = BACKUP_DIR / ".last_daily_backup"
    today = datetime.now().date().isoformat()
    try: previous = marker.read_text(encoding="utf-8").strip()
    except OSError: previous = ""
    if previous != today:
        create_backup()
        marker.write_text(today, encoding="utf-8")


@app.route("/admin/business-return/login", methods=["GET", "POST"])
@admin_required
def business_return_login():
    if session.get("business_return_unlocked"):
        last_activity = session.get("business_return_last_activity", 0)
        if time.time() - float(last_activity or 0) <= BUSINESS_RETURN_IDLE_SECONDS:
            return redirect(url_for("business_center"))
        session.pop("business_return_unlocked", None)
    if request.method == "POST":
        password = request.form.get("password", "")
        if not BUSINESS_RETURN_PASSWORD:
            flash("Set BUSINESS_RETURN_PASSWORD in your .env file first.")
        elif secrets.compare_digest(password, BUSINESS_RETURN_PASSWORD):
            session["business_return_unlocked"] = True
            session["business_return_last_activity"] = time.time()
            session.permanent = True
            return redirect(url_for("business_center"))
        else:
            flash("Incorrect password. Please try again.")
    return render_template("business_return_login.html")


@app.route("/admin/business-return/lock", methods=["POST"])
@admin_required
def business_return_lock():
    session.pop("business_return_unlocked", None)
    session.pop("business_return_last_activity", None)
    flash("Business Return locked.")
    return redirect(url_for("admin"))


@app.route("/terms-and-conditions")
def terms_and_conditions():
    return render_template("terms_and_conditions.html")


@app.route("/admin/business-center")
@admin_required
@business_return_required
def business_center():
    maybe_daily_backup()
    orders = get_orders(); products = get_products()
    returns = feature_list("returns"); coupons = feature_list("coupons"); complaints = feature_list("complaints")
    now = datetime.now()
    gross_revenue = sum(safe_float(o.get("subtotal", o.get("total", 0))) - safe_float(o.get("discount", 0)) for o in orders if not o.get("payment_demo") and o.get("order_status") != "Cancelled" and (o.get("payment_status") in ["Paid", "Captured", "Success"] or o.get("order_status") == "Delivered"))
    cost_total = 0
    for o in orders:
        if o.get("payment_demo") or (o.get("payment_status") not in ["Paid", "Captured", "Success"] and o.get("order_status") != "Delivered") or o.get("order_status") == "Cancelled":
            continue
        for item in o.get("items", []):
            product = next((p for p in products if safe_int(p.get("id")) == safe_int(item.get("product_id"))), {})
            cost_total += safe_float(item.get("cost_price", product.get("cost_price", 0))) * safe_int(item.get("quantity", 1))
    profit = round(gross_revenue - cost_total, 2)
    sales_periods = {"Today": 0.0, "Last 7 days": 0.0, "This month": 0.0}
    today = datetime.now().date()
    for order in orders:
        if order.get("payment_demo") or order.get("order_status") == "Cancelled": continue
        if order.get("payment_status") not in ["Paid", "Captured", "Success"] and order.get("order_status") != "Delivered": continue
        try: order_day = datetime.strptime(order.get("created_at", ""), "%Y-%m-%d %H:%M:%S").date()
        except ValueError: continue
        amount = safe_float(order.get("total", 0))
        if order_day == today: sales_periods["Today"] += amount
        if 0 <= (today - order_day).days < 7: sales_periods["Last 7 days"] += amount
        if order_day.year == today.year and order_day.month == today.month: sales_periods["This month"] += amount
    sales_periods = {k: round(v, 2) for k, v in sales_periods.items()}
    low_stock = []
    for product in products:
        variants = normalize_product_variants(product)
        for variant in variants:
            for size, qty in (variant.get("size_stock") or {}).items():
                if safe_int(qty) <= 5:
                    images = variant.get("images") or product.get("images") or []
                    image = (images[0] if images else variant.get("image") or product.get("image") or "")
                    low_stock.append({"product": product.get("name"), "category": product.get("category") or "Uncategorized",
                                      "image": image, "color": variant.get("color"), "size": size, "qty": safe_int(qty)})
    categories = sorted({str(p.get("category") or "Uncategorized") for p in products})
    active_tab = request.args.get("tab", "overview")
    allowed_tabs = {"overview", "returns", "rto", "coupons", "analytics", "stock", "support", "backups", "logs"}
    if active_tab not in allowed_tabs:
        active_tab = "overview"
    selected_category = request.args.get("category", "")
    if selected_category:
        low_stock = [x for x in low_stock if x.get("category") == selected_category]
    return render_template("business_center.html", returns=returns, coupons=coupons, complaints=complaints,
                           logs=feature_list("admin_activity")[:100], orders=orders, products=products,
                           low_stock=low_stock, categories=categories, selected_category=selected_category, active_tab=active_tab,
                           gross_revenue=round(gross_revenue,2), gross_profit=profit, sales_periods=sales_periods,
                           backup_files=sorted([x.name for x in BACKUP_DIR.glob("clothyfit_backup_*.zip")], reverse=True)[:10])


@app.route("/admin/returns/<return_id>/update", methods=["POST"])
@admin_required
@business_return_required
def admin_update_return(return_id):
    rows = feature_list("returns"); row = next((x for x in rows if x.get("id") == return_id), None)
    status = request.form.get("status", "")
    if not row or status not in ["Requested", "Approved", "Rejected", "Picked Up", "Received", "Refund Processing", "Refunded", "Exchange Shipped"]:
        abort(400)
    row["status"] = status; row["admin_note"] = request.form.get("admin_note", "")[:500]
    row["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    if status == "Refunded": row["refund_processed_at"] = row["updated_at"]
    save_feature_list("returns", rows); audit_event("Return updated", f"{row.get('order_id')} → {status}")
    flash("Return request updated."); return redirect(url_for("business_center", tab="returns"))


@app.route("/admin/coupons/save", methods=["POST"])
@admin_required
@business_return_required
def admin_save_coupon():
    code = re.sub(r"[^A-Z0-9]", "", request.form.get("code", "").upper())[:24]
    kind = request.form.get("kind", "percent")
    value = safe_float(request.form.get("value"))
    if not code or value <= 0 or kind not in ["percent", "fixed"] or (kind == "percent" and value > 100):
        flash("Enter a valid coupon code and discount."); return redirect(url_for("business_center", tab="coupons"))
    rows = feature_list("coupons"); old = next((x for x in rows if x.get("code") == code), None)
    item = old or {"id": uuid.uuid4().hex, "code": code, "used_count": 0}
    item.update({"kind": kind, "value": value, "minimum_order": safe_float(request.form.get("minimum_order")),
                 "usage_limit": safe_int(request.form.get("usage_limit")), "expires_on": request.form.get("expires_on", ""),
                 "active": request.form.get("active") == "on"})
    if old is None: rows.append(item)
    save_feature_list("coupons", rows); audit_event("Coupon saved", code)
    flash("Coupon saved."); return redirect(url_for("business_center", tab="coupons"))


@app.route("/coupon/apply", methods=["POST"])
def apply_coupon():
    payload = request.get_json(silent=True) or request.form
    code = re.sub(r"[^A-Z0-9]", "", str(payload.get("code", "")).upper())
    cart = safe_float(payload.get("subtotal", 0))
    coupon = next((x for x in feature_list("coupons") if x.get("code") == code and x.get("active")), None)
    error = ""
    if not coupon or cart < safe_float(coupon.get("minimum_order")):
        error = "Coupon is invalid or minimum order value is not met."
    elif coupon.get("expires_on") and coupon["expires_on"] < datetime.now().date().isoformat():
        error = "This coupon has expired."
    elif safe_int(coupon.get("usage_limit")) > 0 and safe_int(coupon.get("used_count")) >= safe_int(coupon.get("usage_limit")):
        error = "Coupon usage limit has been reached."
    if error:
        session.pop("applied_coupon", None)
        if request.is_json: return jsonify({"success": False, "message": error}), 400
        flash(error)
    else:
        session["applied_coupon"] = code
        if request.is_json:
            discount = cart * safe_float(coupon.get("value")) / 100 if coupon.get("kind") == "percent" else safe_float(coupon.get("value"))
            return jsonify({"success": True, "code": code, "discount": round(min(cart, discount), 2), "message": "Coupon applied."})
        flash(f"Coupon {code} applied.")
    return redirect(url_for("checkout"))

@app.route("/admin/backup", methods=["POST"])
@admin_required
@business_return_required
def admin_backup():
    path = create_backup(); audit_event("Manual backup created", path.name)
    return send_file(path, as_attachment=True, download_name=path.name, mimetype="application/zip")


@app.route("/admin/backup/restore/<filename>", methods=["POST"])
@admin_required
@business_return_required
def admin_restore_backup(filename):
    # Restore is deliberately disabled from the browser until a staged restore and validation workflow is added.
    flash("For safety, restore is an offline operation. Extract a verified backup after stopping the app.")
    return redirect(url_for("business_center", tab="backups"))


@app.route("/admin/complaints/<complaint_id>/reply", methods=["POST"])
@admin_required
@business_return_required
def admin_reply_complaint(complaint_id):
    rows = feature_list("complaints"); row = next((x for x in rows if x.get("id") == complaint_id), None)
    if not row: abort(404)
    row["admin_reply"] = request.form.get("reply", "")[:1000]
    row["status"] = request.form.get("status", "In Progress")
    row["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save_feature_list("complaints", rows); audit_event("Customer complaint updated", complaint_id)
    flash("Support response saved."); return redirect(url_for("business_center", tab="support"))


@app.route("/order/<order_id>/actions", methods=["GET", "POST"])
@customer_required
def customer_order_actions(order_id):
    mobile = session.get("customer_mobile")
    orders = get_orders(); order = next((o for o in orders if o.get("order_id") == order_id and str(o.get("customer_mobile")) == str(mobile)), None)
    if not order: abort(404)
    if request.method == "POST":
        action = request.form.get("action")
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        if action == "cancel":
            if order.get("order_status") not in ["Payment Pending", "Confirmed", "Processing"]:
                flash("This order can no longer be cancelled.")
            else:
                # Restore reserved stock exactly once.
                if order.get("stock_reserved") and not order.get("stock_restored"):
                    products = get_products()
                    for line in order.get("items", []):
                        product = next((p for p in products if safe_int(p.get("id")) == safe_int(line.get("product_id"))), None)
                        if product:
                            variants = normalize_product_variants(product)
                            variant = next((v for v in variants if str(v.get("id")) == str(line.get("variant_id"))), None)
                            if variant:
                                size = str(line.get("size", "")).upper()
                                variant.setdefault("size_stock", {})[size] = safe_int(variant.get("size_stock", {}).get(size)) + safe_int(line.get("quantity", 1))
                                variant["stock"] = sum(safe_int(v) for v in variant["size_stock"].values())
                                sync_product_from_variants(product, variants)
                    save_products(products); order["stock_restored"] = True
                order["order_status"] = "Cancelled"; order["cancelled_at"] = now
                save_orders(orders); flash("Order cancelled successfully.")
        elif action in ["return", "exchange"]:
            refund_preference = request.form.get("refund_preference", "UPI")
            upi_id = request.form.get("upi_id", "").strip()
            if action == "return" and refund_preference == "UPI" and not re.fullmatch(r"[A-Za-z0-9._-]{2,}@[A-Za-z0-9.-]{2,}", upi_id):
                flash("Please enter a valid UPI ID for the refund.")
                return redirect(url_for("customer_order_actions", order_id=order_id))
            if action == "return" and refund_preference == "Bank Transfer" and (not request.form.get("bank_account_name", "").strip() or not request.form.get("bank_account_number", "").strip() or not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", request.form.get("ifsc", "").strip().upper())):
                flash("Please provide account holder, account number and a valid IFSC for bank transfer.")
                return redirect(url_for("customer_order_actions", order_id=order_id))
            try: created = datetime.strptime(order.get("delivered_at") or order.get("status_updated_at", ""), "%Y-%m-%d %H:%M:%S")
            except ValueError: created = datetime.now() - timedelta(days=8)
            if (datetime.now() - created).days > 7 or order.get("order_status") != "Delivered":
                flash("Return/exchange is available only within 7 days of delivery. Order must be marked Delivered.")
            else:
                item_index = safe_int(request.form.get("item_index", 0), -1)
                if item_index < 0 or item_index >= len(order.get("items", [])):
                    flash("Please select a valid product from this order.")
                    return redirect(url_for("customer_order_actions", order_id=order_id))
                selected_line = order.get("items", [])[item_index]
                if any(x.get("order_id") == order_id and safe_int(x.get("item_index"), -1) == item_index and x.get("status") not in ["Rejected", "Refunded", "Exchange Shipped"] for x in feature_list("returns")):
                    flash("A return/exchange request already exists for this product.")
                    return redirect(url_for("customer_order_actions", order_id=order_id))
                rows = feature_list("returns")
                rows.append({"id": uuid.uuid4().hex, "order_id": order_id, "customer_mobile": mobile,
                             "item_index": item_index, "item_name": selected_line.get("name", ""), "item_size": selected_line.get("size", ""), "item_color": selected_line.get("color", ""),
                             "type": action.title(), "reason": request.form.get("reason", "")[:500],
                             "refund_preference": request.form.get("refund_preference", "UPI"),
                             "upi_id": request.form.get("upi_id", "")[:100],
                             "bank_account_name": request.form.get("bank_account_name", "")[:100],
                             "bank_account_number": request.form.get("bank_account_number", "")[:40],
                             "ifsc": request.form.get("ifsc", "").upper()[:15], "status": "Requested", "created_at": now})
                save_feature_list("returns", rows); flash(f"{action.title()} request submitted.")
        return redirect(url_for("customer_order_actions", order_id=order_id))
    returns = [x for x in feature_list("returns") if x.get("order_id") == order_id and str(x.get("customer_mobile")) == str(mobile)]
    return render_template("customer_order_actions.html", order=order, returns=returns)


@app.route("/support", methods=["GET", "POST"])
@customer_required
def customer_support():
    if request.method == "POST":
        rows = feature_list("complaints")
        rows.insert(0, {"id": uuid.uuid4().hex, "customer_mobile": session.get("customer_mobile"),
                        "order_id": request.form.get("order_id", "")[:40], "category": request.form.get("category", "General")[:50],
                        "message": request.form.get("message", "")[:2000], "status": "Open",
                        "created_at": time.strftime("%Y-%m-%d %H:%M:%S")})
        save_feature_list("complaints", rows); flash("Your support request has been submitted.")
        return redirect(url_for("customer_support"))
    mine = [x for x in feature_list("complaints") if str(x.get("customer_mobile")) == str(session.get("customer_mobile"))]
    return render_template("customer_support.html", orders=get_customer_orders(session.get("customer_mobile")), complaints=mine)


@app.route("/order/<order_id>/invoice")
@customer_required
def customer_invoice(order_id):
    order = next((o for o in get_customer_orders(session.get("customer_mobile")) if o.get("order_id") == order_id), None)
    if not order: abort(404)
    return render_template("invoice.html", order=order)


@app.route("/admin/order/<order_id>/invoice")
@admin_required
def admin_invoice(order_id):
    order = next((o for o in get_orders() if o.get("order_id") == order_id), None)
    if not order: abort(404)
    return render_template("invoice.html", order=order)


@app.route("/order/<order_id>/refund-history")
@customer_required
def customer_refund_history(order_id):
    rows = [x for x in feature_list("returns") if x.get("order_id") == order_id and str(x.get("customer_mobile")) == str(session.get("customer_mobile"))]
    return render_template("refund_history.html", rows=rows, order_id=order_id)


# =========================================================
# RUN APP
# =========================================================

if __name__ == "__main__":
    # Debug mode must never be enabled on a public deployment.
    app.run(host="127.0.0.1", debug=False, port=int(os.environ.get("PORT", "5000")))