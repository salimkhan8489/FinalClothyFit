
"use strict";

/* =====================================================
   GENFIT PREMIUM E-COMMERCE SYSTEM
   Cart + Wishlist + Variants + Stock + Animations
   Brand: Beige & Chocolate
===================================================== */

const GENFIT_CART_KEY = "genfitCart";
const GENFIT_WISHLIST_KEY = "genfitWishlist";

const GF_THEME = {
    cream: "#F8F4EC",
    beige: "#E8DCC8",
    sand: "#B99B7B",
    chocolate: "#4B3328",
    dark: "#352319"
};

const GF_PLACEHOLDER =
    "https://placehold.co/150x180/E8DCC8/4B3328?text=ClothyFit";

let gfToastTimer = null;
let gfPackingTimer = null;
let gfPreviousFocus = null;


/* =====================================================
   1. SAFE STORAGE
===================================================== */

function gfReadStorage(key) {
    try {
        const value = JSON.parse(localStorage.getItem(key));
        return Array.isArray(value) ? value : [];
    } catch (error) {
        console.error("GENFIT storage read error:", error);
        return [];
    }
}

function gfWriteStorage(key, value) {
    try {
        localStorage.setItem(key, JSON.stringify(value));
        return true;
    } catch (error) {
        console.error("GENFIT storage write error:", error);
        showToast("Unable to save. Please check browser storage.");
        return false;
    }
}


/* =====================================================
   2. CART STORAGE
===================================================== */

function getCart() {
    return gfReadStorage(GENFIT_CART_KEY).filter(item =>
        item &&
        item.id !== undefined &&
        item.id !== null
    );
}

function saveCart(cart) {
    if (!gfWriteStorage(GENFIT_CART_KEY, cart)) {
        return false;
    }

    updateCartCount();
    renderMiniCart();
    displayCart();

    window.dispatchEvent(
        new CustomEvent("genfit:cart-updated")
    );

    return true;
}


/* =====================================================
   3. WISHLIST STORAGE
===================================================== */

function getGenFitWishlist() {
    return gfReadStorage(GENFIT_WISHLIST_KEY).filter(item =>
        item &&
        item.id !== undefined &&
        item.id !== null
    );
}

function saveGenFitWishlist(wishlist) {
    if (!gfWriteStorage(GENFIT_WISHLIST_KEY, wishlist)) {
        return false;
    }

    updateGenFitWishlistButtons();

    window.dispatchEvent(
        new CustomEvent("genfit:wishlist-updated")
    );

    return true;
}

function getGenFitProductId(product) {
    if (!product || product.id === undefined || product.id === null) {
        return "";
    }

    return String(product.id);
}

function getWishlistVariantKey(product) {
    return String(
        product.variant_id ??
        product.color ??
        "default"
    ).trim().toLowerCase();
}

function isGenFitProductWishlisted(product) {
    const id = getGenFitProductId(product);
    const variant = getWishlistVariantKey(product);

    return getGenFitWishlist().some(item =>
        getGenFitProductId(item) === id &&
        getWishlistVariantKey(item) === variant
    );
}


/* =====================================================
   4. TOAST NOTIFICATION
===================================================== */

function showToast(message) {
    let toast = document.getElementById("gf-toast");

    if (!toast) {
        toast = document.createElement("div");
        toast.id = "gf-toast";
        toast.setAttribute("role", "status");
        toast.setAttribute("aria-live", "polite");

        document.body.appendChild(toast);
    }

    toast.textContent = message;
    toast.classList.remove("show");

    void toast.offsetWidth;

    toast.classList.add("show");

    clearTimeout(gfToastTimer);

    gfToastTimer = setTimeout(() => {
        toast.classList.remove("show");
    }, 2600);
}


/* =====================================================
   5. CART COUNT
===================================================== */

function updateCartCount() {
    const cart = getCart();

    const count = cart.reduce((total, item) => {
        return total + Math.max(
            0,
            Math.floor(Number(item.quantity) || 0)
        );
    }, 0);

    const elements = [
        document.getElementById("cart-count"),
        document.getElementById("floating-cart-count"),
        document.getElementById("gf-drawer-count"),
        document.getElementById("gf-floating-cart-count-pop")
    ];

    elements.forEach(element => {
        if (!element) return;

        element.textContent =
            element.id === "gf-drawer-count"
                ? `(${count})`
                : count;

        element.setAttribute(
            "aria-label",
            `${count} items in shopping bag`
        );
    });

    return count;
}


/* =====================================================
   6. PRICE HELPERS
===================================================== */

function gfGetPrice(product) {
    const price = Number(
        product?.selling_price ??
        product?.price ??
        0
    );

    return Number.isFinite(price) && price >= 0
        ? price
        : 0;
}

function gfGetMrp(product) {
    const mrp = Number(
        product?.mrp ??
        product?.original_price ??
        product?.selling_price ??
        product?.price ??
        0
    );

    return Number.isFinite(mrp) && mrp >= 0
        ? mrp
        : 0;
}

function gfGetDiscount(product) {
    const mrp = gfGetMrp(product);
    const price = gfGetPrice(product);

    if (mrp <= price || mrp <= 0) return 0;

    return Math.round(((mrp - price) / mrp) * 100);
}

function gfFormatPrice(price) {
    return "₹" + Number(price || 0).toLocaleString(
        "en-IN",
        {
            minimumFractionDigits: 0,
            maximumFractionDigits: 2
        }
    );
}


/* =====================================================
   7. PRODUCT SIZE AND STOCK
===================================================== */

function hasProductSizes(product) {
    return Array.isArray(product?.sizes) &&
        product.sizes.length > 0;
}

function getAvailableStock(product, size = "") {
    if (!product) return 0;

    const sizeStock = product.size_stock || {};

    if (hasProductSizes(product)) {
        if (!size) return 0;

        if (
            Object.prototype.hasOwnProperty.call(
                sizeStock,
                size
            )
        ) {
            const stock = Number(sizeStock[size]);

            return Number.isFinite(stock)
                ? Math.max(0, stock)
                : 0;
        }

        return 0;
    }

    if (
        product.stock !== undefined &&
        product.stock !== null &&
        product.stock !== ""
    ) {
        const stock = Number(product.stock);

        return Number.isFinite(stock)
            ? Math.max(0, stock)
            : 0;
    }

    return 999;
}

function getFirstAvailableSize(product) {
    if (!hasProductSizes(product)) return "";

    return product.sizes.find(size =>
        getAvailableStock(product, size) > 0
    ) || "";
}


/* =====================================================
   8. VARIANT IDENTIFICATION
===================================================== */

function getVariantKey(product) {
    if (
        product.variant_id !== undefined &&
        product.variant_id !== null &&
        product.variant_id !== ""
    ) {
        return String(product.variant_id);
    }

    return String(product.color || "")
        .trim()
        .toLowerCase();
}

function getCartItemVariantKey(item) {
    return getVariantKey(item);
}


/* =====================================================
   9. PRODUCT OPTIONS
===================================================== */

function getProductOptions() {
    const sizeElement =
        document.getElementById("product-size");

    const quantityElement =
        document.getElementById("product-quantity");

    const rawQuantity = quantityElement
        ? Number(quantityElement.value)
        : 1;

    return {
        size: sizeElement?.value || "",
        quantity:
            Number.isFinite(rawQuantity)
                ? Math.floor(rawQuantity)
                : 1
    };
}

function getCurrentProductData() {
    const button =
        document.querySelector(".add-to-cart") ||
        document.querySelector(".buy-now");

    try {
        return JSON.parse(
            button?.dataset.product || "{}"
        );
    } catch (error) {
        console.error("GENFIT product data error:", error);
        return {};
    }
}


/* =====================================================
   10. PRODUCT STOCK MESSAGE
===================================================== */

function updateSelectedSizeStock() {
    const sizeElement =
        document.getElementById("product-size");

    const stockMessage =
        document.getElementById("stock-message");

    const quantityInput =
        document.getElementById("product-quantity");

    const addButton =
        document.querySelector(".add-to-cart");

    const buyButton =
        document.querySelector(".buy-now");

    if (!sizeElement) return;

    const product = getCurrentProductData();
    const size = sizeElement.value;

    if (!size) {
        if (stockMessage) {
            stockMessage.textContent =
                "Please select your size.";

            stockMessage.classList.remove("out-stock");
        }

        if (quantityInput) {
            quantityInput.value = 1;
            quantityInput.max = 1;
        }

        if (addButton) addButton.disabled = true;
        if (buyButton) buyButton.disabled = true;

        return;
    }

    const stock = getAvailableStock(product, size);

    if (quantityInput) {
        quantityInput.value = 1;
        quantityInput.max = Math.max(1, stock);
    }

    if (stockMessage) {
        stockMessage.textContent = stock > 0
            ? `✓ ${stock} pieces available in size ${size}`
            : `Sorry! Size ${size} is out of stock.`;

        stockMessage.classList.toggle(
            "out-stock",
            stock < 1
        );
    }

    if (addButton) addButton.disabled = stock < 1;
    if (buyButton) buyButton.disabled = stock < 1;
}


/* =====================================================
   11. IMAGE PATH
===================================================== */

function getCartImageUrl(image) {
    if (!image) return GF_PLACEHOLDER;

    const path = String(image).trim();

    if (/^(https?:\/\/|data:|\/)/i.test(path)) {
        return path;
    }

    if (path.startsWith("static/")) {
        return "/" + path;
    }

    if (path.startsWith("uploads/")) {
        return "/static/" + path;
    }

    return "/static/uploads/" +
        encodeURIComponent(path);
}


/* =====================================================
   12. CART ANIMATIONS
===================================================== */

function animateCartIcon() {
    const elements = [
        document.querySelector(".gf-cart-link"),
        document.getElementById("gf-floating-cart-pop")
    ];

    elements.forEach(element => {
        if (!element) return;

        element.classList.remove("gf-cart-animated");

        void element.offsetWidth;

        element.classList.add("gf-cart-animated");
    });
}

function animateAddButton(button) {
    if (!button) return;

    clearTimeout(button._gfResetTimer);

    if (!button.dataset.originalHTML) {
        button.dataset.originalHTML = button.innerHTML;
    }

    button.classList.add("gf-success-animation");
    button.innerHTML = "✓ Added to Bag";

    button._gfResetTimer = setTimeout(() => {
        button.classList.remove("gf-success-animation");
        button.innerHTML = button.dataset.originalHTML;
    }, 1600);
}


/* =====================================================
   13. FLOATING CART
===================================================== */

function showFloatingCartIcon() {
    const button =
        document.getElementById("gf-floating-cart-pop");

    if (!button) return;

    button.classList.add("is-visible");
}


/* =====================================================
   14. PACKING ANIMATION
===================================================== */

function playPackingAnimation() {
    const animation =
        document.getElementById("gf-packing-animation");

    if (!animation) {
        showFloatingCartIcon();
        return;
    }

    clearTimeout(gfPackingTimer);

    animation.classList.add("is-active");

    gfPackingTimer = setTimeout(() => {
        animation.classList.remove("is-active");
        showFloatingCartIcon();
    }, 1900);
}


/* =====================================================
   15. ADD TO CART
===================================================== */

function addToCart(product, button, quantity = 1, size = "") {
    if (
        !product ||
        product.id === undefined ||
        product.id === null
    ) {
        showToast("Product information is missing.");
        return false;
    }

    quantity = Math.floor(Number(quantity));

    if (!Number.isFinite(quantity) || quantity < 1) {
        showToast("Please select a valid quantity.");
        return false;
    }

    if (hasProductSizes(product) && !size) {
        showToast("Please select a size first.");
        return false;
    }

    const stock = getAvailableStock(product, size);

    if (stock < 1) {
        showToast("Sorry! This selection is out of stock.");
        return false;
    }

    if (quantity > stock) {
        showToast(`Only ${stock} pieces available.`);
        return false;
    }

    const price = gfGetPrice(product);
    const mrp = gfGetMrp(product);
    const cart = getCart();
    const variantKey = getVariantKey(product);

    const existing = cart.find(item =>
        String(item.id) === String(product.id) &&
        getCartItemVariantKey(item) === variantKey &&
        String(item.size || "") === String(size || "")
    );

    if (existing) {
        const currentQuantity = Math.max(
            0,
            Number(existing.quantity) || 0
        );

        if (currentQuantity + quantity > stock) {
            showToast(
                `Only ${stock} pieces available in this selection.`
            );

            return false;
        }

        existing.quantity = currentQuantity + quantity;
        existing.stock = stock;
        existing.price = price;
        existing.mrp = mrp;
        existing.discount = gfGetDiscount(product);
        existing.image = product.image || existing.image;
        existing.name = product.name || existing.name;
        existing.color = product.color || existing.color;
        existing.color_hex =
            product.color_hex || existing.color_hex;
        existing.variant_id =
            product.variant_id ?? existing.variant_id ?? "";

        existing.size_stock =
            product.size_stock || existing.size_stock || {};

    } else {
        cart.push({
            id: product.id,
            variant_id: product.variant_id ?? "",
            name: product.name || "GENFIT Product",

            price: price,
            mrp: mrp,
            discount: gfGetDiscount(product),

            image: product.image || "",

            color: product.color || "",
            color_hex: product.color_hex || "",

            stock: stock,
            quantity: quantity,
            size: size || "",

            sizes: Array.isArray(product.sizes)
                ? product.sizes
                : [],

            size_stock: product.size_stock || {}
        });
    }

    if (!saveCart(cart)) return false;

    animateCartIcon();
    animateAddButton(button);

    showToast(
        "✓ " + (product.name || "Product") +
        " added to your bag!"
    );

    playPackingAnimation();

    return true;
}


/* =====================================================
   16. ADD TO CART HANDLER
===================================================== */

function handleAddToCart(button) {
    try {
        const product = JSON.parse(
            button.dataset.product || "{}"
        );

        const options = getProductOptions();

        let selectedSize = options.size;

        const isDetailsPage =
            Boolean(document.getElementById("product-size"));

        if (
            !isDetailsPage &&
            hasProductSizes(product) &&
            !selectedSize
        ) {
            selectedSize = getFirstAvailableSize(product);

            if (!selectedSize) {
                showToast("This product is out of stock.");
                return;
            }
        }

        addToCart(
            product,
            button,
            options.quantity,
            selectedSize
        );

    } catch (error) {
        console.error("GENFIT add-to-cart error:", error);
        showToast("Unable to add product. Please try again.");
    }
}


/* =====================================================
   17. BUY NOW
===================================================== */

function handleBuyNow(button) {
    try {
        const product = JSON.parse(
            button.dataset.product || "{}"
        );

        const options = getProductOptions();

        const added = addToCart(
            product,
            null,
            options.quantity,
            options.size
        );

        if (!added) return;

        const originalHTML = button.innerHTML;

        button.disabled = true;
        button.classList.add("gf-buy-loading");

        button.innerHTML =
            '<span class="gf-spinner"></span> Processing...';

        setTimeout(() => {
            window.location.href = "/cart";
            button.innerHTML = originalHTML;
        }, 650);

    } catch (error) {
        console.error("GENFIT buy-now error:", error);
        showToast("Unable to process your order.");
    }
}


/* =====================================================
   18. CART ITEM DESCRIPTION
===================================================== */

function getCartItemDescription(item) {
    const details = [];

    if (item.color) {
        details.push("Colour: " + item.color);
    }

    if (item.size) {
        details.push("Size: " + item.size);
    }

    return details.length
        ? details.join(" | ")
        : "Standard";
}


/* =====================================================
   19. CREATE CART DRAWER
===================================================== */

function createMiniCartMarkup() {
    if (document.getElementById("gf-cart-drawer")) {
        return;
    }

    const markup = `
        <div class="gf-cart-backdrop"
             id="gf-cart-backdrop"></div>

        <aside class="gf-cart-drawer"
               id="gf-cart-drawer"
               role="dialog"
               aria-modal="true"
               aria-label="Shopping bag"
               aria-hidden="true"
               tabindex="-1">

            <div class="gf-cart-drawer-header">
                <div>
                    <p class="eyebrow">GENFIT COLLECTION</p>
                    <h2>Your Bag
                        <span id="gf-drawer-count">(0)</span>
                    </h2>
                </div>

                <button type="button"
                        class="gf-cart-close"
                        id="gf-cart-close"
                        aria-label="Close shopping bag">
                    ×
                </button>
            </div>

            <div class="gf-cart-drawer-items"
                 id="gf-cart-drawer-items"></div>

            <div class="gf-cart-drawer-footer">
                <div class="gf-drawer-subtotal">
                    <span>Subtotal</span>
                    <strong id="gf-drawer-subtotal">₹0</strong>
                </div>

                <div id="gf-drawer-savings"></div>

                <p>Shipping and taxes calculated at checkout.</p>

                <a href="/checkout"
                   class="gf-drawer-checkout">
                    <span>PROCEED TO CHECKOUT</span>
                    <span>→</span>
                </a>

                <a href="/cart"
                   class="gf-view-full-cart">
                    View Full Shopping Bag
                </a>
            </div>
        </aside>

        <div class="gf-packing-animation"
             id="gf-packing-animation">
            <div class="gf-packing-box">
                <div class="gf-packing-product"></div>
                <div class="gf-packing-tissue"></div>
                <div class="gf-packing-flap"></div>
            </div>

            <h3 class="gf-packing-title">
                Packed with care!
            </h3>

            <span>Your new favourite is in your bag.</span>
        </div>

        <button type="button"
                id="gf-floating-cart-pop"
                aria-label="Open shopping bag"
                title="Your Shopping Bag">

            <svg viewBox="0 0 24 24"
                 aria-hidden="true">
                <path d="M5 8h14l1 13H4L5 8Z"></path>
                <path d="M9 9V6a3 3 0 0 1 6 0v3"></path>
            </svg>

            <span id="gf-floating-cart-count-pop">0</span>
        </button>
    `;

    document.body.insertAdjacentHTML("beforeend", markup);
}


/* =====================================================
   20. CART DRAWER STYLES
===================================================== */

(function addCartStyles() {
    if (document.getElementById("gf-cart-styles")) return;

    const style = document.createElement("style");
    style.id = "gf-cart-styles";

    style.textContent = `
        @keyframes gf-pop {
            0% { transform: scale(1); }
            35% { transform: scale(1.2); }
            100% { transform: scale(1); }
        }

        @keyframes gf-toast-in {
            from {
                opacity: 0;
                transform: translate(-50%, 15px);
            }
            to {
                opacity: 1;
                transform: translate(-50%, 0);
            }
        }

        @keyframes gf-spin {
            to { transform: rotate(360deg); }
        }

        @keyframes gf-item-in {
            from {
                opacity: 0;
                transform: translateX(15px);
            }
            to {
                opacity: 1;
                transform: translateX(0);
            }
        }

        .gf-cart-animated {
            animation: gf-pop .5s ease;
        }

        .gf-success-animation {
            background: #4B3328 !important;
            color: #F8F4EC !important;
        }

        .gf-buy-loading {
            opacity: .7;
            pointer-events: none;
        }

        .gf-spinner {
            display: inline-block;
            width: 14px;
            height: 14px;
            border: 2px solid #ffffff80;
            border-top-color: white;
            border-radius: 50%;
            animation: gf-spin .7s linear infinite;
            vertical-align: middle;
            margin-right: 8px;
        }

        #gf-toast {
            position: fixed;
            bottom: 90px;
            left: 50%;
            transform: translateX(-50%);
            background: #4B3328;
            color: #F8F4EC;
            padding: 14px 22px;
            border-radius: 30px;
            z-index: 999999;
            font-size: 14px;
            box-shadow: 0 5px 20px #0003;
            display: none;
            max-width: 90%;
            text-align: center;
        }

        #gf-toast.show {
            display: block;
            animation: gf-toast-in .3s ease;
        }

        .gf-cart-backdrop {
            position: fixed;
            inset: 0;
            background: rgba(53,35,25,.48);
            backdrop-filter: blur(3px);
            z-index: 99990;
            opacity: 0;
            visibility: hidden;
            transition: .3s ease;
        }

        .gf-cart-backdrop.is-visible {
            opacity: 1;
            visibility: visible;
        }

        .gf-cart-drawer {
            position: fixed;
            top: 0;
            right: 0;
            width: min(460px, 100%);
            height: 100vh;
            height: 100dvh;
            background: #F8F4EC;
            color: #4B3328;
            z-index: 99991;
            display: flex;
            flex-direction: column;
            box-shadow: -15px 0 55px rgba(0,0,0,.15);
            transform: translateX(105%);
            visibility: hidden;
            transition: transform .4s cubic-bezier(.22,1,.36,1),
                        visibility .4s;
            overflow: hidden;
        }

        .gf-cart-drawer.is-open {
            transform: translateX(0);
            visibility: visible;
        }

        body.gf-cart-open {
            overflow: hidden;
        }

        .gf-cart-drawer-header {
            padding: 25px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid #D9C7B2;
            flex-shrink: 0;
        }

        .gf-cart-drawer-header .eyebrow {
            font-size: 10px;
            letter-spacing: 2px;
            color: #9B8068;
            margin: 0 0 7px;
        }

        .gf-cart-drawer-header h2 {
            font-family: 'Playfair Display', Georgia, serif;
            font-size: 25px;
            color: #4B3328;
            margin: 0;
        }

        #gf-drawer-count {
            font-size: 15px;
            color: #9B8068;
        }

        .gf-cart-close {
            width: 42px;
            height: 42px;
            border: 1px solid #B99B7B;
            border-radius: 50%;
            background: transparent;
            color: #4B3328;
            font-size: 27px;
            cursor: pointer;
            transition: .25s ease;
        }

        .gf-cart-close:hover {
            background: #4B3328;
            color: #F8F4EC;
            transform: rotate(90deg);
        }

        .gf-cart-drawer-items {
            flex: 1;
            overflow-y: auto;
            padding: 15px 25px;
            min-height: 0;
        }

        .gf-drawer-item {
            display: grid;
            grid-template-columns: 88px 1fr;
            gap: 15px;
            padding: 17px 0;
            border-bottom: 1px solid #D9C7B2;
            animation: gf-item-in .3s ease;
        }

        .gf-drawer-item img {
            width: 88px;
            height: 110px;
            object-fit: cover;
            border-radius: 8px;
            background: #E8DCC8;
        }

        .gf-drawer-item-info {
            min-width: 0;
            display: flex;
            flex-direction: column;
            align-items: flex-start;
        }

        .gf-drawer-item-info h3 {
            font-size: 14px;
            line-height: 1.4;
            margin: 2px 0 6px;
            color: #4B3328;
        }

        .gf-item-size {
            font-size: 12px;
            color: #9B8068;
            margin: 0 0 6px;
        }

        .gf-item-price {
            font-size: 14px;
            font-weight: 700;
            color: #4B3328;
            margin: 0;
        }

        .gf-item-price del {
            color: #A99583;
            font-size: 11px;
            font-weight: 400;
            margin-right: 5px;
        }

        .gf-item-discount {
            color: #6F573F;
            font-size: 11px;
            margin-top: 3px;
        }

        .gf-drawer-item-bottom {
            width: 100%;
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-top: auto;
            padding-top: 9px;
            gap: 8px;
        }

        .gf-quantity-control {
            display: flex;
            align-items: center;
            border: 1px solid #B99B7B;
            border-radius: 30px;
            overflow: hidden;
        }

        .gf-quantity-control button {
            border: 0;
            background: transparent;
            color: #4B3328;
            width: 29px;
            height: 27px;
            cursor: pointer;
            font-size: 16px;
        }

        .gf-quantity-control button:hover {
            background: #E8DCC8;
        }

        .gf-quantity-control button:disabled {
            opacity: .35;
            cursor: not-allowed;
        }

        .gf-quantity-control span {
            min-width: 22px;
            text-align: center;
            font-size: 12px;
            font-weight: 700;
        }

        .gf-drawer-remove {
            background: transparent;
            border: 0;
            color: #8C6552;
            font-size: 11px;
            text-decoration: underline;
            cursor: pointer;
        }

        .gf-drawer-empty {
            min-height: 320px;
            height: 100%;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            text-align: center;
            padding: 25px;
        }

        .gf-empty-bag-icon {
            width: 75px;
            height: 75px;
            border: 1px solid #B99B7B;
            border-radius: 50%;
            display: grid;
            place-items: center;
            font-size: 35px;
            color: #4B3328;
            margin-bottom: 20px;
        }

        .gf-drawer-empty h3 {
            font-family: 'Playfair Display', Georgia, serif;
            font-size: 23px;
            margin: 0 0 8px;
            color: #4B3328;
        }

        .gf-drawer-empty p {
            font-size: 13px;
            color: #9B8068;
            margin-bottom: 20px;
        }

        .gf-drawer-empty button {
            padding: 13px 23px;
            border: 0;
            background: #4B3328;
            color: #F8F4EC;
            border-radius: 30px;
            cursor: pointer;
        }

        .gf-cart-drawer-footer {
            padding: 20px 27px 24px;
            border-top: 1px solid #D9C7B2;
            background: #F8F4EC;
            flex-shrink: 0;
        }

        .gf-drawer-subtotal {
            display: flex;
            justify-content: space-between;
            align-items: center;
            font-size: 15px;
            font-weight: 600;
        }

        .gf-drawer-subtotal strong {
            font-size: 21px;
            color: #4B3328;
        }

        .gf-drawer-savings {
            color: #78604A;
            font-size: 12px;
            margin-top: 8px;
        }

        .gf-cart-drawer-footer > p {
            color: #9B8068;
            font-size: 11px;
            margin: 8px 0 17px;
        }

        .gf-drawer-checkout {
            width: 100%;
            min-height: 52px;
            padding: 15px 18px;
            background: #4B3328;
            color: #F8F4EC !important;
            display: flex;
            justify-content: space-between;
            align-items: center;
            text-decoration: none;
            font-size: 12px;
            font-weight: 700;
            letter-spacing: 1px;
            border-radius: 5px;
            transition: .25s ease;
        }

        .gf-drawer-checkout:hover {
            background: #352319;
            transform: translateY(-2px);
        }

        .gf-view-full-cart {
            display: block;
            text-align: center;
            margin-top: 14px;
            color: #4B3328 !important;
            font-size: 12px;
            text-decoration: underline;
        }

        .gf-packing-animation {
            display: none;
            position: fixed;
            inset: 0;
            z-index: 99995;
            background: rgba(248,244,236,.97);
            flex-direction: column;
            align-items: center;
            justify-content: center;
            text-align: center;
        }

        .gf-packing-animation.is-active {
            display: flex;
        }

        .gf-packing-box {
            width: 155px;
            height: 125px;
            position: relative;
            margin-bottom: 32px;
            animation: gf-box-bounce 1.2s ease-in-out infinite;
        }

        .gf-packing-box::before {
            content: "";
            position: absolute;
            left: 8px;
            bottom: 0;
            width: 139px;
            height: 92px;
            background: #B99B7B;
            border-radius: 5px 5px 12px 12px;
        }

        .gf-packing-box::after {
            content: "";
            position: absolute;
            top: 25px;
            left: 8px;
            width: 139px;
            height: 20px;
            background: #E8DCC8;
            border-radius: 5px;
        }

        .gf-packing-tissue {
            position: absolute;
            z-index: 2;
            left: 38px;
            top: 8px;
            width: 80px;
            height: 70px;
            background: #F8F4EC;
            clip-path: polygon(0 0,100% 0,85% 100%,50% 72%,15% 100%);
            animation: gf-tissue-move 1.5s ease-in-out infinite;
        }

        .gf-packing-product {
            position: absolute;
            z-index: 3;
            left: 54px;
            top: 20px;
            width: 48px;
            height: 50px;
            background: #4B3328;
            border-radius: 6px;
            animation: gf-product-pack 1.5s ease-in-out infinite;
        }

        .gf-packing-flap {
            position: absolute;
            z-index: 4;
            left: 8px;
            top: 26px;
            width: 139px;
            height: 16px;
            background: #4B3328;
            border-radius: 4px;
        }

        @keyframes gf-box-bounce {
            0%, 100% { transform: translateY(0); }
            50% { transform: translateY(-9px); }
        }

        @keyframes gf-tissue-move {
            0%, 30% { transform: translateY(-12px); opacity: 0; }
            55%, 100% { transform: translateY(0); opacity: 1; }
        }

        @keyframes gf-product-pack {
            0% { transform: translateY(-42px); opacity: 0; }
            40% { transform: translateY(-15px); opacity: 1; }
            100% { transform: translateY(20px); opacity: .2; }
        }

        .gf-packing-title {
            font-family: 'Playfair Display', Georgia, serif;
            color: #4B3328;
            font-size: 25px;
            margin-bottom: 8px;
        }

        .gf-packing-animation > span {
            color: #9B8068;
            font-size: 13px;
        }

        .gf-floating-cart {
            display: none !important;
        }

        #gf-floating-cart-pop {
            position: fixed;
            right: 25px;
            bottom: 115px;
            width: 76px;
            height: 76px;
            border: none;
            border-radius: 24px;
            background: #4B3328;
            color: #F8F4EC;
            display: flex;
            align-items: center;
            justify-content: center;
            cursor: pointer;
            z-index: 99980;
            opacity: 0;
            visibility: hidden;
            transform: scale(.5);
            box-shadow: 0 12px 30px rgba(53,35,25,.25);
            transition: .3s ease;
        }

        #gf-floating-cart-pop.is-visible {
            opacity: 1;
            visibility: visible;
            transform: scale(1);
            animation: gf-bag-appear .65s ease;
        }

        #gf-floating-cart-pop svg {
            width: 37px;
            height: 37px;
            stroke: #F8F4EC;
            fill: none;
            stroke-width: 1.8;
            stroke-linecap: round;
            stroke-linejoin: round;
        }

        #gf-floating-cart-count-pop {
            position: absolute;
            top: -7px;
            right: -7px;
            min-width: 27px;
            height: 27px;
            padding: 0 6px;
            border-radius: 50px;
            background: #E8DCC8;
            color: #4B3328;
            border: 2px solid #F8F4EC;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 12px;
            font-weight: 800;
        }

        @keyframes gf-bag-appear {
            0% { transform: scale(.3) translateX(50px); opacity: 0; }
            65% { transform: scale(1.1); opacity: 1; }
            100% { transform: scale(1); opacity: 1; }
        }

        .gf-wishlist-btn {
            width: 44px;
            min-width: 44px;
            height: 44px;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            padding: 0;
            border: 1px solid #B99B7B;
            border-radius: 12px;
            color: #4B3328;
            background: #F8F4EC;
            cursor: pointer;
            transition: .2s ease;
        }

        .gf-wishlist-btn:hover,
        .gf-wishlist-btn.is-active {
            background: #E8DCC8;
            border-color: #4B3328;
        }

        .gf-wishlist-btn svg {
            display: block;
        }

        .gf-wishlist-btn:focus-visible,
        .gf-cart-drawer button:focus-visible,
        #gf-floating-cart-pop:focus-visible {
            outline: 2px solid #4B3328;
            outline-offset: 3px;
        }

        @media(max-width:600px) {
            #gf-floating-cart-pop {
                width: 68px;
                height: 68px;
                right: 17px;
                bottom: 95px;
                border-radius: 21px;
            }

            #gf-floating-cart-pop svg {
                width: 33px;
                height: 33px;
            }

            .gf-cart-drawer {
                width: 100%;
            }

            .gf-cart-drawer-header {
                padding: 20px;
            }

            .gf-cart-drawer-items {
                padding: 10px 18px;
            }

            .gf-cart-drawer-footer {
                padding: 17px 20px 20px;
            }

            .gf-drawer-item {
                grid-template-columns: 78px 1fr;
            }

            .gf-drawer-item img {
                width: 78px;
                height: 100px;
            }
        }

        @media(prefers-reduced-motion:reduce) {
            .gf-cart-drawer,
            .gf-cart-backdrop,
            .gf-cart-animated,
            .gf-packing-box,
            .gf-packing-product,
            .gf-packing-tissue,
            .gf-wishlist-btn,
            #gf-floating-cart-pop {
                animation: none !important;
                transition: none !important;
            }
        }
    `;

    document.head.appendChild(style);
})();


/* =====================================================
   21. RENDER MINI CART
===================================================== */

function renderMiniCart() {
    const container =
        document.getElementById("gf-cart-drawer-items");

    const subtotalElement =
        document.getElementById("gf-drawer-subtotal");

    const savingsElement =
        document.getElementById("gf-drawer-savings");

    const footer =
        document.querySelector(".gf-cart-drawer-footer");

    updateCartCount();

    if (!container) return;

    const cart = getCart();

    container.innerHTML = "";

    if (!cart.length) {
        container.innerHTML = `
            <div class="gf-drawer-empty">
                <span class="gf-empty-bag-icon">♧</span>
                <h3>Your bag is waiting</h3>
                <p>Looks like you haven't added anything yet.</p>
                <button type="button" id="gf-continue-shopping">
                    Continue Shopping
                </button>
            </div>
        `;

        if (subtotalElement) {
            subtotalElement.textContent = "₹0";
        }

        if (savingsElement) {
            savingsElement.textContent = "";
        }

        if (footer) footer.style.display = "none";

        return;
    }

    if (footer) footer.style.display = "";

    let total = 0;
    let mrpTotal = 0;

    cart.forEach((item, index) => {
        const price = gfGetPrice(item);
        const mrp = Math.max(price, gfGetMrp(item));
        const quantity = Math.max(
            1,
            Math.floor(Number(item.quantity) || 1)
        );

        total += price * quantity;
        mrpTotal += mrp * quantity;

        const row = document.createElement("article");
        row.className = "gf-drawer-item";

        const image = document.createElement("img");
        image.src = getCartImageUrl(item.image);
        image.alt = item.name || "GENFIT product";
        image.loading = "lazy";

        image.onerror = function() {
            this.onerror = null;
            this.src = GF_PLACEHOLDER;
        };

        const info = document.createElement("div");
        info.className = "gf-drawer-item-info";

        const name = document.createElement("h3");
        name.textContent = item.name || "GENFIT Product";

        const details = document.createElement("p");
        details.className = "gf-item-size";
        details.textContent = getCartItemDescription(item);

        const priceText = document.createElement("p");
        priceText.className = "gf-item-price";

        priceText.textContent =
            gfFormatPrice(price * quantity);

        if (mrp > price) {
            priceText.innerHTML =
                `<del>${gfFormatPrice(mrp * quantity)}</del> ` +
                `${gfFormatPrice(price * quantity)}`;

            const discount = document.createElement("span");
            discount.className = "gf-item-discount";
            discount.textContent =
                `${gfGetDiscount(item)}% OFF`;

            info.append(name, details, priceText, discount);
        } else {
            info.append(name, details, priceText);
        }

        const bottom = document.createElement("div");
        bottom.className = "gf-drawer-item-bottom";

        const quantityControl = document.createElement("div");
        quantityControl.className = "gf-quantity-control";

        const minus = document.createElement("button");
        minus.type = "button";
        minus.textContent = "−";
        minus.dataset.cartAction = "decrease";
        minus.dataset.index = index;
        minus.setAttribute("aria-label", "Decrease quantity");

        const quantityText = document.createElement("span");
        quantityText.textContent = quantity;

        const plus = document.createElement("button");
        plus.type = "button";
        plus.textContent = "+";
        plus.dataset.cartAction = "increase";
        plus.dataset.index = index;
        plus.setAttribute("aria-label", "Increase quantity");

        const stock = Number(item.stock);

        if (Number.isFinite(stock) && quantity >= stock) {
            plus.disabled = true;
        }

        quantityControl.append(minus, quantityText, plus);

        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "gf-drawer-remove";
        remove.textContent = "Remove";
        remove.dataset.cartAction = "remove";
        remove.dataset.index = index;

        bottom.append(quantityControl, remove);
        info.append(bottom);

        row.append(image, info);
        container.appendChild(row);
    });

    if (subtotalElement) {
        subtotalElement.textContent = gfFormatPrice(total);
    }

    if (savingsElement) {
        const savings = Math.max(0, mrpTotal - total);

        savingsElement.className = "gf-drawer-savings";
        savingsElement.textContent = savings > 0
            ? `You save ${gfFormatPrice(savings)} on this bag`
            : "";
    }
}


/* =====================================================
   22. UPDATE MINI CART ITEM
===================================================== */

function updateMiniCartItem(index, action) {
    const cart = getCart();
    const item = cart[index];

    if (!item) return;

    const quantity = Math.max(
        1,
        Math.floor(Number(item.quantity) || 1)
    );

    const stock = Number(item.stock);

    if (action === "increase") {
        if (
            Number.isFinite(stock) &&
            quantity >= stock
        ) {
            showToast("Available stock limit reached!");
            return;
        }

        item.quantity = quantity + 1;
    }

    if (action === "decrease") {
        if (quantity <= 1) {
            cart.splice(index, 1);
        } else {
            item.quantity = quantity - 1;
        }
    }

    if (action === "remove") {
        cart.splice(index, 1);
        showToast("Product removed from your bag.");
    }

    saveCart(cart);
}


/* =====================================================
   23. OPEN AND CLOSE MINI CART
===================================================== */

function openMiniCart() {
    const drawer =
        document.getElementById("gf-cart-drawer");

    const backdrop =
        document.getElementById("gf-cart-backdrop");

    if (!drawer || !backdrop) return;

    gfPreviousFocus = document.activeElement;

    renderMiniCart();

    drawer.classList.add("is-open");
    backdrop.classList.add("is-visible");

    drawer.setAttribute("aria-hidden", "false");

    document.body.classList.add("gf-cart-open");

    setTimeout(() => {
        document.getElementById("gf-cart-close")?.focus();
    }, 100);
}

function closeMiniCart() {
    const drawer =
        document.getElementById("gf-cart-drawer");

    const backdrop =
        document.getElementById("gf-cart-backdrop");

    const animation =
        document.getElementById("gf-packing-animation");

    if (!drawer || !backdrop) return;

    drawer.classList.remove("is-open");
    backdrop.classList.remove("is-visible");

    drawer.setAttribute("aria-hidden", "true");

    document.body.classList.remove("gf-cart-open");

    if (animation) {
        animation.classList.remove("is-active");
    }

    if (
        gfPreviousFocus &&
        typeof gfPreviousFocus.focus === "function"
    ) {
        gfPreviousFocus.focus();
    }
}


/* =====================================================
   24. CART PAGE DISPLAY
===================================================== */

function displayCart() {
    const container =
        document.getElementById("cart-items");

    const totalElement =
        document.getElementById("cart-total");

    updateCartCount();

    if (!container || !totalElement) return;

    const cart = getCart();

    container.innerHTML = "";

    let total = 0;
    let mrpTotal = 0;

    if (!cart.length) {
        container.textContent =
            "Your shopping bag is empty.";

        totalElement.textContent = "Total: ₹0";

        return;
    }

    cart.forEach((item, index) => {
        const price = gfGetPrice(item);
        const mrp = Math.max(price, gfGetMrp(item));
        const quantity = Math.max(
            1,
            Math.floor(Number(item.quantity) || 1)
        );

        const subtotal = price * quantity;

        total += subtotal;
        mrpTotal += mrp * quantity;

        const row = document.createElement("div");
        row.className = "cart-item";

        const image = document.createElement("img");
        image.src = getCartImageUrl(item.image);
        image.alt = item.name || "GENFIT product";
        image.loading = "lazy";

        image.onerror = function() {
            this.onerror = null;
            this.src = GF_PLACEHOLDER;
        };

        const info = document.createElement("div");
        info.className = "cart-product-info";

        const name = document.createElement("h3");
        name.textContent = item.name || "GENFIT Product";

        const details = document.createElement("p");
        details.textContent = getCartItemDescription(item);

        const priceText = document.createElement("p");
        priceText.textContent =
            gfFormatPrice(price) + " × " + quantity;

        const subtotalText = document.createElement("p");
        subtotalText.textContent =
            "Subtotal: " + gfFormatPrice(subtotal);

        const mrpText = document.createElement("p");

        if (mrp > price) {
            mrpText.textContent =
                "MRP: " + gfFormatPrice(mrp * quantity);
        }

        info.append(
            name,
            details,
            priceText,
            mrpText,
            subtotalText
        );

        const minus = document.createElement("button");
        minus.type = "button";
        minus.textContent = "−";
        minus.setAttribute("aria-label", "Decrease quantity");

        minus.addEventListener("click", () => {
            changeQuantity(index, -1);
        });

        const plus = document.createElement("button");
        plus.type = "button";
        plus.textContent = "+";
        plus.setAttribute("aria-label", "Increase quantity");

        const stock = Number(item.stock);

        if (
            Number.isFinite(stock) &&
            quantity >= stock
        ) {
            plus.disabled = true;
        }

        plus.addEventListener("click", () => {
            changeQuantity(index, 1);
        });

        const remove = document.createElement("button");
        remove.type = "button";
        remove.textContent = "Remove";

        remove.addEventListener("click", () => {
            removeItem(index);
        });

        row.append(
            image,
            info,
            minus,
            plus,
            remove
        );

        container.appendChild(row);
    });

    totalElement.textContent =
        "Total: " + gfFormatPrice(total);

    const savingsElement =
        document.getElementById("cart-savings");

    if (savingsElement) {
        savingsElement.textContent =
            mrpTotal > total
                ? "You save " + gfFormatPrice(mrpTotal - total)
                : "";
    }
}


/* =====================================================
   25. CART PAGE QUANTITY
===================================================== */

function changeQuantity(index, change) {
    const cart = getCart();

    if (!cart[index]) return;

    const current = Math.max(
        1,
        Math.floor(Number(cart[index].quantity) || 1)
    );

    const next = current + change;
    const stock = Number(cart[index].stock);

    if (next < 1) {
        cart.splice(index, 1);
    } else if (
        Number.isFinite(stock) &&
        next > stock
    ) {
        showToast("Available stock limit reached!");
        return;
    } else {
        cart[index].quantity = next;
    }

    saveCart(cart);
}


/* =====================================================
   26. REMOVE ITEM
===================================================== */

function removeItem(index) {
    const cart = getCart();

    if (!cart[index]) return;

    cart.splice(index, 1);

    saveCart(cart);

    showToast("Product removed from your bag.");
}


/* =====================================================
   27. CLEAR CART
===================================================== */

function clearCart() {
    if (!confirm("Are you sure you want to clear your bag?")) {
        return;
    }

    if (!gfWriteStorage(GENFIT_CART_KEY, [])) return;

    updateCartCount();
    renderMiniCart();
    displayCart();

    window.dispatchEvent(
        new CustomEvent("genfit:cart-updated")
    );

    showToast("Your bag is now empty.");
}


/* =====================================================
   28. WISHLIST HEART ICON
===================================================== */

function getGenFitHeartIcon(isActive) {
    return `
        <svg viewBox="0 0 24 24"
             width="21"
             height="21"
             aria-hidden="true"
             focusable="false"
             fill="${isActive ? '#4B3328' : 'none'}"
             stroke="#4B3328"
             stroke-width="1.8"
             stroke-linecap="round"
             stroke-linejoin="round">

            <path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1.1-1.1a5.5 5.5 0 0 0-7.8 7.8l1.1 1.1L12 21l7.8-7.5 1.1-1.1a5.5 5.5 0 0 0-.1-7.8Z"></path>
        </svg>`;
}


/* =====================================================
   29. UPDATE WISHLIST BUTTONS
===================================================== */

function updateGenFitWishlistButtons() {
    document.querySelectorAll(".gf-wishlist-btn")
        .forEach(button => {
            let product;

            try {
                product = JSON.parse(
                    button.getAttribute("data-product") || "{}"
                );
            } catch (error) {
                button.disabled = true;
                return;
            }

            const active =
                isGenFitProductWishlisted(product);

            button.classList.toggle("is-active", active);

            button.setAttribute(
                "aria-pressed",
                String(active)
            );

            button.setAttribute(
                "aria-label",
                active
                    ? "Remove from wishlist"
                    : "Add to wishlist"
            );

            button.setAttribute(
                "title",
                active
                    ? "Remove from wishlist"
                    : "Add to wishlist"
            );

            button.innerHTML =
                getGenFitHeartIcon(active);
        });
}


/* =====================================================
   30. TOGGLE WISHLIST
===================================================== */

function toggleGenFitWishlist(product) {
    const productId = getGenFitProductId(product);

    if (!productId) {
        showToast("Product information is missing.");
        return;
    }

    const wishlist = getGenFitWishlist();

    const variant = getWishlistVariantKey(product);

    const existingIndex = wishlist.findIndex(item =>
        getGenFitProductId(item) === productId &&
        getWishlistVariantKey(item) === variant
    );

    if (existingIndex >= 0) {
        wishlist.splice(existingIndex, 1);

        if (!saveGenFitWishlist(wishlist)) return;

        showToast("Removed from wishlist.");
    } else {
        wishlist.push(product);

        if (!saveGenFitWishlist(wishlist)) return;

        showToast("Added to wishlist!");
    }
}


/* =====================================================
   31. EVENT INITIALIZATION
===================================================== */

function initializeMiniCart() {
    const closeButton =
        document.getElementById("gf-cart-close");

    const backdrop =
        document.getElementById("gf-cart-backdrop");

    closeButton?.addEventListener(
        "click",
        closeMiniCart
    );

    backdrop?.addEventListener(
        "click",
        closeMiniCart
    );

    document.querySelectorAll(".gf-cart-link")
        .forEach(link => {
            link.addEventListener("click", event => {
                if (
                    !document.getElementById("gf-cart-drawer")
                ) {
                    return;
                }

                event.preventDefault();
                openMiniCart();
            });
        });

    document.getElementById("gf-floating-cart-pop")
        ?.addEventListener("click", openMiniCart);

    document.getElementById("gf-cart-drawer-items")
        ?.addEventListener("click", event => {
            const button = event.target.closest(
                "[data-cart-action]"
            );

            if (button) {
                updateMiniCartItem(
                    Number(button.dataset.index),
                    button.dataset.cartAction
                );

                return;
            }

            if (
                event.target.closest("#gf-continue-shopping")
            ) {
                closeMiniCart();
            }
        });

    document.addEventListener("keydown", event => {
        const drawer =
            document.getElementById("gf-cart-drawer");

        if (
            event.key === "Escape" &&
            drawer?.classList.contains("is-open")
        ) {
            closeMiniCart();
        }
    });

    renderMiniCart();
}


/* =====================================================
   32. MAIN CART INITIALIZATION
===================================================== */

function initializeGenFitCart() {
    if (window.__genfitCartInitialized) return;

    window.__genfitCartInitialized = true;

    createMiniCartMarkup();

    updateCartCount();
    displayCart();

    initializeMiniCart();

    if (getCart().length > 0) {
        showFloatingCartIcon();
    }

    document.addEventListener("click", event => {
        const button = event.target.closest(".add-to-cart");

        if (!button) return;

        event.preventDefault();

        if (button.disabled) return;

        handleAddToCart(button);
    });

    document.addEventListener("click", event => {
        const button = event.target.closest(".buy-now");

        if (!button) return;

        event.preventDefault();

        if (button.disabled) return;

        handleBuyNow(button);
    });

    document.getElementById("product-size")
        ?.addEventListener(
            "change",
            updateSelectedSizeStock
        );

    updateSelectedSizeStock();

    const quantityInput =
        document.getElementById("product-quantity");

    quantityInput?.addEventListener("change", function() {
        const product = getCurrentProductData();

        const size =
            document.getElementById("product-size")?.value || "";

        const stock = getAvailableStock(product, size);

        let quantity = Math.floor(Number(this.value));

        if (!Number.isFinite(quantity) || quantity < 1) {
            quantity = 1;
        }

        if (quantity > stock) {
            quantity = Math.max(1, stock);
            showToast(`Only ${stock} pieces available.`);
        }

        this.value = quantity;
    });

    document.getElementById("clear-cart")
        ?.addEventListener("click", clearCart);

    window.addEventListener("storage", event => {
        if (
            event.key === GENFIT_CART_KEY ||
            event.key === null
        ) {
            updateCartCount();
            displayCart();
            renderMiniCart();
        }
    });

    window.addEventListener(
        "genfit:cart-updated",
        () => {
            updateCartCount();
            displayCart();
            renderMiniCart();
        }
    );

    window.addEventListener("pageshow", () => {
        updateCartCount();
        displayCart();
        renderMiniCart();
    });
}


/* =====================================================
   33. WISHLIST INITIALIZATION
===================================================== */

function initializeGenFitWishlist() {
    if (window.__genfitWishlistInitialized) return;

    window.__genfitWishlistInitialized = true;

    updateGenFitWishlistButtons();

    document.addEventListener("click", event => {
        const button =
            event.target.closest(".gf-wishlist-btn");

        if (!button) return;

        event.preventDefault();
        event.stopPropagation();

        try {
            const product = JSON.parse(
                button.getAttribute("data-product") || "{}"
            );

            toggleGenFitWishlist(product);

        } catch (error) {
            console.error("Wishlist product error:", error);
            showToast("Unable to update wishlist.");
        }
    });

    window.addEventListener("storage", event => {
        if (
            event.key === GENFIT_WISHLIST_KEY ||
            event.key === null
        ) {
            updateGenFitWishlistButtons();
        }
    });

    window.addEventListener(
        "genfit:wishlist-updated",
        updateGenFitWishlistButtons
    );

    window.addEventListener(
        "pageshow",
        updateGenFitWishlistButtons
    );
}


/* =====================================================
   34. START GENFIT
===================================================== */

function initializeGenFit() {
    initializeGenFitCart();
    initializeGenFitWishlist();
}

if (document.readyState === "loading") {
    document.addEventListener(
        "DOMContentLoaded",
        initializeGenFit,
        { once: true }
    );
} else {
    initializeGenFit();
}
