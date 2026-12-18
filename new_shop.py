#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Faiz Online Shop: responsive storefront with a PC component builder."""

import json
import os
import re
import secrets
import smtplib
import sqlite3
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

from flask import Flask, abort, flash, g, redirect, render_template_string, request, session, url_for
from markupsafe import Markup
from werkzeug.security import check_password_hash, generate_password_hash


APP_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("FAYEZ_DATA_DIR", str(APP_DIR / "instance"))).expanduser()
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "faiz_shop_v2.sqlite3"
PUBLIC_URL = (os.environ.get("PUBLIC_BASE_URL") or "https://fayez-online-shop-c6ky.onrender.com").rstrip("/")
SITE_NAME = "Faiz Online Shop"

try:
    _secret_path = DATA_DIR / ".faiz_shop_secret"
    APP_SECRET = os.environ.get("FAYEZ_SECRET_KEY", "").strip()
    if not APP_SECRET:
        if _secret_path.exists():
            APP_SECRET = _secret_path.read_text(encoding="utf-8").strip()
        else:
            APP_SECRET = secrets.token_urlsafe(48)
            _secret_path.write_text(APP_SECRET, encoding="utf-8")
            _secret_path.chmod(0o600)
except OSError:
    APP_SECRET = secrets.token_urlsafe(48)

app = Flask(__name__)
app.config.update(
    SECRET_KEY=APP_SECRET,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=(os.environ.get("RENDER", "").lower() == "true"),
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    MAX_CONTENT_LENGTH=8 * 1024 * 1024,
)

CATEGORIES = [
    ("processors", "প্রসেসর", "CPU", "cpu"),
    ("motherboards", "মাদারবোর্ড", "BOARD", "motherboard"),
    ("graphics-cards", "গ্রাফিক্স কার্ড", "GPU", "gpu"),
    ("memory", "RAM", "RAM", "memory"),
    ("storage", "SSD ও স্টোরেজ", "SSD", "storage"),
    ("power-supplies", "পাওয়ার সাপ্লাই", "PSU", "psu"),
    ("pc-cases", "PC কেস", "CASE", "case"),
    ("monitors", "মনিটর", "DISPLAY", "monitor"),
    ("cooling", "কুলিং", "COOL", "cooler"),
    ("laptops", "ল্যাপটপ", "LAPTOP", ""),
    ("peripherals", "কিবোর্ড ও মাউস", "GEAR", "peripheral"),
    ("networking", "নেটওয়ার্কিং", "WIFI", ""),
]
COMPONENTS = [
    ("cpu", "প্রসেসর"), ("motherboard", "মাদারবোর্ড"), ("gpu", "গ্রাফিক্স কার্ড"),
    ("memory", "RAM"), ("storage", "স্টোরেজ"), ("psu", "পাওয়ার সাপ্লাই"),
    ("case", "PC কেস"), ("cooler", "কুলার"), ("monitor", "মনিটর"),
]


def get_db():
    if "db" not in g:
        conn = sqlite3.connect(DB_PATH, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=15000")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH, timeout=15)
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript("""
      CREATE TABLE IF NOT EXISTS categories (
        key TEXT PRIMARY KEY, name TEXT NOT NULL, icon TEXT NOT NULL, component_type TEXT NOT NULL DEFAULT ''
      );
      CREATE TABLE IF NOT EXISTS products (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, category_key TEXT NOT NULL,
        component_type TEXT NOT NULL DEFAULT '', price INTEGER NOT NULL, old_price INTEGER NOT NULL DEFAULT 0,
        stock INTEGER NOT NULL DEFAULT 0, image TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '',
        brand TEXT NOT NULL DEFAULT '', socket TEXT NOT NULL DEFAULT '', wattage INTEGER NOT NULL DEFAULT 0,
        specs TEXT NOT NULL DEFAULT '{}', is_demo INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(category_key) REFERENCES categories(key)
      );
      CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
        phone TEXT NOT NULL DEFAULT '', password_hash TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
      );
      CREATE TABLE IF NOT EXISTS pending_registrations (
        email TEXT PRIMARY KEY, name TEXT NOT NULL, phone TEXT NOT NULL DEFAULT '',
        password_hash TEXT NOT NULL, otp_hash TEXT NOT NULL, expires_at REAL NOT NULL,
        sent_at REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0
      );
      CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT, order_number TEXT NOT NULL UNIQUE, user_id INTEGER NOT NULL,
        customer_name TEXT NOT NULL, email TEXT NOT NULL, phone TEXT NOT NULL, address TEXT NOT NULL,
        payment_method TEXT NOT NULL, payment_reference TEXT NOT NULL DEFAULT '', total INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'নতুন', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(user_id) REFERENCES users(id)
      );
      CREATE TABLE IF NOT EXISTS order_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL, product_id INTEGER,
        product_name TEXT NOT NULL, quantity INTEGER NOT NULL, unit_price INTEGER NOT NULL,
        FOREIGN KEY(order_id) REFERENCES orders(id) ON DELETE CASCADE
      );
      CREATE TABLE IF NOT EXISTS wishlist (
        user_id INTEGER NOT NULL, product_id INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(user_id, product_id), FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(product_id) REFERENCES products(id) ON DELETE CASCADE
      );
      CREATE INDEX IF NOT EXISTS idx_products_category ON products(category_key, active);
      CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id, created_at DESC);
    """)
    if not db.execute("SELECT 1 FROM categories LIMIT 1").fetchone():
        db.executemany("INSERT INTO categories(key,name,icon,component_type) VALUES(?,?,?,?)", CATEGORIES)
    if not db.execute("SELECT 1 FROM products LIMIT 1").fetchone():
        image = "https://images.unsplash.com/photo-1593642632823-8f785ba67e45?auto=format&fit=crop&w=800&q=78"
        demo = [
          ("Core Nova 6-Core Processor", "processors", "cpu", 18900, 20900, 8, "LGA1700", 125, "Nova", "ছয় কোরের ডেমো প্রসেসর। আসল পণ্যের বিবরণ অ্যাডমিন প্যানেল থেকে দিন."),
          ("Core Nova 8-Core Processor", "processors", "cpu", 27900, 30900, 5, "AM5", 170, "Nova", "গেমিং ও কাজের জন্য ডেমো প্রসেসর."),
          ("B760 Creator Motherboard", "motherboards", "motherboard", 16900, 18500, 7, "LGA1700", 0, "Forge", "LGA1700 সকেটের ডেমো মাদারবোর্ড."),
          ("B650 Gaming Motherboard", "motherboards", "motherboard", 21800, 23900, 6, "AM5", 0, "Forge", "AM5 সকেটের ডেমো মাদারবোর্ড."),
          ("GeForce RTX 4060 8GB", "graphics-cards", "gpu", 38900, 42500, 4, "", 165, "Pixel", "ডেমো গ্রাফিক্স কার্ড; স্টক ও স্পেসিফিকেশন যাচাই করুন."),
          ("GeForce RTX 4070 Super 12GB", "graphics-cards", "gpu", 82900, 89900, 2, "", 220, "Pixel", "উচ্চ পারফরম্যান্সের ডেমো গ্রাফিক্স কার্ড."),
          ("16GB DDR5 5600 Memory Kit", "memory", "memory", 6200, 6900, 20, "", 0, "Byte", "১৬GB ডুয়াল-চ্যানেল ডেমো মেমরি."),
          ("32GB DDR5 6000 Memory Kit", "memory", "memory", 11200, 12500, 14, "", 0, "Byte", "৩২GB ডুয়াল-চ্যানেল ডেমো মেমরি."),
          ("1TB NVMe Gen4 SSD", "storage", "storage", 8500, 9700, 18, "", 0, "Swift", "দ্রুত ১TB NVMe ডেমো SSD."),
          ("2TB NVMe Gen4 SSD", "storage", "storage", 14900, 16900, 10, "", 0, "Swift", "বড় স্টোরেজের ডেমো SSD."),
          ("750W 80+ Gold Power Supply", "power-supplies", "psu", 11900, 13500, 8, "", 750, "Volt", "৮০+ গোল্ড ডেমো পাওয়ার সাপ্লাই."),
          ("850W 80+ Gold Power Supply", "power-supplies", "psu", 15900, 17700, 5, "", 850, "Volt", "উচ্চ ক্ষমতার ডেমো পাওয়ার সাপ্লাই."),
          ("Airflow Mid-Tower PC Case", "pc-cases", "case", 7900, 8900, 9, "", 0, "Frame", "এয়ারফ্লো প্যানেলের ডেমো PC কেস."),
          ("27-inch QHD 165Hz Monitor", "monitors", "monitor", 31900, 34900, 5, "", 0, "View", "QHD গেমিংয়ের ডেমো মনিটর."),
          ("240mm Liquid CPU Cooler", "cooling", "cooler", 10900, 12300, 7, "", 0, "Breeze", "ডেমো লিকুইড কুলার."),
          ("Wireless Mechanical Keyboard", "peripherals", "peripheral", 5900, 6500, 12, "", 0, "Click", "ডেমো ওয়্যারলেস মেকানিক্যাল কিবোর্ড."),
          ("Wireless Precision Mouse", "peripherals", "peripheral", 2600, 3100, 15, "", 0, "Click", "ডেমো ওয়্যারলেস মাউস."),
          ("Creator 15-inch Laptop", "laptops", "", 98500, 109000, 3, "", 0, "Studio", "১৫ ইঞ্চি ক্রিয়েটর ল্যাপটপের ডেমো লিস্টিং."),
          ("Wi-Fi 6 Dual-Band Router", "networking", "", 6900, 7800, 11, "", 0, "Link", "ডুয়াল-ব্যান্ড ডেমো রাউটার."),
        ]
        db.executemany("""INSERT INTO products(name,category_key,component_type,price,old_price,stock,image,description,
          brand,socket,wattage,specs,is_demo) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1)""",
          [(n,c,t,p,o,s,image,d,b,so,w,json.dumps({"Demo listing": "Update from admin"})) for n,c,t,p,o,s,so,w,b,d in demo])
    extra_image = "https://images.unsplash.com/photo-1593642632823-8f785ba67e45?auto=format&fit=crop&w=800&q=78"
    extra_parts = [
      ("Core Nova 4-Core Entry Processor",12900,8,"LGA1700",65,"৪ কোরের ডেমো প্রসেসর."),
      ("Core Nova 8-Core Value Processor",24900,6,"LGA1700",125,"৮ কোরের ডেমো প্রসেসর."),
      ("Core Nova 12-Core Creator Processor",42900,4,"AM5",170,"১২ কোরের ডেমো প্রসেসর."),
      ("Core Nova 16-Core Creator Processor",62900,3,"AM5",220,"১৬ কোরের ডেমো প্রসেসর."),
    ]
    for name,price,stock,socket,wattage,description in extra_parts:
        if not db.execute("SELECT 1 FROM products WHERE name=?", (name,)).fetchone():
            db.execute("INSERT INTO products(name,category_key,component_type,price,stock,image,description,brand,socket,wattage,specs,is_demo) VALUES(?,?,?,?,?,?,?,?,?,?,?,1)",
              (name,"processors","cpu",price,stock,extra_image,description,"Nova",socket,wattage,json.dumps({"Demo listing":"Update from admin"})))
    extra_boards = [
      ("B760 Studio Motherboard",18900,5,"LGA1700","LGA1700 সকেটের ডেমো মাদারবোর্ড."),
      ("X670 Creator Motherboard",34900,3,"AM5","AM5 সকেটের ডেমো মাদারবোর্ড."),
    ]
    for name,price,stock,socket,description in extra_boards:
        if not db.execute("SELECT 1 FROM products WHERE name=?", (name,)).fetchone():
            db.execute("INSERT INTO products(name,category_key,component_type,price,stock,image,description,brand,socket,specs,is_demo) VALUES(?,?,?,?,?,?,?,?,?,?,1)",
              (name,"motherboards","motherboard",price,stock,extra_image,description,"Forge",socket,json.dumps({"Demo listing":"Update from admin"})))
    db.commit()
    db.close()


def csrf():
    return Markup('<input type="hidden" name="csrf_token" value="{}">'.format(session.get("csrf_token", "")))


@app.before_request
def protect_forms():
    session.setdefault("csrf_token", secrets.token_urlsafe(24))
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        supplied = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not secrets.compare_digest(supplied, expected):
            abort(400, description="ফর্মের নিরাপত্তা যাচাই করা যায়নি। পেজটি রিফ্রেশ করে আবার চেষ্টা করুন।")


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response


BASE_HTML = r'''<!doctype html><html lang="bn"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{ title }} · Faiz Online Shop</title><meta name="description" content="{{ description }}"><meta name="theme-color" content="#101827">
<link rel="canonical" href="{{ canonical }}"><meta property="og:type" content="website"><meta property="og:site_name" content="Faiz Online Shop"><meta property="og:title" content="{{ title }} · Faiz Online Shop"><meta property="og:description" content="{{ description }}"><meta property="og:url" content="{{ canonical }}">
<meta name="twitter:card" content="summary"><style>
:root{--ink:#172033;--muted:#667085;--navy:#101827;--navy2:#17243a;--orange:#ff9c2a;--orange2:#f28018;--line:#e7ebf1;--bg:#f5f7fa;--card:#fff;--green:#167a55;--radius:17px}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}a{color:inherit;text-decoration:none}button,input,select,textarea{font:inherit}button,.btn{cursor:pointer}.topline{background:#0c1422;color:#e9eef7;text-align:center;padding:6px 10px;font-size:12px}.header{background:var(--navy);color:#fff;position:sticky;top:0;z-index:20;box-shadow:0 5px 20px #0c142233}.headrow{max-width:1280px;margin:auto;padding:13px 18px;display:flex;align-items:center;gap:22px}.brand{font-weight:900;font-size:21px;letter-spacing:-.7px;white-space:nowrap}.brand strong{color:var(--orange)}.search{display:flex;flex:1;min-width:120px;height:44px;border-radius:10px;overflow:hidden;background:#fff}.search input{border:0;outline:0;padding:0 13px;min-width:0;flex:1}.search button{border:0;background:var(--orange);padding:0 17px;color:#222;font-weight:800}.headlinks{display:flex;align-items:center;gap:15px;white-space:nowrap;font-size:13px}.headlinks a:hover,.nav a:hover{color:var(--orange)}.cartlink{background:#ffffff17;border-radius:10px;padding:8px 10px}.badgecount{display:inline-grid;place-items:center;background:var(--orange);color:#171717;border-radius:99px;min-width:21px;height:21px;font-size:11px;font-weight:900}.nav{background:var(--navy2);overflow:auto}.navinner{max-width:1280px;margin:auto;display:flex;gap:21px;padding:9px 18px;font-size:13px;white-space:nowrap}.nav .builder-link{color:#ffd18e;font-weight:800}.wrap{max-width:1280px;margin:0 auto;padding:23px 18px 60px}.crumb{font-size:12px;color:var(--muted);margin-bottom:14px}.hero{display:grid;grid-template-columns:1.35fr .65fr;gap:18px;margin:4px 0 24px}.hero-main{min-height:320px;background:linear-gradient(115deg,#101827 0%,#203654 60%,#3b5270 100%);border-radius:24px;padding:clamp(25px,5vw,58px);color:#fff;display:flex;flex-direction:column;justify-content:center;overflow:hidden;position:relative}.hero-main:after{content:"";position:absolute;width:290px;height:290px;border:50px solid #ffffff12;border-radius:50%;right:-50px;top:-60px}.hero-kicker{color:#ffc66f;font-weight:800;letter-spacing:1.7px;text-transform:uppercase;font-size:12px}.hero h1{font-size:clamp(29px,4vw,48px);line-height:1.12;letter-spacing:-1.5px;margin:12px 0}.hero p{max-width:620px;color:#dce5f2}.hero-actions{display:flex;gap:10px;flex-wrap:wrap;margin-top:12px}.hero-side{border-radius:24px;background:linear-gradient(145deg,#fff1dd,#ffe2b8);padding:24px;display:flex;flex-direction:column;justify-content:space-between;min-height:320px}.hero-side small{color:#9a5317;font-weight:800;letter-spacing:1px}.hero-side h2{font-size:27px;line-height:1.2;margin:12px 0}.builder-graphic{font-size:44px;letter-spacing:7px;color:#ba6819}.btn{border:0;border-radius:10px;display:inline-flex;align-items:center;justify-content:center;gap:7px;padding:11px 16px;font-weight:800;transition:.16s}.btn:hover{transform:translateY(-1px);filter:brightness(1.03)}.btn-primary{background:var(--orange);color:#18202d}.btn-dark{background:var(--navy);color:#fff}.btn-outline{background:#fff;border:1px solid var(--line);color:var(--ink)}.btn-small{padding:7px 10px;font-size:12px}.trust{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:0 0 30px}.trust div{background:#fff;border:1px solid var(--line);border-radius:13px;padding:13px;display:flex;align-items:center;gap:10px}.trust b{display:block;font-size:13px}.trust small{color:var(--muted);font-size:11px}.section{margin:30px 0}.sect-head{display:flex;justify-content:space-between;gap:12px;align-items:end;margin:0 0 14px}.sect-head h2{font-size:23px;letter-spacing:-.6px;margin:0}.sect-head p{color:var(--muted);font-size:13px;margin:4px 0 0}.textlink{font-weight:800;color:#80500f;font-size:13px}.category-grid{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:11px}.category-card{background:#fff;border:1px solid var(--line);border-radius:14px;text-align:center;padding:17px 8px;transition:.18s}.category-card:hover{transform:translateY(-3px);border-color:#ffbe6b;box-shadow:0 10px 25px #17203310}.category-icon{font-size:22px;font-weight:900;color:#80500f;letter-spacing:-1px}.category-card b{font-size:13px;display:block;margin-top:5px}.product-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}.product-card{background:#fff;border:1px solid var(--line);border-radius:var(--radius);overflow:hidden;display:flex;flex-direction:column;min-width:0;transition:box-shadow .18s,transform .18s}.product-card:hover{transform:translateY(-2px);box-shadow:0 14px 30px #10182712}.product-img{width:100%;height:190px;object-fit:cover;background:linear-gradient(135deg,#e9edf2,#fff)}.product-content{padding:13px;display:flex;flex-direction:column;flex:1}.product-brand{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.7px}.product-title{font-weight:750;line-height:1.35;margin:5px 0 9px;min-height:40px}.price{font-size:20px;font-weight:900;letter-spacing:-.4px}.old-price{text-decoration:line-through;color:#9299a7;font-size:12px;margin-left:6px}.stock{font-size:11px;color:var(--green);margin:3px 0 10px}.card-actions{display:flex;gap:7px;margin-top:auto}.card-actions form{flex:1}.card-actions .btn{width:100%}.builder-preview{background:#111b2a;color:#fff;border-radius:21px;padding:25px;display:grid;grid-template-columns:1fr auto;gap:20px;align-items:center}.builder-preview h2{margin:0 0 7px;font-size:23px}.builder-preview p{color:#cbd4e0;margin:0}.builder-preview .chip{color:#ffd18e;font-size:12px;font-weight:800}.alert{padding:12px 15px;border-radius:11px;margin:0 0 12px;background:#edf6ff;border:1px solid #cbe2fa}.alert-success{background:#eaf8f1;border-color:#c4ead7}.alert-danger{background:#fff0ed;border-color:#f5c4b9}.alert-warning{background:#fff7e7;border-color:#f5dfad}.panel{background:#fff;border:1px solid var(--line);border-radius:var(--radius);padding:20px}.form-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:13px}.field{display:flex;flex-direction:column;gap:5px}.field label{font-size:12px;font-weight:800}.field input,.field select,.field textarea,.toolbar select,.toolbar input{border:1px solid #d9dfe8;background:#fff;border-radius:9px;min-height:42px;padding:9px 11px;color:var(--ink);width:100%}.field textarea{min-height:95px;resize:vertical}.toolbar{display:flex;gap:9px;align-items:center;flex-wrap:wrap;margin:15px 0}.toolbar input{max-width:360px}.toolbar select{max-width:220px}.builder-row{display:grid;grid-template-columns:175px 1fr 90px;gap:12px;align-items:center;padding:13px 0;border-bottom:1px solid var(--line)}.builder-row:last-child{border:0}.builder-row label{font-weight:800}.builder-total{font-size:27px;font-weight:900}.builder-help{background:#eef6ff;border:1px solid #d2e7fa;border-radius:14px;padding:16px;margin:14px 0}.builder-help h3{margin:0 0 7px;font-size:17px}.builder-help ol{margin:6px 0 10px;padding-left:22px}.builder-group{margin:11px 0;border:1px solid var(--line);border-radius:13px;background:#fff;overflow:hidden}.builder-group summary{cursor:pointer;list-style:none;display:flex;align-items:center;justify-content:space-between;gap:10px;padding:13px 15px;background:#f8f9fc;font-weight:850}.builder-group summary::-webkit-details-marker{display:none}.builder-group summary:after{content:'+';color:#8a560c;font-size:18px}.builder-group[open] summary:after{content:'−'}.builder-options{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:10px;padding:12px}.part-option{display:flex;align-items:flex-start;gap:10px;border:1px solid var(--line);border-radius:11px;padding:12px;cursor:pointer;transition:.15s}.part-option:hover,.part-option:focus-within{border-color:#efa94b;background:#fffaf2}.part-option input{margin-top:4px;accent-color:#e88314}.part-option span{display:flex;flex:1;flex-direction:column}.part-option small{color:var(--muted);margin-top:3px}.part-option input:checked+span strong{color:#8a4a06}.part-option input:checked+span:after{content:'নির্বাচিত';font-size:11px;color:var(--green);font-weight:800}.build-status{padding:10px 12px;border-radius:10px;background:#f2f4f7;margin:8px 0;font-size:13px}.build-status.ok{background:#eaf8f1;color:#126947}.build-status.warn{background:#fff4df;color:#81520c}.build-status.bad{background:#fff0ed;color:#a03020}.cart-table{width:100%;border-collapse:collapse}.cart-table td,.cart-table th{padding:12px 8px;border-bottom:1px solid var(--line);text-align:left}.cart-layout{display:grid;grid-template-columns:1.6fr .8fr;gap:18px}.summary{position:sticky;top:145px;height:max-content}.footer{background:#101827;color:#dbe2ed;padding:35px 18px}.footer-inner{max-width:1280px;margin:auto;display:grid;grid-template-columns:2fr 1fr 1fr;gap:28px}.footer small{color:#aeb8c7}.empty{text-align:center;padding:50px 15px;color:var(--muted)}.notice{font-size:12px;color:#78602d;background:#fff7e7;border-radius:10px;padding:10px 12px;margin:12px 0}.split{display:flex;align-items:center;justify-content:space-between;gap:10px}.admin-nav{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:15px}.admin-row{display:grid;grid-template-columns:2fr 1fr 1fr;gap:10px;padding:12px 0;border-bottom:1px solid var(--line)}
@media(max-width:900px){.headrow{gap:12px}.headlinks{gap:8px}.headlinks .optional{display:none}.product-grid{grid-template-columns:repeat(3,minmax(0,1fr))}.category-grid{grid-template-columns:repeat(4,minmax(0,1fr))}.hero{grid-template-columns:1fr}.hero-main{min-height:275px}.hero-side{min-height:200px}.cart-layout{grid-template-columns:1fr}.summary{position:static}}
@media(max-width:620px){.topline{font-size:11px}.headrow{padding:10px;flex-wrap:wrap}.brand{font-size:18px}.search{order:3;flex-basis:100%;height:41px}.headlinks{margin-left:auto;font-size:12px}.headlinks .optional{display:none}.navinner{gap:15px;padding:9px 12px}.wrap{padding:15px 11px 45px}.hero-main{padding:25px 20px;min-height:300px;border-radius:18px}.hero h1{font-size:34px}.hero-side{padding:20px;border-radius:18px}.trust{grid-template-columns:repeat(2,1fr);gap:7px}.trust div{padding:9px}.trust small{font-size:10px}.category-grid{grid-template-columns:repeat(3,minmax(0,1fr));gap:7px}.category-card{padding:12px 5px}.category-card b{font-size:11px}.product-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.product-img{height:140px}.product-content{padding:10px}.product-title{font-size:13px;min-height:36px}.price{font-size:17px}.card-actions{gap:5px}.card-actions .btn{padding:8px 7px;font-size:11px}.builder-preview{grid-template-columns:1fr;padding:19px}.builder-options{grid-template-columns:1fr;padding:9px}.builder-group summary{padding:12px}.form-grid{grid-template-columns:1fr}.footer-inner{grid-template-columns:1fr;gap:16px}.sect-head h2{font-size:20px}.cart-table thead{display:none}.cart-table tr{display:grid;grid-template-columns:1fr auto;gap:3px;padding:10px 0}.cart-table td{border:0;padding:3px}.cart-table td:first-child{font-weight:750}.admin-row{grid-template-columns:1fr 1fr}.admin-row>*:first-child{grid-column:1/-1}}
</style></head><body><div class="topline">বাংলাদেশজুড়ে ডেলিভারি · নিরাপদ অর্ডার · PC Builder socket ও power check</div>
<header class="header"><div class="headrow"><a class="brand" href="{{ url_for('home') }}">FAIZ <strong>ONLINE SHOP</strong></a>
<form class="search" action="{{ url_for('shop') }}" method="get"><input name="q" value="{{ request.args.get('q','') }}" placeholder="পণ্য, ব্র্যান্ড বা SKU খুঁজুন" aria-label="পণ্য খুঁজুন"><button type="submit">খুঁজুন</button></form>
<div class="headlinks"><a class="optional" href="{{ url_for('orders') if session.get('user_id') else url_for('login') }}">অ্যাকাউন্ট</a><a class="optional" href="{{ url_for('wishlist_page') }}">পছন্দ</a><a class="cartlink" href="{{ url_for('cart') }}">কার্ট <span class="badgecount">{{ cart_count }}</span></a></div></div>
<nav class="nav"><div class="navinner"><a href="{{ url_for('shop') }}">সব পণ্য</a>{% for c in categories %}<a href="{{ url_for('shop',cat=c['key']) }}">{{ c['name'] }}</a>{% endfor %}<a class="builder-link" href="{{ url_for('pc_builder') }}">PC Builder ↗</a></div></nav></header>
<main class="wrap">{% with messages=get_flashed_messages(with_categories=true) %}{% for kind,msg in messages %}<div class="alert {{ 'alert-'+kind if kind in ['success','danger','warning'] else '' }}">{{ msg }}</div>{% endfor %}{% endwith %}{{ content }}</main>
<footer class="footer"><div class="footer-inner"><div><a class="brand" href="{{ url_for('home') }}">FAIZ <strong>ONLINE SHOP</strong></a><p>কম্পিউটার, যন্ত্রাংশ ও দৈনন্দিন প্রযুক্তিপণ্যের অনলাইন শপ।</p><small>ডেমো ক্যাটালগের পণ্য ও মূল্য অ্যাডমিন প্যানেলে যাচাই করে প্রকাশ করুন।</small></div><div><b>কেনাকাটা</b><p><a href="{{ url_for('shop') }}">সব পণ্য</a><br><a href="{{ url_for('pc_builder') }}">PC Builder</a><br><a href="{{ url_for('cart') }}">শপিং কার্ট</a></p></div><div><b>সাহায্য</b><p><a href="{{ url_for('orders') if session.get('user_id') else url_for('login') }}">অর্ডার ও অ্যাকাউন্ট</a><br><a href="{{ url_for('admin_login') }}">স্টোর অ্যাডমিন</a></p></div></div></footer></body></html>'''


def category_rows():
    return get_db().execute("SELECT key,name,icon,component_type FROM categories ORDER BY rowid").fetchall()


def cart_count():
    return sum(max(0, int(q)) for q in session.get("cart", {}).values())


SITE_SKIN = r'''<style>
:root{--ink:#20233f;--muted:#6e7488;--navy:#171a35;--navy2:#202447;--orange:#6658f5;--orange2:#5144e8;--line:#e4e7f0;--bg:#f5f6fb;--card:#fff;--green:#14856d;--radius:16px}
body{background:#f5f6fb;color:#20233f;font-family:Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
.topline{background:#202447;color:#e9eaff;padding:6px 12px;font-size:12px;letter-spacing:.15px}
.header{background:#fff;color:#20233f;border-bottom:1px solid #e9eaf2;box-shadow:0 5px 22px #2024470c}
.headrow{max-width:1320px;padding-top:14px;padding-bottom:14px}.brand{color:#202447;letter-spacing:-.6px}.brand strong{color:#6658f5}
.search{border:1px solid #e2e4ef;border-radius:12px;box-shadow:0 2px 8px #20244708}.search input{background:transparent}.search button{background:#6658f5;color:#fff}
.headlinks a{color:#454a63}.cartlink{background:#f0efff;color:#5144e8}.badgecount{background:#18b6a0;color:#fff}
.nav{background:#fff;border-top:1px solid #f0f1f6}.navinner{max-width:1320px;color:#525970;gap:18px;padding-top:10px;padding-bottom:10px}.nav .builder-link{color:#5144e8;background:#f0efff;border-radius:8px;padding:5px 9px}
.wrap{max-width:1320px;padding:25px 22px 64px}.btn{border-radius:11px;transition:transform .15s,box-shadow .15s}.btn:hover{box-shadow:0 7px 18px #27224d1c}.btn-primary{background:#6658f5;color:#fff}.btn-primary:hover{background:#5144e8}.btn-dark{background:#202447;color:#fff}.btn-outline{border-color:#dfe2ed;color:#343951}.btn-outline:hover{background:#f6f5ff;border-color:#c8c3ff}
.sect-head h2{color:#202447}.textlink{color:#5144e8}.category-card{border-radius:14px;border-color:#e7e9f1;box-shadow:0 4px 15px #25284d08}.category-card:hover{border-color:#c5c0ff;background:#fbfaff;box-shadow:0 10px 25px #5144e814}.category-icon{color:#6658f5}
.product-card{border-radius:16px;border-color:#e6e8f0;box-shadow:0 4px 18px #20244709}.product-card:hover{border-color:#d1cefa;box-shadow:0 14px 30px #20244716}.product-img{background:linear-gradient(135deg,#f2f3fa,#fff)}.product-title{color:#242844}.price{color:#202447}.stock{color:#14856d}
.panel{border-color:#e5e7f0;border-radius:16px;box-shadow:0 6px 20px #20244708}.field input,.field select,.field textarea,.toolbar select,.toolbar input{border-color:#dfe2ed;border-radius:10px}.footer{background:#202447;color:#e7e9f9}.footer small{color:#b9bdd6}.notice{color:#514b80;background:#f1f0ff;border:1px solid #dedbff;border-radius:11px}
.shop-hero{display:grid;grid-template-columns:1.18fr .82fr;gap:20px;margin:7px 0 26px}.shop-hero-copy{min-height:340px;padding:clamp(25px,4vw,48px);border-radius:22px;background:linear-gradient(135deg,#211f4b,#4339a7 66%,#685cf5);color:#fff;display:flex;flex-direction:column;justify-content:center;position:relative;overflow:hidden}.shop-hero-copy:after{content:"";position:absolute;width:320px;height:320px;right:-120px;bottom:-180px;border:1px solid #ffffff30;border-radius:50%;box-shadow:0 0 0 35px #ffffff09,0 0 0 70px #ffffff06}.shop-eyebrow{font-size:11px;letter-spacing:1.5px;font-weight:850;color:#b9f1e9}.shop-hero h1{font-size:clamp(32px,4vw,50px);line-height:1.08;letter-spacing:-1.4px;margin:14px 0 12px}.shop-hero h1 span{color:#b4f1e5}.shop-hero-copy p{max-width:560px;color:#e0e2ff;margin:0 0 10px}.shop-hero-copy .hero-actions{display:flex;gap:10px;flex-wrap:wrap;margin-top:16px}.shop-hero-copy .btn-primary{background:#20b8a2;color:#112e38}.shop-hero-copy .btn-outline{background:#ffffff12;border:1px solid #ffffff45;color:#fff}.home-trust{display:flex;flex-wrap:wrap;gap:17px;margin-top:22px;color:#e2e4ff;font-size:12px}.home-trust span:before{content:"✓";display:inline-grid;place-items:center;width:18px;height:18px;border-radius:50%;background:#20b8a2;color:#152e37;font-weight:900;margin-right:6px}
.shop-hero-card{background:#fff;border:1px solid #e4e6f0;border-radius:22px;padding:23px;display:flex;flex-direction:column;justify-content:space-between;box-shadow:0 12px 36px #24254b0b}.shop-hero-card .eyeline{color:#6658f5;font-size:11px;font-weight:900;letter-spacing:1.2px}.shop-hero-card h2{margin:8px 0;font-size:25px;color:#202447}.shop-hero-card p{margin:0;color:#777e93;font-size:13px}.component-tiles{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:20px 0}.component-tile{border:1px solid #ececf5;background:#fafaff;border-radius:12px;padding:11px 9px}.component-tile b{display:block;font-size:12px;color:#343951}.component-tile small{display:block;color:#868ba0;font-size:10px;margin-top:4px}.hero-card-foot{border-top:1px solid #ececf4;padding-top:15px;display:flex;align-items:center;justify-content:space-between;gap:12px}.hero-card-foot strong{display:block;color:#202447}.hero-card-foot small{color:#777e93}
.home-builder-strip{background:#e9e8ff;border:1px solid #dad8ff;border-radius:17px;padding:20px 23px;display:flex;align-items:center;justify-content:space-between;gap:18px}.home-builder-strip h2{margin:0 0 4px;color:#292550;font-size:21px}.home-builder-strip p{margin:0;color:#6f6b92;font-size:13px}.home-builder-strip .chip{color:#6658f5;font-size:11px;font-weight:900;letter-spacing:1px}
.pc-builder-page{max-width:1000px;margin:0 auto}.pc-builder-intro{display:flex;align-items:center;justify-content:space-between;gap:16px;margin:5px 0 18px}.pc-builder-intro h1{margin:5px 0 3px;font-size:29px;letter-spacing:-.7px;color:#202447}.pc-builder-intro p{margin:0;color:#737990;font-size:13px}.pc-eyebrow{color:#6658f5;font-size:11px;letter-spacing:1.3px;font-weight:900}.builder-tip{background:#f0efff;color:#55517f;border-radius:10px;padding:10px 13px;font-size:12px;max-width:260px}.builder-tip b{display:block;color:#5144e8}.pc-build-shell{background:#fff;border:1px solid #e1e4ed;border-radius:17px;box-shadow:0 8px 28px #2024470b;padding:18px 20px}.builder-toolbar{display:flex;justify-content:space-between;align-items:center;gap:16px;padding:0 0 16px;border-bottom:1px solid #eceef4}.hide-toggle{display:flex;align-items:center;gap:8px;color:#697087;font-size:12px}.hide-toggle input{accent-color:#6658f5;width:16px;height:16px}.builder-stats{display:flex;align-items:center;gap:10px}.builder-stat{min-width:140px;padding:8px 13px;border:1px solid #e9e7ff;border-radius:11px;text-align:center;background:#fff}.builder-stat b{display:block;font-size:19px;line-height:1.15;color:#5144e8}.builder-stat small{font-size:10px;color:#737990}.builder-stat.total{background:#5144e8;border-color:#5144e8;color:#fff;min-width:155px}.builder-stat.total b,.builder-stat.total small{color:#fff}.builder-health{display:grid;grid-template-columns:1fr 1fr;gap:8px;padding:12px 0 7px}.build-status{padding:8px 10px;border-radius:9px;background:#f4f5fa;color:#6c7185;font-size:11px;margin:0}.build-status.ok{background:#e8f7f3;color:#11755e}.build-status.warn{background:#fff5e6;color:#906013}.build-status.bad{background:#fff0ef;color:#a33c3c}.builder-section-title{margin-top:10px;background:#858b98;color:#fff;padding:6px 11px;font-size:12px;font-weight:850;letter-spacing:.15px}.builder-row{border-bottom:1px solid #eceef3;background:#fff}.builder-row>summary{cursor:pointer;list-style:none;display:grid;grid-template-columns:44px minmax(140px,1fr) minmax(100px,1.2fr) minmax(90px,auto) 92px;gap:13px;align-items:center;padding:12px 8px}.builder-row>summary::-webkit-details-marker{display:none}.builder-row>summary:hover{background:#fafaff}.component-icon{display:grid;place-items:center;background:#f0efff;color:#6658f5;border-radius:9px;width:40px;height:40px;font-size:9px;font-weight:900;letter-spacing:.2px}.component-copy strong{display:flex;align-items:center;gap:7px;color:#30354b;font-size:13px}.component-copy small{display:block;margin-top:3px;color:#8a90a1;font-size:11px;overflow-wrap:anywhere}.required-tag{background:#eef0f5;color:#73798b;border-radius:4px;padding:1px 5px;font-size:9px;font-style:normal}.component-price{font-size:13px;font-weight:800;color:#454a60;text-align:right}.component-choose{justify-self:end;border:1px solid #5144e8;color:#5144e8;border-radius:6px;padding:7px 12px;font-size:12px;font-weight:800;min-width:88px;text-align:center}.builder-row[open]>summary .component-choose{background:#5144e8;color:#fff}.picker-panel{padding:12px 14px 14px 65px;background:#fafbfe;border-top:1px solid #edeef4}.picker-search{margin-bottom:8px}.picker-search input{width:100%;max-width:470px;border:1px solid #dfe2eb;border-radius:8px;padding:9px 11px;font-size:12px;outline-color:#9b92ff}.part-options{background:#fff;border:1px solid #e7e9f0;border-radius:10px;overflow:hidden}.part-choice-row{display:grid;grid-template-columns:18px minmax(0,1fr) minmax(85px,auto);gap:10px;align-items:center;padding:11px 12px;border-bottom:1px solid #eceef3;cursor:pointer}.part-choice-row:last-child{border-bottom:0}.part-choice-row:hover{background:#fafaff}.part-choice-row:has(input:checked){background:#f3f2ff;box-shadow:inset 3px 0 #6658f5}.part-choice-row input{accent-color:#5144e8;width:15px;height:15px;margin:0}.part-option-copy strong{display:block;color:#30354b;font-size:12px}.part-option-copy small{display:block;color:#81879b;font-size:10px;margin-top:3px}.option-price{text-align:right;white-space:nowrap;font-size:12px;color:#383e56}.empty-parts{padding:15px;color:#7a8093;font-size:12px}.builder-submit-row{display:flex;align-items:center;justify-content:space-between;gap:14px;border-top:1px solid #e8eaf1;padding:17px 4px 2px;margin-top:14px}.builder-submit-row small{display:block;color:#7b8195;font-size:11px}.builder-submit-row strong{color:#252a47}.builder-note{margin-top:12px}.pc-builder-page .crumb{margin:0 0 12px}.pc-builder-page .notice{font-size:11px}
@media(max-width:900px){.shop-hero{grid-template-columns:1fr}.shop-hero-copy{min-height:290px}.shop-hero-card{min-height:230px}.pc-builder-page{max-width:100%}}
@media(max-width:620px){.headrow{gap:10px}.navinner{gap:10px}.wrap{padding:16px 11px 45px}.shop-hero{gap:11px;margin:4px 0 20px}.shop-hero-copy{min-height:305px;padding:25px 20px;border-radius:17px}.shop-hero h1{font-size:35px}.shop-hero-card{padding:17px;border-radius:17px}.component-tiles{margin:14px 0}.home-trust{gap:9px 13px;font-size:11px}.home-builder-strip{align-items:flex-start;flex-direction:column;padding:17px}.builder-toolbar{align-items:flex-start;flex-direction:column}.builder-stats{width:100%}.builder-stat{flex:1;min-width:0}.builder-stat.total{min-width:0}.builder-health{grid-template-columns:1fr}.pc-build-shell{padding:12px 10px}.pc-builder-intro{align-items:flex-start;flex-direction:column}.pc-builder-intro h1{font-size:25px}.builder-tip{max-width:none;width:100%}.builder-row>summary{grid-template-columns:38px minmax(0,1fr) auto;gap:8px;padding:10px 2px}.component-icon{width:34px;height:34px;font-size:8px}.component-price{grid-column:2;grid-row:2;text-align:left;font-size:11px;margin-top:-5px}.component-choose{grid-column:3;grid-row:1/3;min-width:74px;padding:7px 8px}.component-copy strong{font-size:12px}.component-copy small{font-size:10px}.picker-panel{padding:10px 4px}.part-choice-row{grid-template-columns:18px minmax(0,1fr);gap:8px;padding:10px}.option-price{grid-column:2;text-align:left;margin-top:-5px}.builder-submit-row{align-items:stretch;flex-direction:column}.builder-submit-row .btn{width:100%}.category-grid{grid-template-columns:repeat(3,minmax(0,1fr))}.product-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
.category-card,.product-card{cursor:pointer;transition:transform .18s,border-color .18s,box-shadow .18s,background-color .18s}
.category-card:hover,.category-card:focus-visible,.category-card:focus-within{position:relative;z-index:1;transform:translateY(-5px);background:#f3f1ff;border:2px solid #6658f5;box-shadow:0 0 0 4px #6658f522,0 16px 34px #5144e82c}
.product-card{overflow:hidden;position:relative}
.product-card:hover,.product-card:focus-within{transform:translateY(-6px);border:2px solid #6658f5;box-shadow:0 0 0 4px #6658f522,0 20px 38px #20244724;background:#faf9ff}
.product-img{transition:transform .24s ease,filter .24s ease}
.product-card:hover .product-img,.product-card:focus-within .product-img{transform:scale(1.035);filter:saturate(1.08)}
.product-card:hover .card-actions .btn-primary{box-shadow:0 4px 15px #6658f555}
.navinner>a{border-radius:8px;transition:background-color .14s,color .14s,transform .14s}
.navinner>a:hover,.navinner>a:focus-visible{background:#f0efff;color:#5144e8;box-shadow:inset 0 -2px #6658f5;transform:translateY(-1px)}
.part-choice-row:hover,.part-choice-row:focus-within{background:#efedff;box-shadow:inset 4px 0 #6658f5}
a:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid #7f75ff;outline-offset:2px}
@media(prefers-reduced-motion:reduce){.category-card,.product-card,.product-img,.navinner>a{transition:none}}
</style>'''


def page(template, title="Faiz Online Shop", description="অনলাইনে কম্পিউটার, PC পার্টস ও প্রযুক্তিপণ্য কিনুন।", canonical=None, **context):
    base = {
        "title": title, "description": description, "canonical": canonical or (PUBLIC_URL + request.path),
        "categories": category_rows(), "cart_count": cart_count(), "csrf_token": session.get("csrf_token", ""),
        "csrf": csrf(),
        "google_enabled": bool(os.environ.get("GOOGLE_CLIENT_ID") and os.environ.get("GOOGLE_CLIENT_SECRET")),
    }
    base.update(context)
    rendered = render_template_string(template, **base)
    shell = BASE_HTML.replace("</head>", SITE_SKIN + "</head>")
    return render_template_string(shell, content=Markup(rendered), **base)


def product_card_template():
    return r'''<article class="product-card"><a href="{{ url_for('product_detail',pid=p['id']) }}"><img class="product-img" src="{{ p['image'] }}" alt="{{ p['name'] }}" loading="lazy" onerror="this.style.opacity='.12'"></a><div class="product-content"><span class="product-brand">{{ p['brand'] or p['category_name'] }}</span><a class="product-title" href="{{ url_for('product_detail',pid=p['id']) }}">{{ p['name'] }}</a><div><span class="price">৳ {{ '{:,}'.format(p['price']) }}</span>{% if p['old_price']>p['price'] %}<span class="old-price">৳ {{ '{:,}'.format(p['old_price']) }}</span>{% endif %}</div><div class="stock">{{ 'স্টকে আছে' if p['stock']>0 else 'স্টক শেষ' }}</div><div class="card-actions"><form method="post" action="{{ url_for('add_to_cart',pid=p['id']) }}">{{ csrf }}<input type="hidden" name="quantity" value="1"><button class="btn btn-primary btn-small" {{ 'disabled' if p['stock']<1 }}>কার্টে যোগ</button></form><form method="post" action="{{ url_for('wishlist_toggle',pid=p['id']) }}">{{ csrf }}<button class="btn btn-outline btn-small" title="পছন্দে রাখুন">♡</button></form></div></div></article>'''


def render_product_card(p):
    return render_template_string(product_card_template(), p=p, csrf=csrf())


HOME = r'''<section class="shop-hero"><div class="shop-hero-copy"><span class="shop-eyebrow">FAIZ ONLINE SHOP · TECH STORE</span><h1>আপনার পরের আপগ্রেড,<br><span>এক ক্লিক দূরে</span></h1><p>কম্পিউটার, যন্ত্রাংশ আর দৈনন্দিন প্রযুক্তিপণ্য—খুঁজুন, তুলনা করুন, সহজে অর্ডার করুন।</p><div class="hero-actions"><a class="btn btn-primary" href="{{ url_for('shop') }}">পণ্য দেখুন <span>→</span></a><a class="btn btn-outline" href="{{ url_for('pc_builder') }}">নিজের PC বানান</a></div><div class="home-trust"><span>সহজ অর্ডার</span><span>অ্যাকাউন্টে অর্ডার ট্র্যাক</span><span>বাংলাদেশি মূল্য</span></div></div><aside class="shop-hero-card"><div><span class="eyeline">BUILD STUDIO</span><h2>আপনার মতো করে PC সাজান</h2><p>পার্ট বাছুন, socket মিল দেখুন, মোট বাজেট একসাথে রাখুন।</p><div class="component-tiles"><div class="component-tile"><b>PROCESSOR</b><small>কাজের গতি</small></div><div class="component-tile"><b>GRAPHICS</b><small>গেম ও ডিজাইন</small></div><div class="component-tile"><b>POWER</b><small>সঠিক wattage</small></div></div></div><div class="hero-card-foot"><div><strong>PC Builder</strong><small>কম্প্যাটিবিলিটি সহায়তাসহ</small></div><a class="btn btn-primary btn-small" href="{{ url_for('pc_builder') }}">শুরু করুন →</a></div></aside></section>
<section class="section"><div class="sect-head"><div><h2>দ্রুত ক্যাটাগরি খুঁজুন</h2><p>আপনার দরকারি পণ্য এক ট্যাপে খুলুন</p></div><a class="textlink" href="{{ url_for('shop') }}">সব পণ্য →</a></div><div class="category-grid">{% for c in categories %}<a class="category-card" href="{{ url_for('shop',cat=c['key']) }}"><span class="category-icon">{{ c['icon'] }}</span><b>{{ c['name'] }}</b></a>{% endfor %}</div></section>
<section class="section"><div class="home-builder-strip"><div><span class="chip">CUSTOM PC BUILDER</span><h2>এক জায়গায় সম্পূর্ণ PC কনফিগার করুন</h2><p>CPU, motherboard, GPU, RAM ও PSU-এর live total দেখুন।</p></div><a class="btn btn-primary" href="{{ url_for('pc_builder') }}">PC Builder খুলুন →</a></div></section>
<section class="section"><div class="sect-head"><div><h2>নতুন ও জনপ্রিয় পণ্য</h2><p>ক্যাটাগরি ঘেঁটে আপনার পরের পছন্দটি খুঁজে নিন</p></div><a class="textlink" href="{{ url_for('shop') }}">আরও দেখুন →</a></div><div class="product-grid">{% for p in products %}{{ card(p=p)|safe }}{% endfor %}</div></section>
<div class="notice">শুরুতে নমুনা পণ্য দেখানো হয়েছে। বিক্রির আগে অ্যাডমিন প্যানেলে আসল ছবি, মূল্য, স্টক ও বিবরণ বসান।</div>'''

SHOP = r'''<div class="crumb"><a href="{{ url_for('home') }}">হোম</a> / পণ্য</div><div class="sect-head"><div><h2>{{ heading }}</h2><p>{{ products|length }}টি ফলাফল</p></div></div><form class="toolbar" method="get"><input name="q" value="{{ q }}" placeholder="নাম বা ব্র্যান্ড খুঁজুন"><select name="cat"><option value="">সব ক্যাটাগরি</option>{% for c in categories %}<option value="{{ c['key'] }}" {{ 'selected' if cat==c['key'] }}>{{ c['name'] }}</option>{% endfor %}</select><select name="sort"><option value="">প্রাসঙ্গিক</option><option value="price">দাম: কম থেকে বেশি</option><option value="price_desc">দাম: বেশি থেকে কম</option></select><button class="btn btn-dark">ফিল্টার করুন</button></form><div class="product-grid">{% for p in products %}{{ card(p=p)|safe }}{% else %}<div class="panel empty">এই অনুসন্ধানে পণ্য পাওয়া যায়নি। অন্য শব্দ দিয়ে খুঁজুন।</div>{% endfor %}</div>'''

PRODUCT = r'''<div class="crumb"><a href="{{ url_for('home') }}">হোম</a> / <a href="{{ url_for('shop',cat=p['category_key']) }}">{{ p['category_name'] }}</a> / {{ p['name'] }}</div><div class="panel" style="display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:25px"><img src="{{ p['image'] }}" alt="{{ p['name'] }}" style="width:100%;max-height:480px;object-fit:cover;border-radius:14px;background:#f1f3f7"><div><span class="product-brand">{{ p['brand'] }}</span><h1 style="font-size:30px;line-height:1.2">{{ p['name'] }}</h1><p>{{ p['description'] }}</p><div class="price" style="font-size:29px">৳ {{ '{:,}'.format(p['price']) }} {% if p['old_price']>p['price'] %}<span class="old-price">৳ {{ '{:,}'.format(p['old_price']) }}</span>{% endif %}</div><p class="stock">{{ p['stock'] }}টি স্টকে আছে</p>{% if p['is_demo'] %}<div class="notice">এটি নমুনা তালিকা। অর্ডারের আগে অ্যাডমিন যেন পণ্য ও স্টক যাচাই করেন।</div>{% endif %}<form method="post" action="{{ url_for('add_to_cart',pid=p['id']) }}" class="split" style="justify-content:flex-start;margin:18px 0">{{ csrf }}<input type="number" name="quantity" value="1" min="1" max="{{ p['stock'] }}" style="width:85px;padding:10px;border:1px solid var(--line);border-radius:9px"><button class="btn btn-primary" {{ 'disabled' if p['stock']<1 }}>কার্টে যোগ করুন</button></form><form method="post" action="{{ url_for('wishlist_toggle',pid=p['id']) }}">{{ csrf }}<button class="btn btn-outline">♡ পছন্দের তালিকায় রাখুন</button></form><hr><small>ক্যাটাগরি: {{ p['category_name'] }} · ব্র্যান্ড: {{ p['brand'] or '—' }}</small></div></div><section class="section"><h2>আরও পণ্য</h2><div class="product-grid">{% for p in related %}{{ card(p=p)|safe }}{% endfor %}</div></section>'''

BUILDER = r'''<div class="pc-builder-page"><div class="crumb"><a href="{{ url_for('home') }}">হোম</a> / PC Builder</div>
<div class="pc-builder-intro"><div><span class="pc-eyebrow">FAIZ ONLINE SHOP · PC BUILDER</span><h1>নিজের PC তৈরি করুন</h1><p>কম্পোনেন্ট বাছুন—দাম ও compatibility সঙ্গে সঙ্গে আপডেট হবে।</p></div><div class="builder-tip"><b>দ্রুত টিপ</b> CPU socket-এর সঙ্গে motherboard মিলিয়ে নিন।</div></div>
<div class="pc-build-shell"><div class="builder-toolbar"><label class="hide-toggle"><input id="hide-unconfigured" type="checkbox"> বাছাই করা পার্টগুলো দেখান</label><div class="builder-stats"><div class="builder-stat"><b><span id="builder-watt">0</span>W</b><small>Estimated Wattage</small></div><div class="builder-stat total"><b>৳ <span id="builder-total">0</span></b><small><span id="builder-count">0</span>টি পার্ট</small></div></div></div>
<div class="builder-health"><div id="socket-note" class="build-status" role="status" aria-live="polite">CPU ও motherboard বাছলে socket compatibility দেখাবে।</div><div id="power-note" class="build-status" role="status" aria-live="polite">CPU/GPU বাছলে প্রয়োজনীয় PSU wattage দেখাবে।</div></div>
<form id="pc-build-form" method="post" action="{{ url_for('pc_builder') }}">{{ csrf }}
{% for key,label in components %}{% if key=='cpu' %}<div class="builder-section-title">Core Components</div>{% endif %}{% if key=='monitor' %}<div class="builder-section-title">Peripherals &amp; Others</div>{% endif %}
<details class="builder-row" data-component="{{ key }}"><summary><span class="component-icon">{{ key|upper }}</span><span class="component-copy"><strong>{{ label }}{% if key in ['cpu','motherboard','memory','storage'] %}<i class="required-tag">Required</i>{% endif %}</strong><small id="picked-{{ key }}">এখনো বাছা হয়নি · {{ by_type.get(key,[])|length }}টি পণ্য</small></span><span class="component-price" id="picked-price-{{ key }}">—</span><span class="component-choose">বাছুন <b>⌄</b></span></summary>
<div class="picker-panel">{% if by_type.get(key,[]) %}<div class="picker-search"><input type="search" class="part-search" placeholder="{{ label }} খুঁজুন..." aria-label="{{ label }} খুঁজুন"></div><div class="part-options">{% for p in by_type.get(key,[]) %}<label class="part-choice-row"><input class="part-choice" type="radio" name="part_{{ key }}" value="{{ p['id'] }}" data-name="{{ p['name'] }}" data-price="{{ p['price'] }}" data-socket="{{ p['socket'] }}" data-wattage="{{ p['wattage'] }}" {{ 'checked' if selected.get(key)==p['id'] }} {{ 'disabled' if p['stock']<1 }}><span class="part-option-copy"><strong>{{ p['name'] }}</strong><small>{% if p['socket'] %}Socket {{ p['socket'] }} · {% endif %}{% if p['wattage'] %}{{ p['wattage'] }}W · {% endif %}{{ p['stock'] }}টি স্টকে আছে{% if p['stock']<1 %} · স্টক নেই{% endif %}</small></span><b class="option-price">৳ {{ '{:,}'.format(p['price']) }}</b></label>{% endfor %}</div>{% else %}<div class="empty-parts">এই বিভাগে এখনো পণ্য নেই। অ্যাডমিন থেকে পণ্য যোগ করুন।</div>{% endif %}</div></details>{% endfor %}
<div class="builder-submit-row"><div><strong>আপনার বিল্ড প্রস্তুত?</strong><small>নির্বাচিত পার্টগুলো শপিং কার্টে যোগ হবে।</small></div><button class="btn btn-primary" type="submit">কার্টে নিন →</button></div></form></div>
<div class="notice builder-note">দাম ও স্টক নমুনা হতে পারে—অর্ডারের আগে যাচাই করুন। CPU socket, BIOS support, RAM type ও case fit নিশ্চিত করুন।</div></div>
<script>
(function(){var rows=document.querySelectorAll('.builder-row');function calcBuild(){var total=0,draw=0,psu=0,count=0,picks={};document.querySelectorAll('.part-choice:checked').forEach(function(r){var key=r.name.slice(5),row=r.closest('.builder-row');picks[key]=r;count++;total+=Number(r.dataset.price||0);if(key==='cpu'||key==='gpu')draw+=Number(r.dataset.wattage||0);if(key==='psu')psu=Number(r.dataset.wattage||0);var name=document.getElementById('picked-'+key),price=document.getElementById('picked-price-'+key);if(name)name.textContent=r.dataset.name;if(price)price.textContent='৳ '+Number(r.dataset.price||0).toLocaleString('en-US');if(row)row.dataset.selected='true';});rows.forEach(function(row){if(!picks[row.dataset.component]){row.dataset.selected='false';var name=document.getElementById('picked-'+row.dataset.component),price=document.getElementById('picked-price-'+row.dataset.component);if(name)name.textContent='এখনো বাছা হয়নি · '+row.querySelectorAll('.part-choice').length+'টি পণ্য';if(price)price.textContent='—';}});document.getElementById('builder-total').textContent=total.toLocaleString('en-US');document.getElementById('builder-watt').textContent=draw;document.getElementById('builder-count').textContent=count;var socket=document.getElementById('socket-note');if(picks.cpu&&picks.motherboard){var a=picks.cpu.dataset.socket,b=picks.motherboard.dataset.socket;if(a&&b&&a!==b){socket.className='build-status bad';socket.textContent='Socket মিলছে না: CPU '+a+' · motherboard '+b+'. সঠিক পার্ট বাছুন।';}else{socket.className='build-status ok';socket.textContent='Socket মিলেছে: '+(a||b)+'.';}}else{socket.className='build-status';socket.textContent='CPU ও motherboard বাছলে socket compatibility দেখাবে।';}var power=document.getElementById('power-note');if(draw){var need=Math.ceil(draw*1.3);if(psu&&psu<need){power.className='build-status bad';power.textContent='CPU/GPU '+draw+'W · headroom-সহ অন্তত '+need+'W PSU বাছুন।';}else if(psu){power.className='build-status ok';power.textContent='CPU/GPU '+draw+'W · PSU '+psu+'W নির্বাচিত।';}else{power.className='build-status warn';power.textContent='CPU/GPU '+draw+'W · অন্তত '+need+'W PSU বাছুন।';}}else{power.className='build-status';power.textContent='CPU/GPU বাছলে প্রয়োজনীয় PSU wattage দেখাবে।'}var hide=document.getElementById('hide-unconfigured');if(hide)rows.forEach(function(row){row.style.display=hide.checked&&row.dataset.selected!=='true'?'none':''});}
document.querySelectorAll('.part-choice').forEach(function(r){r.addEventListener('change',function(){var row=r.closest('.builder-row');if(row)row.open=false;calcBuild()})});document.querySelectorAll('.part-search').forEach(function(input){input.addEventListener('input',function(){var q=input.value.trim().toLowerCase(),row=input.closest('.builder-row');row.querySelectorAll('.part-choice-row').forEach(function(item){item.hidden=q&&!item.innerText.toLowerCase().includes(q)})})});var hide=document.getElementById('hide-unconfigured');if(hide)hide.addEventListener('change',calcBuild);calcBuild()})();
</script>'''

AUTH = r'''<div style="max-width:510px;margin:25px auto" class="panel"><h1>{{ heading }}</h1><p class="product-brand">{{ subheading }}</p><form method="post">{{ csrf }}{% if mode=='register' %}<div class="field" style="margin:12px 0"><label>আপনার নাম</label><input name="name" autocomplete="name" required maxlength="120"></div>{% endif %}<div class="field" style="margin:12px 0"><label>ইমেইল</label><input type="email" name="email" autocomplete="email" required></div>{% if mode=='register' %}<div class="field" style="margin:12px 0"><label>WhatsApp নম্বর (ঐচ্ছিক)</label><input name="phone" autocomplete="tel" placeholder="+8801XXXXXXXXX"></div>{% endif %}<div class="field" style="margin:12px 0"><label>পাসওয়ার্ড</label><input type="password" name="password" autocomplete="{{ 'new-password' if mode=='register' else 'current-password' }}" minlength="8" required></div><button class="btn btn-primary" style="width:100%;margin-top:5px">{{ 'OTP পাঠিয়ে অ্যাকাউন্ট তৈরি করুন' if mode=='register' else 'লগইন করুন' }}</button></form>{% if mode=='register' %}<div class="notice">WhatsApp সেটআপ থাকলে OTP সেখানে যাবে; অন্যথায় ইমেইলে পাঠানো হবে।</div>{% endif %}{% if google_enabled and mode=='login' %}<a class="btn btn-outline" style="width:100%;margin-top:11px" href="{{ url_for('oauth_start') }}">Google দিয়ে লগইন</a>{% endif %}<p style="margin-top:16px">{% if mode=='register' %}আগে থেকেই অ্যাকাউন্ট আছে? <a class="textlink" href="{{ url_for('login') }}">লগইন</a>{% else %}নতুন? <a class="textlink" href="{{ url_for('register') }}">অ্যাকাউন্ট খুলুন</a>{% endif %}</p></div>'''

CART = r'''<div class="sect-head"><div><h1>তোমার কার্ট</h1><p>{{ items|length }} ধরনের পণ্য</p></div><a class="textlink" href="{{ url_for('shop') }}">← কেনাকাটা চালিয়ে যাও</a></div>{% if items %}<div class="cart-layout"><div class="panel"><form method="post" action="{{ url_for('cart_update') }}">{{ csrf }}<table class="cart-table"><thead><tr><th>পণ্য</th><th>দাম</th><th>পরিমাণ</th><th>মোট</th><th></th></tr></thead><tbody>{% for i in items %}<tr><td><a href="{{ url_for('product_detail',pid=i['id']) }}">{{ i['name'] }}</a></td><td>৳ {{ '{:,}'.format(i['price']) }}</td><td><input type="number" name="qty_{{ i['id'] }}" value="{{ i['quantity'] }}" min="0" max="99" style="width:70px;padding:6px;border:1px solid var(--line);border-radius:7px"></td><td>৳ {{ '{:,}'.format(i['price']*i['quantity']) }}</td><td><button class="btn btn-outline btn-small" name="remove" value="{{ i['id'] }}">সরান</button></td></tr>{% endfor %}</tbody></table><button class="btn btn-outline btn-small" style="margin-top:12px">কার্ট আপডেট</button></form></div><aside class="panel summary"><h3>অর্ডার সারাংশ</h3><div class="split"><span>সাবটোটাল</span><b>৳ {{ '{:,}'.format(total) }}</b></div><p class="product-brand">ডেলিভারি চার্জ ঠিকানার ভিত্তিতে নিশ্চিত হবে।</p><a class="btn btn-primary" style="width:100%" href="{{ url_for('checkout') }}">চেকআউটে যান →</a></aside></div>{% else %}<div class="panel empty"><h2>কার্ট এখনো খালি</h2><p>পণ্য যোগ করলে এখানে দেখা যাবে।</p><a class="btn btn-primary" href="{{ url_for('shop') }}">পণ্য দেখুন</a></div>{% endif %}'''

CHECKOUT = r'''<div class="crumb"><a href="{{ url_for('cart') }}">কার্ট</a> / চেকআউট</div><h1>অর্ডার সম্পন্ন করুন</h1><div class="cart-layout"><form class="panel" method="post">{{ csrf }}<div class="form-grid"><div class="field"><label>নাম</label><input name="customer_name" value="{{ user_name }}" required></div><div class="field"><label>ইমেইল</label><input type="email" name="email" value="{{ user_email }}" required></div><div class="field"><label>ফোন নম্বর</label><input name="phone" value="{{ user_phone }}" required></div><div class="field"><label>পেমেন্ট</label><select name="payment_method"><option value="cod">ক্যাশ অন ডেলিভারি</option><option value="bkash">বিকাশ (ম্যানুয়াল কনফার্মেশন)</option></select></div><div class="field" style="grid-column:1/-1"><label>সম্পূর্ণ ডেলিভারি ঠিকানা</label><textarea name="address" required></textarea></div><div class="field" style="grid-column:1/-1"><label>বিকাশ Transaction ID (বিকাশ বাছলে)</label><input name="payment_reference" placeholder="ঐচ্ছিক; পেমেন্ট গেটওয়ে সংযুক্ত নয়"></div></div><div class="notice">বিকাশ পেমেন্ট এখানে স্বয়ংক্রিয়ভাবে নেওয়া হয় না। স্টোর মালিক অর্ডার নিশ্চিত করে পেমেন্ট নির্দেশনা দেবেন।</div><button class="btn btn-primary">অর্ডার নিশ্চিত করুন</button></form><aside class="panel summary"><h3>তোমার পণ্য</h3>{% for i in items %}<div class="split"><span>{{ i['name'] }} × {{ i['quantity'] }}</span><b>৳ {{ '{:,}'.format(i['price']*i['quantity']) }}</b></div>{% endfor %}<hr><div class="split"><b>মোট</b><b class="price">৳ {{ '{:,}'.format(total) }}</b></div></aside></div>'''

ORDER_DONE = r'''<div class="panel empty"><span class="category-icon">✓</span><h1>অর্ডার গ্রহণ করা হয়েছে</h1><p>অর্ডার নম্বর <b>{{ order_number }}</b></p><p>অর্ডারের অবস্থা ও বিবরণ তোমার অ্যাকাউন্টে দেখা যাবে।</p><a class="btn btn-primary" href="{{ url_for('orders') }}">আমার অর্ডার</a><a class="btn btn-outline" href="{{ url_for('shop') }}">আরও কেনাকাটা</a></div>'''

ORDERS = r'''<h1>আমার অর্ডার</h1>{% if rows %}<div class="panel">{% for o in rows %}<div class="admin-row"><div><b>{{ o['order_number'] }}</b><div class="product-brand">{{ o['created_at'] }}</div></div><div>৳ {{ '{:,}'.format(o['total']) }}</div><div><span class="btn btn-outline btn-small">{{ o['status'] }}</span></div></div>{% endfor %}</div>{% else %}<div class="panel empty">এখনো কোনো অর্ডার নেই। <a class="textlink" href="{{ url_for('shop') }}">পণ্য দেখুন</a></div>{% endif %}'''

ADMIN_LOGIN = r'''<div style="max-width:450px;margin:30px auto" class="panel"><h1>স্টোর অ্যাডমিন</h1><form method="post">{{ csrf }}<div class="field"><label>ইউজারনেম</label><input name="username" required></div><div class="field" style="margin:12px 0"><label>পাসওয়ার্ড</label><input name="password" type="password" required></div><button class="btn btn-dark">লগইন</button></form></div>'''

ADMIN = r'''<div class="split"><div><h1>স্টোর পরিচালনা</h1><p class="product-brand">পণ্য, স্টক ও অর্ডার আপডেট করুন।</p></div><form method="post" action="{{ url_for('admin_logout') }}">{{ csrf }}<button class="btn btn-outline">লগআউট</button></form></div><div class="admin-nav"><a class="btn btn-outline" href="#product-add">পণ্য যোগ</a><a class="btn btn-outline" href="#products">পণ্য তালিকা</a><a class="btn btn-outline" href="#orders">অর্ডার</a></div><div class="notice">নমুনা পণ্যগুলো ডেমো। বিক্রির আগে আসল ছবি, দাম, বিবরণ ও স্টক দিয়ে সম্পাদনা/পুনরায় যোগ করুন।</div><div class="panel" id="product-add"><h2>নতুন পণ্য যোগ করুন</h2><form method="post" action="{{ url_for('admin_product_add') }}">{{ csrf }}<div class="form-grid"><div class="field"><label>পণ্যের নাম</label><input name="name" required></div><div class="field"><label>ব্র্যান্ড</label><input name="brand"></div><div class="field"><label>ক্যাটাগরি</label><select name="category_key">{% for c in categories %}<option value="{{ c['key'] }}">{{ c['name'] }}</option>{% endfor %}</select></div><div class="field"><label>দাম (৳)</label><input type="number" name="price" min="1" required></div><div class="field"><label>স্টক</label><input type="number" name="stock" min="0" value="1"></div><div class="field"><label>ছবির URL</label><input name="image" placeholder="https://..."></div><div class="field"><label>PC পার্ট টাইপ (ঐচ্ছিক)</label><select name="component_type"><option value="">সাধারণ পণ্য</option>{% for key,label in components %}<option value="{{ key }}">{{ label }}</option>{% endfor %}</select></div><div class="field"><label>CPU socket (ঐচ্ছিক)</label><input name="socket"></div><div class="field"><label>ওয়াট (ঐচ্ছিক)</label><input type="number" name="wattage" value="0"></div><div class="field" style="grid-column:1/-1"><label>বিবরণ</label><textarea name="description"></textarea></div></div><button class="btn btn-primary" style="margin-top:12px">পণ্য সেভ করুন</button></form></div><section class="section" id="products"><h2>পণ্য ({{ products|length }})</h2><div class="panel">{% for p in products %}<form method="post" action="{{ url_for('admin_product_update',pid=p['id']) }}" class="admin-row">{{ csrf }}<div><input name="name" value="{{ p['name'] }}" required><small class="product-brand">{{ p['category_name'] }}{% if p['is_demo'] %} · ডেমো{% endif %}</small></div><div><label>৳ <input type="number" name="price" value="{{ p['price'] }}" min="1" required></label></div><div><label>স্টক <input type="number" name="stock" value="{{ p['stock'] }}" min="0" required></label><button class="btn btn-small btn-dark">সেভ</button></div></form>{% endfor %}</div></section><section class="section" id="orders"><h2>সাম্প্রতিক অর্ডার</h2><div class="panel">{% for o in orders %}<form method="post" action="{{ url_for('admin_order_status',oid=o['id']) }}" class="admin-row">{{ csrf }}<div><b>{{ o['order_number'] }}</b><div class="product-brand">{{ o['customer_name'] }} · {{ o['phone'] }}</div></div><div>৳ {{ '{:,}'.format(o['total']) }}</div><div><select name="status"><option {{ 'selected' if o['status']=='নতুন' }}>নতুন</option><option {{ 'selected' if o['status']=='নিশ্চিত' }}>নিশ্চিত</option><option {{ 'selected' if o['status']=='পাঠানো হয়েছে' }}>পাঠানো হয়েছে</option><option {{ 'selected' if o['status']=='সম্পন্ন' }}>সম্পন্ন</option><option {{ 'selected' if o['status']=='বাতিল' }}>বাতিল</option></select><button class="btn btn-small btn-dark">আপডেট</button></div></form>{% else %}<p>এখনো অর্ডার নেই।</p>{% endfor %}</div></section>'''


def get_products(where="", args=(), order="p.id DESC", limit=100):
    return get_db().execute("""SELECT p.*,c.name AS category_name FROM products p JOIN categories c ON c.key=p.category_key
      WHERE p.active=1 """ + where + " ORDER BY " + order + " LIMIT ?", tuple(args) + (limit,)).fetchall()


def cart_items():
    cart = session.get("cart", {})
    items = []
    if not cart:
        return items
    ids = []
    for key, qty in cart.items():
        try:
            if int(qty) > 0:
                ids.append(int(key))
        except (TypeError, ValueError):
            continue
    if not ids:
        return items
    marks = ",".join("?" for _ in ids)
    rows = get_db().execute("SELECT p.*,c.name category_name FROM products p JOIN categories c ON c.key=p.category_key WHERE p.active=1 AND p.id IN ("+marks+")", ids).fetchall()
    for p in rows:
        quantity = max(1, min(int(cart.get(str(p["id"]), 1)), 99))
        if p["stock"] > 0:
            items.append({**dict(p), "quantity": min(quantity, p["stock"])})
    return items


def send_order_email(order_number, email, name, total):
    username = os.environ.get("MAIL_USERNAME", "").strip()
    password = os.environ.get("MAIL_PASSWORD", "").replace(" ", "").strip()
    if not username or not password or not email:
        return False
    msg = EmailMessage()
    msg["Subject"] = "Faiz Online Shop — Order " + order_number
    msg["From"] = username
    msg["To"] = email
    msg.set_content(f"Hello {name},\n\nWe received your order {order_number}. Total: BDT {total:,}.\nSign in to view order updates.\n\nFaiz Online Shop")
    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=12) as server:
            server.starttls()
            server.login(username, password)
            server.send_message(msg)
        return True
    except Exception:
        app.logger.exception("Order confirmation email could not be sent")
        return False


def deliver_registration_otp(email, phone, otp):
    token = os.environ.get("WHATSAPP_ACCESS_TOKEN", "").strip()
    phone_id = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "").strip()
    if phone and token and phone_id:
        recipient = re.sub(r"\D", "", phone)
        if recipient.startswith("00"):
            recipient = recipient[2:]
        elif recipient.startswith("0"):
            recipient = "880" + recipient[1:]
        elif not recipient.startswith("880"):
            recipient = "880" + recipient
        version = os.environ.get("WHATSAPP_GRAPH_VERSION", "v27.0").strip()
        template_name = os.environ.get("WHATSAPP_OTP_TEMPLATE", "faiz_verification_code").strip()
        language = os.environ.get("WHATSAPP_OTP_LANGUAGE", "en_US").strip()
        payload = {"messaging_product":"whatsapp","to":recipient,"type":"template","template":{
          "name":template_name,"language":{"code":language},"components":[{"type":"body","parameters":[{"type":"text","text":otp}]}]}}
        req = urllib.request.Request("https://graph.facebook.com/"+version+"/"+phone_id+"/messages",
          data=json.dumps(payload).encode("utf-8"),
          headers={"Authorization":"Bearer "+token,"Content-Type":"application/json","Accept":"application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=18) as response:
                result = json.loads(response.read().decode("utf-8", errors="replace"))
            if result.get("messages"):
                return "WhatsApp"
            raise RuntimeError("WhatsApp provider did not confirm message delivery")
        except Exception as exc:
            app.logger.warning("WhatsApp OTP delivery failed: %s", type(exc).__name__)
            raise RuntimeError("WhatsApp OTP পাঠানো যায়নি। WhatsApp Business কনফিগারেশন যাচাই করুন।") from exc
    username = os.environ.get("MAIL_USERNAME", "").strip()
    password = os.environ.get("MAIL_PASSWORD", "").replace(" ", "").strip()
    if email and username and password:
        msg = EmailMessage()
        msg["Subject"] = "Faiz Online Shop — Verification code"
        msg["From"] = username
        msg["To"] = email
        msg.set_content(f"Your Faiz Online Shop verification code is {otp}. It expires in 10 minutes. Do not share this code.")
        try:
            with smtplib.SMTP("smtp.gmail.com", 587, timeout=15) as server:
                server.starttls()
                server.login(username, password)
                server.send_message(msg)
            return "ইমেইল"
        except Exception as exc:
            app.logger.warning("Email OTP delivery failed: %s", type(exc).__name__)
            raise RuntimeError("ইমেইল OTP পাঠানো যায়নি। Render-এর email settings যাচাই করুন।") from exc
    raise RuntimeError("OTP পাঠানোর মাধ্যম সেট করা নেই। Render-এ mail অথবা WhatsApp Business settings লাগবে।")


@app.route("/")
def home():
    rows = get_products(order="p.created_at DESC,p.id DESC", limit=8)
    return page(HOME, "কম্পিউটার ও প্রযুক্তিপণ্যের অনলাইন শপ", products=rows, card=render_product_card, canonical=PUBLIC_URL + "/")


@app.route("/shop")
def shop():
    q = (request.args.get("q") or "").strip()[:100]
    cat = (request.args.get("cat") or "").strip()
    sort = request.args.get("sort", "")
    clauses, args = [], []
    if q:
        clauses.append("(p.name LIKE ? OR p.brand LIKE ? OR p.description LIKE ?)")
        args.extend(["%" + q + "%"] * 3)
    if cat:
        clauses.append("p.category_key=?")
        args.append(cat)
    where = " AND " + " AND ".join(clauses) if clauses else ""
    ordering = "p.price ASC" if sort == "price" else ("p.price DESC" if sort == "price_desc" else "p.id DESC")
    products = get_products(where, args, ordering, 100)
    heading = "সব পণ্য" if not cat else next((c[1] for c in CATEGORIES if c[0] == cat), "পণ্য")
    if q:
        heading = "‘" + q + "’ এর ফলাফল"
    return page(SHOP, heading + " | পণ্য", products=products, card=render_product_card, q=q, cat=cat, heading=heading)


@app.route("/product/<int:pid>")
def product_detail(pid):
    p = get_db().execute("SELECT p.*,c.name category_name FROM products p JOIN categories c ON c.key=p.category_key WHERE p.id=? AND p.active=1", (pid,)).fetchone()
    if not p:
        abort(404)
    related = get_products(" AND p.category_key=? AND p.id<>?", (p["category_key"], pid), "p.id DESC", 4)
    schema = json.dumps({"@context":"https://schema.org","@type":"Product","name":p["name"],"image":[p["image"]],"description":p["description"],"brand":{"@type":"Brand","name":p["brand"] or SITE_NAME},"offers":{"@type":"Offer","priceCurrency":"BDT","price":p["price"],"availability":"https://schema.org/" + ("InStock" if p["stock"] else "OutOfStock"),"url":PUBLIC_URL+request.path}}, ensure_ascii=False).replace("</", "<\\/")
    html = PRODUCT + '<script type="application/ld+json">' + schema + "</script>"
    return page(html, p["name"], p["description"][:155], canonical=PUBLIC_URL + request.path, p=p, related=related, card=render_product_card)


@app.route("/pc-builder", methods=["GET", "POST"])
def pc_builder():
    selected = {}
    by_type = {}
    db = get_db()
    for key, _label in COMPONENTS:
        by_type[key] = db.execute("SELECT * FROM products WHERE active=1 AND component_type=? ORDER BY price", (key,)).fetchall()
    if request.method == "POST":
        chosen = {}
        for key, _label in COMPONENTS:
            raw = (request.form.get("part_" + key) or "").strip()
            if raw:
                try:
                    pid = int(raw)
                except ValueError:
                    continue
                product = db.execute("SELECT * FROM products WHERE id=? AND active=1 AND stock>0 AND component_type=?", (pid,key)).fetchone()
                if product:
                    chosen[key] = product
                    selected[key] = pid
        cpu, board = chosen.get("cpu"), chosen.get("motherboard")
        if cpu and board and cpu["socket"] and board["socket"] and cpu["socket"] != board["socket"]:
            flash("CPU ও মাদারবোর্ডের socket মিলছে না। একই socket-এর পার্ট বাছুন।", "danger")
        elif chosen.get("psu") and sum(chosen[k]["wattage"] for k in ("cpu","gpu") if k in chosen) and chosen["psu"]["wattage"] < int(sum(chosen[k]["wattage"] for k in ("cpu","gpu") if k in chosen) * 1.3 + 0.999):
            flash("নির্বাচিত CPU/GPU-এর জন্য PSU wattage কম। বেশি ক্ষমতার PSU বাছুন।", "danger")
        elif not chosen:
            flash("কার্টে নেওয়ার আগে অন্তত একটি স্টকে থাকা পার্ট বাছুন।", "warning")
        else:
            ids = []
            for product in chosen.values():
                sid = str(product["id"])
                session.setdefault("cart", {})
                cart = dict(session["cart"])
                cart[sid] = min(99, int(cart.get(sid, 0)) + 1)
                session["cart"] = cart
                ids.append(sid)
            flash(str(len(ids)) + "টি PC পার্ট কার্টে যোগ হয়েছে।", "success")
            return redirect(url_for("cart"))
    return page(BUILDER, "PC Builder | নিজের কম্পিউটার বানান", "কম্পিউটারের পার্ট বাছুন, socket compatibility ও আনুমানিক power দেখুন.", canonical=PUBLIC_URL+"/pc-builder", by_type=by_type, components=COMPONENTS, selected=selected)


@app.route("/cart/add/<int:pid>", methods=["POST"])
def add_to_cart(pid):
    product = get_db().execute("SELECT id,stock FROM products WHERE id=? AND active=1", (pid,)).fetchone()
    if not product or product["stock"] < 1:
        flash("এই পণ্যটি এখন স্টকে নেই।", "warning")
        return redirect(request.referrer or url_for("shop"))
    try:
        quantity = max(1, min(99, int(request.form.get("quantity", 1))))
    except (TypeError, ValueError):
        quantity = 1
    cart = dict(session.get("cart", {}))
    cart[str(pid)] = min(product["stock"], int(cart.get(str(pid), 0)) + quantity)
    session["cart"] = cart
    flash("পণ্য কার্টে যোগ হয়েছে।", "success")
    return redirect(url_for("cart"))


@app.route("/cart")
def cart():
    items = cart_items()
    total = sum(i["price"] * i["quantity"] for i in items)
    return page(CART, "শপিং কার্ট", items=items, total=total)


@app.route("/cart/update", methods=["POST"])
def cart_update():
    cart_data = dict(session.get("cart", {}))
    remove = request.form.get("remove")
    if remove:
        cart_data.pop(str(remove), None)
    else:
        for key in list(cart_data):
            try:
                qty = max(0, min(99, int(request.form.get("qty_" + key, cart_data[key]))))
            except (TypeError, ValueError):
                qty = 1
            if qty == 0:
                cart_data.pop(key, None)
            else:
                cart_data[key] = qty
    session["cart"] = cart_data
    return redirect(url_for("cart"))


@app.route("/wishlist")
def wishlist_page():
    ids = session.get("wishlist", [])
    rows = []
    if ids:
        rows = get_db().execute("SELECT p.*,c.name category_name FROM products p JOIN categories c ON c.key=p.category_key WHERE p.active=1 AND p.id IN ("+",".join("?" for _ in ids)+")", ids).fetchall()
    body = r'''<h1>পছন্দের পণ্য</h1>{% if products %}<div class="product-grid">{% for p in products %}{{ card(p=p)|safe }}{% endfor %}</div>{% else %}<div class="panel empty">এখনো কোনো পণ্য পছন্দের তালিকায় নেই।</div>{% endif %}'''
    return page(body, "পছন্দের পণ্য", products=rows, card=render_product_card)


@app.route("/wishlist/toggle/<int:pid>", methods=["POST"])
def wishlist_toggle(pid):
    if not get_db().execute("SELECT id FROM products WHERE id=? AND active=1", (pid,)).fetchone():
        abort(404)
    ids = list(session.get("wishlist", []))
    if pid in ids:
        ids.remove(pid)
        flash("পছন্দের তালিকা থেকে সরানো হয়েছে।", "success")
    else:
        ids = (ids + [pid])[-50:]
        flash("পছন্দের তালিকায় যোগ হয়েছে।", "success")
    session["wishlist"] = ids
    return redirect(request.referrer or url_for("wishlist_page"))


@app.route("/register", methods=["GET", "POST"])
@app.route("/customer/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()[:120]
        email = (request.form.get("email") or "").strip().lower()[:254]
        phone = (request.form.get("phone") or "").strip()[:32]
        password = request.form.get("password", "")
        if not name or "@" not in email or len(password) < 8:
            flash("নাম, সঠিক ইমেইল ও কমপক্ষে ৮ অক্ষরের পাসওয়ার্ড দিন।", "danger")
        else:
            db = get_db()
            if db.execute("SELECT 1 FROM users WHERE lower(email)=?", (email,)).fetchone():
                flash("এই ইমেইলে অ্যাকাউন্ট আছে—লগইন করুন।", "warning")
            else:
                now = time.time()
                pending = db.execute("SELECT sent_at FROM pending_registrations WHERE email=?", (email,)).fetchone()
                if pending and now - pending["sent_at"] < 60:
                    flash("নতুন OTP পাঠানোর আগে এক মিনিট অপেক্ষা করুন।", "warning")
                else:
                    otp = f"{secrets.randbelow(1000000):06d}"
                    db.execute("INSERT OR REPLACE INTO pending_registrations(email,name,phone,password_hash,otp_hash,expires_at,sent_at,attempts) VALUES(?,?,?,?,?,?,?,0)",
                      (email,name,phone,generate_password_hash(password,method="pbkdf2:sha256"),generate_password_hash(otp,method="pbkdf2:sha256"),now+600,now))
                    db.commit()
                    try:
                        channel = deliver_registration_otp(email,phone,otp)
                        session["pending_email"] = email
                        flash("যাচাই কোড " + channel + " পাঠানো হয়েছে।", "success")
                        return redirect(url_for("verify_otp"))
                    except Exception as exc:
                        db.execute("DELETE FROM pending_registrations WHERE email=?", (email,))
                        db.commit()
                        flash(str(exc), "danger")
    return page(AUTH, "অ্যাকাউন্ট খুলুন", "Faiz Online Shop-এ গ্রাহক অ্যাকাউন্ট তৈরি করুন।", heading="অ্যাকাউন্ট খুলুন", subheading="অর্ডার ও ডেলিভারি আপডেট এক জায়গায় রাখুন।", mode="register")


VERIFY_OTP = r'''<div style="max-width:470px;margin:28px auto" class="panel"><h1>OTP যাচাই</h1><p>নিবন্ধনের সময় দেওয়া WhatsApp বা ইমেইলে পাঠানো ৬ সংখ্যার কোড লিখুন। কোড ১০ মিনিট কার্যকর থাকবে।</p><form method="post">{{ csrf }}<div class="field"><label>৬ সংখ্যার OTP</label><input name="otp" inputmode="numeric" pattern="[0-9]{6}" minlength="6" maxlength="6" autocomplete="one-time-code" required></div><button class="btn btn-primary" style="margin-top:12px;width:100%">যাচাই করে অ্যাকাউন্ট খুলুন</button></form><form method="post" action="{{ url_for('resend_otp') }}" style="margin-top:9px">{{ csrf }}<button class="btn btn-outline" style="width:100%">আবার OTP পাঠান</button></form></div>'''


@app.route("/verify-otp", methods=["GET", "POST"])
@app.route("/customer/verify-otp", methods=["GET", "POST"])
def verify_otp():
    email = session.get("pending_email")
    if not email:
        return redirect(url_for("register"))
    db = get_db()
    pending = db.execute("SELECT * FROM pending_registrations WHERE email=?", (email,)).fetchone()
    if not pending:
        session.pop("pending_email", None)
        return redirect(url_for("register"))
    if request.method == "POST":
        if pending["expires_at"] < time.time() or pending["attempts"] >= 5:
            db.execute("DELETE FROM pending_registrations WHERE email=?", (email,))
            db.commit()
            session.pop("pending_email", None)
            flash("OTP-এর মেয়াদ শেষ। আবার অ্যাকাউন্ট তৈরি করুন।", "warning")
            return redirect(url_for("register"))
        otp = (request.form.get("otp") or "").strip()
        if check_password_hash(pending["otp_hash"], otp):
            try:
                cur = db.execute("INSERT INTO users(name,email,phone,password_hash) VALUES(?,?,?,?)", (pending["name"],pending["email"],pending["phone"],pending["password_hash"]))
                db.execute("DELETE FROM pending_registrations WHERE email=?", (email,))
                db.commit()
                saved_cart, saved_wishlist = session.get("cart", {}), session.get("wishlist", [])
                session.clear()
                session["user_id"],session["user_name"],session["user_email"],session["user_phone"] = cur.lastrowid,pending["name"],pending["email"],pending["phone"]
                if saved_cart: session["cart"] = saved_cart
                if saved_wishlist: session["wishlist"] = saved_wishlist
                session.permanent = True
                flash("OTP যাচাই হয়েছে। অ্যাকাউন্ট তৈরি হয়েছে।", "success")
                return redirect(url_for("home"))
            except sqlite3.IntegrityError:
                db.rollback()
                flash("এই ইমেইলে অ্যাকাউন্ট আছে—লগইন করুন।", "warning")
                return redirect(url_for("login"))
        db.execute("UPDATE pending_registrations SET attempts=attempts+1 WHERE email=?", (email,))
        db.commit()
        flash("OTP ভুল। আবার যাচাই করুন।", "danger")
    return page(VERIFY_OTP, "OTP যাচাই", "নিরাপদে অ্যাকাউন্ট যাচাই করুন।")


@app.route("/resend-otp", methods=["POST"])
def resend_otp():
    email = session.get("pending_email")
    if not email:
        return redirect(url_for("register"))
    db = get_db()
    pending = db.execute("SELECT * FROM pending_registrations WHERE email=?", (email,)).fetchone()
    if not pending:
        return redirect(url_for("register"))
    now = time.time()
    if now - pending["sent_at"] < 60:
        flash("নতুন OTP পাঠানোর আগে এক মিনিট অপেক্ষা করুন।", "warning")
        return redirect(url_for("verify_otp"))
    otp = f"{secrets.randbelow(1000000):06d}"
    db.execute("UPDATE pending_registrations SET otp_hash=?,expires_at=?,sent_at=?,attempts=0 WHERE email=?", (generate_password_hash(otp,method="pbkdf2:sha256"),now+600,now,email))
    db.commit()
    try:
        channel = deliver_registration_otp(email,pending["phone"],otp)
        flash("নতুন OTP " + channel + " পাঠানো হয়েছে।", "success")
    except Exception as exc:
        flash(str(exc), "danger")
    return redirect(url_for("verify_otp"))


@app.route("/login", methods=["GET", "POST"])
@app.route("/customer/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password", "")
        user = get_db().execute("SELECT * FROM users WHERE lower(email)=?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            saved_cart = session.get("cart", {})
            saved_wishlist = session.get("wishlist", [])
            session.clear()
            session["user_id"], session["user_name"], session["user_email"], session["user_phone"] = user["id"], user["name"], user["email"], user["phone"]
            if saved_cart:
                session["cart"] = saved_cart
            if saved_wishlist:
                session["wishlist"] = saved_wishlist
            session.permanent = True
            flash("লগইন হয়েছে।", "success")
            return redirect(url_for("home"))
        flash("ইমেইল বা পাসওয়ার্ড সঠিক নয়।", "danger")
    return page(AUTH, "লগইন", "Faiz Online Shop-এ লগইন করুন।", heading="আবার স্বাগতম", subheading="তোমার অর্ডার দেখতে লগইন করো।", mode="login")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("লগআউট হয়েছে।", "success")
    return redirect(url_for("home"))


def oauth_json(url, data=None):
    payload = None if data is None else urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=payload, headers={"Accept":"application/json"}, method="POST" if payload else "GET")
    with urllib.request.urlopen(req, timeout=15) as response:
        return json.loads(response.read().decode())


@app.route("/auth/google")
def oauth_start():
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    if not client_id or not os.environ.get("GOOGLE_CLIENT_SECRET"):
        flash("Google login এখনো কনফিগার করা হয়নি।", "warning")
        return redirect(url_for("login"))
    state = secrets.token_urlsafe(24)
    session["google_state"] = state
    callback = PUBLIC_URL + url_for("oauth_callback")
    params = {"client_id":client_id,"redirect_uri":callback,"response_type":"code","scope":"openid email profile","state":state,"prompt":"select_account"}
    return redirect("https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params))


@app.route("/auth/google/callback")
def oauth_callback():
    state = session.pop("google_state", None)
    if not state or not secrets.compare_digest(state, request.args.get("state", "")):
        flash("Google sign-in যাচাই করা যায়নি। আবার চেষ্টা করুন।", "danger")
        return redirect(url_for("login"))
    try:
        callback = PUBLIC_URL + url_for("oauth_callback")
        token = oauth_json("https://oauth2.googleapis.com/token", {"code":request.args.get("code", ""),"client_id":os.environ["GOOGLE_CLIENT_ID"],"client_secret":os.environ["GOOGLE_CLIENT_SECRET"],"redirect_uri":callback,"grant_type":"authorization_code"})
        req = urllib.request.Request("https://openidconnect.googleapis.com/v1/userinfo", headers={"Authorization":"Bearer " + token["access_token"],"Accept":"application/json"})
        with urllib.request.urlopen(req, timeout=15) as response:
            profile = json.loads(response.read().decode())
        if not profile.get("email") or not profile.get("email_verified"):
            raise ValueError("Verified Google email required")
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE lower(email)=?", (profile["email"].lower(),)).fetchone()
        if not user:
            cur = db.execute("INSERT INTO users(name,email,password_hash) VALUES(?,?,?)", (profile.get("name") or "Customer",profile["email"].lower(),generate_password_hash(secrets.token_urlsafe(32), method="pbkdf2:sha256")))
            db.commit()
            user = db.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
        saved_cart = session.get("cart", {})
        saved_wishlist = session.get("wishlist", [])
        session.clear()
        session["user_id"], session["user_name"], session["user_email"], session["user_phone"] = user["id"],user["name"],user["email"],user["phone"]
        if saved_cart:
            session["cart"] = saved_cart
        if saved_wishlist:
            session["wishlist"] = saved_wishlist
        session.permanent = True
        return redirect(url_for("home"))
    except Exception:
        app.logger.exception("Google OAuth sign-in failed")
        flash("Google login সম্পন্ন হয়নি। কনফিগারেশন যাচাই করুন।", "danger")
        return redirect(url_for("login"))


@app.route("/checkout", methods=["GET", "POST"])
def checkout():
    if not session.get("user_id"):
        flash("অর্ডার করতে আগে লগইন করুন।", "warning")
        return redirect(url_for("login", next=url_for("checkout")))
    items = cart_items()
    if not items:
        flash("কার্টে কোনো পণ্য নেই।", "warning")
        return redirect(url_for("shop"))
    total = sum(i["price"]*i["quantity"] for i in items)
    if request.method == "POST":
        name = (request.form.get("customer_name") or "").strip()[:120]
        email = (request.form.get("email") or "").strip().lower()[:254]
        phone = (request.form.get("phone") or "").strip()[:32]
        address = (request.form.get("address") or "").strip()[:1000]
        payment = request.form.get("payment_method", "cod")
        if payment not in {"cod", "bkash"} or not all([name,email,phone,address]) or "@" not in email:
            flash("নাম, ইমেইল, ফোন, ঠিকানা ও পেমেন্ট পদ্ধতি যাচাই করুন।", "danger")
        else:
            db = get_db()
            order_number = "FZ" + datetime.now(timezone.utc).strftime("%y%m%d") + secrets.token_hex(3).upper()
            try:
                db.execute("BEGIN IMMEDIATE")
                for item in items:
                    current = db.execute("SELECT stock FROM products WHERE id=? AND active=1", (item["id"],)).fetchone()
                    if not current or current["stock"] < item["quantity"]:
                        raise ValueError("একটি পণ্যের স্টক বদলে গেছে। কার্ট আপডেট করে আবার চেষ্টা করুন।")
                cur = db.execute("INSERT INTO orders(order_number,user_id,customer_name,email,phone,address,payment_method,payment_reference,total) VALUES(?,?,?,?,?,?,?,?,?)", (order_number,session["user_id"],name,email,phone,address,payment,request.form.get("payment_reference","")[:120],total))
                for item in items:
                    db.execute("INSERT INTO order_items(order_id,product_id,product_name,quantity,unit_price) VALUES(?,?,?,?,?)", (cur.lastrowid,item["id"],item["name"],item["quantity"],item["price"]))
                    db.execute("UPDATE products SET stock=stock-? WHERE id=?", (item["quantity"],item["id"]))
                db.commit()
            except Exception as exc:
                db.rollback()
                flash(str(exc) if isinstance(exc, ValueError) else "অর্ডার সেভ করা যায়নি। আবার চেষ্টা করুন।", "danger")
                return redirect(url_for("cart"))
            session["cart"] = {}
            send_order_email(order_number,email,name,total)
            return page(ORDER_DONE, "অর্ডার গ্রহণ করা হয়েছে", order_number=order_number)
    return page(CHECKOUT, "চেকআউট", "ডেলিভারি ও পেমেন্টের তথ্য দিয়ে অর্ডার নিশ্চিত করুন।", items=items,total=total,user_name=session.get("user_name", ""),user_email=session.get("user_email", ""),user_phone=session.get("user_phone", ""))


@app.route("/orders")
def orders():
    if not session.get("user_id"):
        return redirect(url_for("login"))
    rows = get_db().execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC", (session["user_id"],)).fetchall()
    return page(ORDERS, "আমার অর্ডার", rows=rows)


def require_admin():
    if not session.get("is_admin"):
        return redirect(url_for("admin_login"))
    return None


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        expected = os.environ.get("FAYEZ_ADMIN_PASSWORD", "")
        username = os.environ.get("FAYEZ_ADMIN_USERNAME", "fayz")
        if expected and secrets.compare_digest(request.form.get("username", ""), username) and secrets.compare_digest(request.form.get("password", ""), expected):
            session.clear()
            session["is_admin"] = True
            return redirect(url_for("admin_dashboard"))
        flash("অ্যাডমিন ইউজারনেম বা পাসওয়ার্ড সঠিক নয়।", "danger")
    return page(ADMIN_LOGIN, "স্টোর অ্যাডমিন")


@app.route("/admin")
def admin_dashboard():
    denied = require_admin()
    if denied:
        return denied
    products = get_products(order="p.id DESC", limit=100)
    orders = get_db().execute("SELECT * FROM orders ORDER BY id DESC LIMIT 30").fetchall()
    return page(ADMIN, "স্টোর পরিচালনা", products=products, orders=orders, components=COMPONENTS)


@app.route("/admin/product/add", methods=["POST"])
def admin_product_add():
    denied = require_admin()
    if denied:
        return denied
    name = (request.form.get("name") or "").strip()[:180]
    category_key = request.form.get("category_key", "")
    if not name or not get_db().execute("SELECT 1 FROM categories WHERE key=?", (category_key,)).fetchone():
        flash("পণ্যের নাম ও ক্যাটাগরি দিন।", "danger")
        return redirect(url_for("admin_dashboard"))
    try:
        price = max(1, int(request.form.get("price", 0)))
        stock = max(0, int(request.form.get("stock", 0)))
        wattage = max(0, int(request.form.get("wattage", 0)))
    except ValueError:
        flash("দাম, স্টক বা wattage-এর মান ঠিক নয়।", "danger")
        return redirect(url_for("admin_dashboard"))
    db = get_db()
    db.execute("INSERT INTO products(name,category_key,component_type,price,stock,image,description,brand,socket,wattage,is_demo) VALUES(?,?,?,?,?,?,?,?,?,?,0)", (name,category_key,request.form.get("component_type", ""),price,stock,(request.form.get("image") or "").strip()[:1000],(request.form.get("description") or "").strip()[:3000],(request.form.get("brand") or "").strip()[:100],(request.form.get("socket") or "").strip()[:40],wattage))
    db.commit()
    flash("পণ্য যোগ হয়েছে।", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/order/<int:oid>/status", methods=["POST"])
def admin_order_status(oid):
    denied = require_admin()
    if denied:
        return denied
    allowed = {"নতুন", "নিশ্চিত", "পাঠানো হয়েছে", "সম্পন্ন", "বাতিল"}
    status = request.form.get("status", "")
    if status not in allowed:
        abort(400)
    db = get_db()
    try:
        db.execute("BEGIN IMMEDIATE")
        order = db.execute("SELECT status FROM orders WHERE id=?", (oid,)).fetchone()
        if order and status == "বাতিল" and order["status"] != "বাতিল":
            for item in db.execute("SELECT product_id,quantity FROM order_items WHERE order_id=?", (oid,)).fetchall():
                if item["product_id"]:
                    db.execute("UPDATE products SET stock=stock+? WHERE id=?", (item["quantity"],item["product_id"]))
        elif order and order["status"] == "বাতিল" and status != "বাতিল":
            for item in db.execute("SELECT product_id,quantity FROM order_items WHERE order_id=?", (oid,)).fetchall():
                available = db.execute("SELECT stock FROM products WHERE id=?", (item["product_id"],)).fetchone()
                if available and available["stock"] < item["quantity"]:
                    raise ValueError("অর্ডার পুনরায় চালু করার মতো পর্যাপ্ত স্টক নেই।")
                if item["product_id"]:
                    db.execute("UPDATE products SET stock=stock-? WHERE id=?", (item["quantity"],item["product_id"]))
        db.execute("UPDATE orders SET status=? WHERE id=?", (status,oid))
        db.commit()
    except ValueError as exc:
        db.rollback()
        flash(str(exc),"danger")
        return redirect(url_for("admin_dashboard") + "#orders")
    flash("অর্ডারের অবস্থা আপডেট হয়েছে।", "success")
    return redirect(url_for("admin_dashboard") + "#orders")


@app.route("/admin/product/<int:pid>/update", methods=["POST"])
def admin_product_update(pid):
    denied = require_admin()
    if denied:
        return denied
    name = (request.form.get("name") or "").strip()[:180]
    try:
        price = max(1,int(request.form.get("price",0)))
        stock = max(0,int(request.form.get("stock",0)))
    except ValueError:
        flash("দাম ও স্টকের সংখ্যা যাচাই করুন।","danger")
        return redirect(url_for("admin_dashboard")+"#products")
    if not name:
        flash("পণ্যের নাম খালি রাখা যাবে না।","danger")
    else:
        db=get_db()
        db.execute("UPDATE products SET name=?,price=?,stock=?,is_demo=0 WHERE id=?",(name,price,stock,pid))
        db.commit()
        flash("পণ্যের তথ্য আপডেট হয়েছে।","success")
    return redirect(url_for("admin_dashboard")+"#products")


@app.route("/admin/logout", methods=["POST"])
def admin_logout():
    session.clear()
    return redirect(url_for("home"))


@app.route("/robots.txt")
def robots():
    return "User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /login\nDisallow: /register\nSitemap: " + PUBLIC_URL + "/sitemap.xml\n", 200, {"Content-Type":"text/plain; charset=utf-8"}


@app.route("/sitemap.xml")
def sitemap():
    urls = [PUBLIC_URL + "/", PUBLIC_URL + "/shop", PUBLIC_URL + "/pc-builder"]
    urls += [PUBLIC_URL + "/shop?cat=" + urllib.parse.quote(c[0]) for c in CATEGORIES]
    urls += [PUBLIC_URL + url_for("product_detail",pid=p["id"]) for p in get_db().execute("SELECT id FROM products WHERE active=1").fetchall()]
    xml = '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + "".join("<url><loc>" + url.replace("&", "&amp;") + "</loc></url>" for url in urls) + "</urlset>"
    return xml, 200, {"Content-Type":"application/xml; charset=utf-8"}


@app.route("/health")
def health():
    return {"status":"ok","service":SITE_NAME}


@app.errorhandler(404)
def not_found(_error):
    body = r'''<div class="panel empty"><h1>পেজটি পাওয়া যায়নি</h1><p>লিংকটি বদলে গেছে বা সরানো হয়েছে।</p><a class="btn btn-primary" href="{{ url_for('home') }}">হোমে ফিরুন</a></div>'''
    return page(body,"পেজ পাওয়া যায়নি"),404


@app.errorhandler(400)
def bad_request(error):
    body = r'''<div class="panel empty"><h1>অনুরোধটি সম্পন্ন হয়নি</h1><p>{{ message }}</p><a class="btn btn-primary" href="{{ url_for('home') }}">হোমে ফিরুন</a></div>'''
    return page(body,"অনুরোধ যাচাই করুন",message=getattr(error,"description","ফর্মটি রিফ্রেশ করে আবার চেষ্টা করুন।")),400


init_db()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
