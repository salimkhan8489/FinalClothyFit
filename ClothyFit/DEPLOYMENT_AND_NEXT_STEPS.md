# ClothyFit — updated project notes

## Included in this update
- Replaced the hard-coded Flask session secret with `GENFIT_SECRET_KEY` environment configuration.
- Removed the known hard-coded admin password. Configure `GENFIT_ADMIN_USERNAME` and `GENFIT_ADMIN_PASSWORD` before starting the app. If the password is missing, a one-run random development password is generated and printed in the server log.
- Enabled HttpOnly and SameSite=Lax session cookies; Secure cookies can be enabled with `GENFIT_HTTPS=1` behind HTTPS.
- Added session clearing and constant-time credential comparisons at successful admin login.
- Disabled Flask debug mode and bound the development server to localhost.
- Added total revenue and registered customer metrics to the admin dashboard.
- Added a shared responsive/accessibility polish stylesheet to pages that include the shared navigation.
- Added `.env.example` and this deployment guide.

## Run locally (Windows PowerShell)
1. Install Python 3.10+.
2. Open the `ClothyFit` folder in a terminal.
3. Create and activate a virtual environment:
   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
4. Copy `.env.example` to `.env` and set a long random `GENFIT_SECRET_KEY` plus a unique `GENFIT_ADMIN_PASSWORD`.
5. Load the variables into your terminal (or use a deployment platform's environment-variable settings), then run `py app.py`.
6. Open `http://127.0.0.1:5000`.

## Important before accepting real orders
This is an incremental improvement, not a production-launch certification. The current application still stores products, customers, and orders in JSON files. JSON storage is not suitable for concurrent production writes or reliable inventory transactions. Move these records to a managed database before launch. This updated package provides MongoDB persistence and a one-time JSON migration utility; use atomic inventory/order operations and test concurrency before accepting real orders.

Razorpay is not activated by this package because merchant API credentials and a verified live/test account are required. Do not accept a browser-reported payment success. The production payment flow must create an order server-side, verify the Razorpay signature server-side, and only then mark an order paid. Keep `RAZORPAY_KEY_SECRET` server-side only. Configure webhook signature verification and idempotency before going live.

Other production tasks still required:
- Add CSRF protection to every state-changing form and JSON endpoint.
- Add login/OTP rate limiting and use a real SMS OTP provider; never expose OTPs in production logs or responses.
- Use a production WSGI server (Waitress on Windows, Gunicorn on Linux) behind HTTPS; do not use Flask's development server in production.
- Configure backups, monitoring, structured logs, error pages, and secure upload validation.
- Test all checkout, inventory, refund/cancellation, and order-status paths with test data.
- Add delivery PIN-code serviceability, email/SMS notifications, and customer order tracking.

## Existing behavior retained
Existing product, category, banner, review, cart, wishlist, customer, COD checkout, order, and admin routes/templates are retained. No real payment gateway credentials or external accounts were created or assumed.


## MongoDB setup (production)
1. Create a MongoDB Atlas cluster and a database user with a strong unique password. Restrict network access to your hosting provider where possible.
2. Copy `.env.example` to `.env` and set `MONGODB_URI` and `MONGODB_DATABASE=genfit`. Do not commit `.env`.
3. Install dependencies: `pip install -r requirements.txt`.
4. Back up the JSON files, then run `python migrate_json_to_mongodb.py` once. The migration skips collections that already contain data.
5. Start the application and verify products, customers, orders, categories, reviews and videos before removing or archiving JSON backups.

When `MONGODB_URI` is configured, products, customers, orders, reviews, videos and site settings use MongoDB. Without it, the app intentionally uses its JSON development fallback. Do not use that fallback for a live store.

## Upload limits
- Product/category/banner images: maximum 100 MB per image (PNG, JPG, JPEG, WEBP).
- Product videos: maximum 500 MB per MP4 / WebM file.
- Flask request limit is 650 MB to allow multipart overhead and multi-image product uploads. If using Nginx, apply `nginx-upload-limits.example.conf`. Your hosting platform must also permit this request size and timeout; many shared hosts impose lower limits.
- Large media should ideally be stored in object storage/CDN (for example S3-compatible storage or Cloudinary) rather than on an ephemeral application disk. Local uploads can disappear on redeploy depending on the host.

## Customer Excel export and privacy
The admin dashboard includes a protected Excel export of customer contact/profile fields. Passwords, OTPs, session tokens and authentication secrets are deliberately excluded. OTPs are hashed before being placed in the signed session. The visible demo OTP is for local testing only; set `GENFIT_ALLOW_DEMO_OTP=0` in production and integrate a real SMS OTP provider before opening customer login to the public. The Excel file contains personal information: restrict admin access, store it securely and delete it when no longer needed.

## Payment and launch status
The checkout/payment behavior was intentionally not modified in this update. Razorpay is not activated or verified by this package. Do not represent online payments as working until merchant credentials, server-side order creation, signature verification and webhook verification are configured and tested.

This update adds MongoDB persistence plumbing, migration tooling, upload limits and customer Excel export. It does not by itself complete third-party SMS/email delivery, Razorpay activation, full CSRF coverage, production deployment, real-world browser QA or security certification. Those require provider credentials, hosting configuration and end-to-end testing.

## Added business operations
- Customer order actions: cancellation (before dispatch), return/exchange requests (within 7 days of delivery), UPI/bank refund preference capture, and refund history.
- Admin Business Center: return queue, coupon management, daily/weekly/monthly sales totals, estimated gross profit using order-time cost snapshots, low-stock-by-size alerts, customer complaint replies, admin activity log, and manual backup download.
- Product editor: cost price, HSN code, and GST rate fields. New orders snapshot these values for reporting and invoice display.
- Printable customer/admin invoice page with browser Print / Save as PDF.
- Coupon application is validated again server-side at order placement; discount and usage are stored with the order.

## Daily backup scheduling
The app creates a once-per-day backup the first time an admin opens Business Center. For a true scheduled backup even when nobody opens the dashboard, schedule `backup_daily.py` once per day using Windows Task Scheduler or cron. Example Linux cron (adjust the project path and Python executable):

```cron
15 2 * * * cd /path/to/ClothyFit && /path/to/venv/bin/python backup_daily.py
```

Backups include JSON data, feature data, uploaded media, and MongoDB collection exports when MongoDB is configured. Keep copies off the application server for disaster recovery. Browser-based restore is intentionally disabled; restore a verified archive offline after stopping the app.

## Important business / production limitations
- The current payment provider is still demo/COD only. Refund preferences are recorded for an administrator to process manually; no bank or UPI refund is automatically initiated.
- GST rate and HSN values are entered by the store admin. Have an accountant validate HSN, rate, tax-inclusive/exclusive treatment, seller GSTIN, and invoice format before issuing tax invoices. The included printable document is a basic invoice/receipt template, not a GST compliance certification.
- The 7-day window is measured from the recorded delivery timestamp when the order is marked Delivered. Legacy orders without a delivery timestamp cannot be returned through this workflow.
- Cost/profit analytics are estimates based on cost prices saved on orders; enter accurate product costs before relying on margin reports.
- Refund bank details are customer-submitted information. Restrict admin access, use HTTPS, protect backups, and follow applicable privacy/data-retention requirements.
