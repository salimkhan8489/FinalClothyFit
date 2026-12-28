CLOTHYFIT UPDATE – SIMPLE SETUP

1. Open your .env file (create it by copying .env.example if needed).
2. Add this line and choose your own password:
   BUSINESS_RETURN_PASSWORD=YourStrongPasswordHere
3. Keep .env private. Do not upload it to GitHub.
4. Restart the Flask app after changing .env.
5. Login to Admin Panel. Click “Business Return” on the left.
6. Enter the Business Return password. It automatically locks after 15 minutes without activity. You can also click Lock.

WHAT CHANGED
- Added a separate password-protected Business Return area.
- Added a 15-minute inactivity lock and manual Lock button.
- Protected Business Return admin pages on the server, not just in the browser.
- Added RTO order statuses and an RTO tracking section.
- Added a Terms & Conditions page and help email link.
- Existing customer login, OTP, products, checkout and normal admin login were kept as they were.

RTO USE
Go to Main Admin > Orders. Change an order status to one of the RTO statuses. Then open Business Return > RTO Management to track it.

NOTE
Terms & Conditions are a starter business-policy draft. Review your actual return rules, refund timelines, business identity and legal requirements before publishing. The daily backup currently runs when Business Return is opened for the first time that day; on serverless hosting such as Vercel, local files may not persist, so use persistent storage for reliable backups.
