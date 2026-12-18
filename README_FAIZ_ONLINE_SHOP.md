# Faiz Online Shop

This is the replacement storefront entry point for the Render service. It includes a responsive shop, product search and categories, customer accounts, session cart, checkout and order history, an admin catalog/order panel, and a PC component builder with CPU/motherboard socket checks and an estimated power note.

## Render deployment

- Build command: `pip install -r requirements.txt`
- Start command: `gunicorn Fayez_Online_Shop_READY_TO_RUN:app --workers 1 --timeout 120`
- Health check path: `/health`

## Environment settings

- `FAYEZ_ADMIN_PASSWORD` is required for the admin panel. The current Render service already has this variable.
- `FAYEZ_ADMIN_USERNAME` is optional; it defaults to `fayz`.
- `FAYEZ_SECRET_KEY` should be set to a long random value for stable customer sessions.
- `FAYEZ_DATA_DIR` can point at a mounted persistent disk (for example `/var/data`). The app stores `faiz_shop_v2.sqlite3` there. Without a persistent disk, Render's filesystem can reset after a restart or redeploy, so accounts, orders, inventory changes, and carts may be lost.
- `MAIL_USERNAME` and `MAIL_PASSWORD` enable order confirmation emails through Gmail SMTP.
- `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` enable Google sign-in. Set the Google OAuth redirect URI to `https://fayez-online-shop-c6ky.onrender.com/auth/google/callback`.
- WhatsApp OTP uses `WHATSAPP_ACCESS_TOKEN` and `WHATSAPP_PHONE_NUMBER_ID`. Optionally set `WHATSAPP_OTP_TEMPLATE`, `WHATSAPP_OTP_LANGUAGE`, and `WHATSAPP_GRAPH_VERSION` (defaults: `faiz_verification_code`, `en_US`, and `v27.0`). The WhatsApp Business sender number must be registered in Meta, and the approved authentication template must include one body text placeholder. If these WhatsApp settings are absent, signup OTP uses the configured email sender.

## Before taking real orders

The first launch seeds clearly marked sample products to show the catalog and PC Builder. Replace sample product names, pictures, prices, stock, and technical specs from `/admin` before selling. Checkout currently supports cash on delivery and manual bKash reference entry; no online payment gateway is connected. Google sign-in is conditional on OAuth credentials. WhatsApp OTP also needs a configured WhatsApp Business Cloud API provider and approved template; no provider credentials are present in the Render service today.

The app never commits the previous database file. It uses a separate `faiz_shop_v2.sqlite3` file so the earlier shop data remains available for recovery.
