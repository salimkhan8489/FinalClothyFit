# ClothyFit – Size Guide, Product Page and Responsive Banner Update

This update is built on the uploaded `clothyfit_final.zip` project. Existing routes, cart/checkout flow, customer accounts, product colour variants, stock, reviews, orders, and admin sections were retained.

## 1. Product size charts
- Each product stores its own `size_chart` object in the existing product record (MongoDB when configured, otherwise `products.json`).
- Add Product and Edit Product now show a Size Chart editor below product colour variants/images.
- The chart type is inferred from the category (tops, hoodies, or bottoms), and editable starter values are filled for S, M, L, XL and XXL.
- Admin can change the chart type and each measurement, or leave an unavailable measurement blank.
- The Edit Product page shows the current product/colour images beside the chart editor. On Add Product, selected product image previews appear after image selection.
- Starter measurements are illustrative defaults, not a universal size standard. Admin should measure the actual garment and verify them before publishing.

## 2. Customer Size Guide
- A Size Guide link appears beside the size selector on Product Details.
- The popup has CM and INCHES controls; inch values are calculated from stored centimetres (cm / 2.54).
- Rows always appear in S, M, L, XL, XXL order.
- If a size is not available in the selected colour variant, or a measurement is blank, the chart shows an em dash (—).
- Rows animate sequentially when the guide opens or the unit changes. The animation is not hover-dependent and respects reduced-motion preferences.

## 3. Product details styling
- Added a more refined cream/beige/chocolate-brown product information panel, rounded image gallery, clearer size buttons and responsive spacing.
- Existing image gallery, colour selection, stock validation, quantity, wishlist, add-to-cart, buy-now, reviews and return-policy content remain in place.

## 4. Homepage banner images
- Hero slides support a required desktop image and an optional mobile image.
- If no mobile image is set, the desktop image is automatically used on phones.
- Admin can add a mobile image, replace desktop/mobile images, update slide copy and destination, or remove the mobile image to return to desktop fallback.
- Recommended dimensions: desktop 1920 × 850 px; mobile 900 × 1200 px. JPG, PNG and WEBP are accepted.
- Existing application-level image limit remains 100 MB per image. The app's overall multipart request limit remains 650 MB.

## Hosting note
The 100 MB setting is enforced by the Flask application, but the hosting platform/proxy may impose a lower HTTP request-body limit. Vercel Function request-body limits can prevent a 100 MB browser upload from reaching Flask. If deployed on Vercel and large uploads fail, use direct-to-object-storage uploads (for example, a signed upload to Vercel Blob or another object store) rather than increasing only Flask's limit.

## Files updated
- `app.py`
- `templates/product.html`
- `templates/admin_add_product.html`
- `templates/admin_edit_product.html`
- `templates/admin.html`
- `templates/index.html`
- `static/css/home.css`
- `static/css/size-chart.css` (new)
- `static/js/size-chart-admin.js` (new)

## Validation performed
- `python -m py_compile app.py`
- `node --check static/js/size-chart-admin.js`
- `node --check static/js/script.js`
- Jinja parser check for all templates

A full live Flask integration test was not run in this environment because Flask is not installed here. Run the project using its `requirements.txt` and test the admin/product flows before production deployment.
