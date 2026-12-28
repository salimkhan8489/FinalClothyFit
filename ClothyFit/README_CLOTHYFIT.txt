ClothyFit — CLOTHING E-COMMERCE WEBSITE

Technology
- Python 3
- Flask
- HTML5 / CSS3 / JavaScript
- Jinja2 templates
- JSON file storage (current version)

Run locally (Windows)
1. Open this ClothyFit folder in terminal.
2. Create environment: py -m venv .venv
3. Activate: .\.venv\Scripts\Activate.ps1
4. Install: pip install -r requirements.txt
5. Copy .env.example to .env and set GENFIT_SECRET_KEY and GENFIT_ADMIN_PASSWORD.
6. Run: py app.py
7. Open: http://127.0.0.1:5000

Read DEPLOYMENT_AND_NEXT_STEPS.md before public deployment.

Important: Razorpay is not yet enabled. COD remains the available checkout method.
JSON storage and remaining production security tasks must be addressed before a real public launch.


============================================================
GENFIT UPDATE: PRICE RANGE + SMS/EMAIL OTP CONFIGURATION
============================================================

PRICE FILTER
- Category page now starts with a selling-price range of INR 299 to INR 999.
- Customers can adjust both ends of the slider and press Apply Filter.
- Category, gender and search filters are preserved when applying the price range.

OTP LOGIN
- Customers can choose SMS OTP (MSG91) or Email OTP (SMTP).
- Email OTP is available to existing customers after they first verify by SMS
  and save their email address in My Account. This is because the store uses
  the verified mobile number as the customer's account/order identifier.
- OTP length: 6 digits; expiry: 5 minutes; maximum attempts: 5; resend/request
  cooldown: 45 seconds. OTP values are stored as keyed hashes, not plaintext.

CONFIGURATION
1. Keep your existing private .env file outside this ZIP. Do NOT overwrite it.
2. Add the following variables to your own .env file (never share their values):

   GENFIT_ALLOW_DEMO_OTP=0
   MSG91_AUTHKEY=your_msg91_authkey
   MSG91_TEMPLATE_ID=your_msg91_otp_template_id
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=587
   SMTP_USERNAME=your_gmail_address
   SMTP_PASSWORD=your_google_app_password
   SMTP_FROM_EMAIL=your_gmail_address
   SMTP_USE_SSL=0

3. In MSG91, create an OTP template containing the exact placeholder ##OTP##.
   Copy its Template ID and your Authkey into .env. Your MSG91 account must be
   approved/configured to send OTP SMS in India.
4. For Gmail, enable Google 2-Step Verification and create a Google App Password.
   Put that App Password in SMTP_PASSWORD; do not use your normal Gmail password.
5. Set GENFIT_ALLOW_DEMO_OTP=1 only for local testing without delivery providers.
   Never enable demo OTP mode on the live website.
6. Restart Flask after changing .env.

IMPORTANT DATA/SECURITY NOTES
- This delivery ZIP intentionally does not include .env or Python virtualenv files.
- Keep your original .env safe and copy only the new OTP variables into it.
- If a real credential was included in a ZIP uploaded/shared outside your machine,
  rotate that credential before production use.
- Live SMS/email delivery cannot be tested until valid MSG91 and SMTP credentials
  are configured. The code has been syntax-checked; run a real test after setup.


LATEST UPDATE
- Category price filter is displayed in a right-side filter panel on desktop and above products on mobile.
- Customers can register/login using either SMS OTP (MSG91) OR Email OTP (SMTP). Only the selected channel is used.
- Email-only customers receive an email-based customer identity; they do not need to first register with SMS.
- Configure MSG91 and/or SMTP credentials in your local .env file. Never commit or share .env.


GENFIT DEMO CHECKOUT + ORDER TRACKING UPDATE
- Customer My Orders remains available from the account page.
- Each order now has a View Full Tracking page.
- Admin can update order status and add courier company, AWB/tracking ID and HTTPS courier tracking URL.
- Manual status steps: Confirmed, Processing, Packed, Shipped, Out for Delivery, Delivered, Cancelled.
- COD adds a Rs. 49 handling fee; Online Demo has no COD fee.
- Online Payment (Demo) is only a non-transactional website preview. The displayed Aman Mujawar QR-style graphic is deliberately non-scannable and is not a UPI payment QR.
- Demo payment records are labelled as demo and excluded from actual collected revenue totals.
- Real Razorpay and courier API integration are not included yet.
- Mobile/tablet/laptop responsive styles are included for checkout, account/order tracking, and admin order controls.

NEW BUSINESS CENTER FEATURES
----------------------------
After admin login, open /admin/business-center to manage return/exchange requests,
coupons, sales and gross-profit estimates, low stock by size, support complaints,
manual backup downloads, and admin activity history.
Customers can use My Orders > Cancel / Return / Exchange, Print Invoice, and the
Customer Support link in their account menu.
Product cost price, HSN code and GST rate can be maintained from Add/Edit Product.

For scheduled daily backups, configure a daily operating-system task to run:
    python backup_daily.py
See DEPLOYMENT_AND_NEXT_STEPS.md for the cron example and production caveats.
