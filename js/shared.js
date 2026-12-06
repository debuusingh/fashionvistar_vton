// ── Shared by every page: header, wishlist, product cards, user photo, try-on ──
// Load order on each page: config.js, content.js, shared.js, auth.js, then the page script.
(function () {
    const CFG = window.FV_CONFIG || {};
    const API_BASE = (CFG.API_BASE || "").replace(/\/+$/, "");
    const API_TIMEOUT_MS = 70000; // free hosting can take ~1 min to wake up
    const RUPEE = "₹";

    // ── Helpers ────────────────────────────────────────────────
    function esc(value) {
        return String(value ?? "").replace(/[&<>"']/g, c => ({
            "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
        }[c]));
    }
    const rupees = n => RUPEE + Math.round(n).toLocaleString("en-IN");
    const discountPct = p => (p.mrp && p.mrp > p.price ? Math.round((1 - p.price / p.mrp) * 100) : 0);
    const productUrl = p => "product.html?id=" + encodeURIComponent(p.product_id);

    async function apiGet(path, params = {}) {
        if (!API_BASE) throw new Error("API_BASE is not set in js/config.js");
        const url = new URL(API_BASE + path);
        Object.entries(params).forEach(([k, v]) => v != null && url.searchParams.set(k, v));
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), API_TIMEOUT_MS);
        try {
            const res = await fetch(url, { signal: controller.signal, headers: { Accept: "application/json" } });
            if (!res.ok) {
                const err = new Error(`API ${res.status} on ${path}`);
                err.status = res.status;
                throw err;
            }
            return await res.json();
        } finally {
            clearTimeout(timer);
        }
    }

    function toast(message) {
        let el = document.getElementById("fvToast");
        if (!el) {
            el = document.createElement("div");
            el.id = "fvToast";
            el.className = "fv-toast";
            el.setAttribute("role", "status");
            document.body.appendChild(el);
        }
        el.textContent = message;
        el.classList.add("show");
        clearTimeout(el._t);
        el._t = setTimeout(() => el.classList.remove("show"), 2600);
    }

    // ── Icons ──────────────────────────────────────────────────
    const HEART = `<svg viewBox="0 0 24 24" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round"
        d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/></svg>`;

    // ── Page chrome (top bar, wishlist drawer, sign-in and Pro boxes) ──
    function injectChrome() {
        if (document.getElementById("fvTopbar")) return;
        document.body.insertAdjacentHTML("afterbegin", `
        <header class="topbar" id="fvTopbar">
            <a class="brand" href="index.html">Fashion<span>Vistar</span></a>
            <div class="topbar-actions">
                <div class="account-bar" id="accountBox"></div>
                <button class="wishlist-fab" type="button" id="wishlistOpen" aria-label="Open wishlist">
                    ${HEART}<span class="wl-label">Wishlist</span>
                    <span class="wl-badge" id="wishlistCount">0</span>
                </button>
            </div>
        </header>
        <div class="drawer-overlay" id="drawerOverlay"></div>
        <aside class="drawer" id="wishlistDrawer" aria-label="Wishlist">
            <div class="drawer-header">
                <h2>My Wishlist</h2>
                <button class="drawer-close" type="button" id="wishlistClose" aria-label="Close">&#x2715;</button>
            </div>
            <div id="wishlistItems"></div>
        </aside>`);

        document.body.insertAdjacentHTML("beforeend", `
        <div class="fv-modal" id="authModal" role="dialog" aria-modal="true" aria-labelledby="authTitle">
            <div class="fv-modal-card">
                <button class="fv-modal-close" type="button" data-close="authModal" aria-label="Close">&#x2715;</button>
                <h2 id="authTitle">Sign in</h2>
                <p class="fv-modal-sub" id="authMessage">Sign in to try outfits on.</p>
                <div id="googleBox">
                    <div id="googleBtn" class="google-btn"></div>
                    <div class="fv-divider"><span>or</span></div>
                </div>
                <form id="authForm" autocomplete="on">
                    <label id="authNameRow" style="display:none">Name
                        <input id="authName" type="text" maxlength="150" autocomplete="name">
                    </label>
                    <label>Email
                        <input id="authEmail" type="email" required autocomplete="email">
                    </label>
                    <label>Password
                        <input id="authPassword" type="password" required minlength="8" maxlength="72" autocomplete="current-password">
                    </label>
                    <p class="fv-error" id="authError" role="alert"></p>
                    <button type="submit" id="authSubmit" class="fv-primary">Sign in</button>
                </form>
                <p class="fv-switch" id="authSwitch"></p>
            </div>
        </div>
        <div class="fv-modal" id="proModal" role="dialog" aria-modal="true" aria-labelledby="proTitle">
            <div class="fv-modal-card">
                <button class="fv-modal-close" type="button" data-close="proModal" aria-label="Close">&#x2715;</button>
                <h2 id="proTitle">Go Pro for unlimited fast try-ons</h2>
                <p class="fv-modal-sub">You have used today's free fast try-ons, and our standard engine is busy right now.
                    Pro gives you unlimited fast try-ons, any time.</p>
                <button id="proBtn" type="button" class="fv-primary">I want Pro</button>
                <p id="proThanks" class="fv-thanks" style="display:none">Thanks! We'll let you know as soon as Pro is ready.
                    Your free fast try-ons reset tomorrow.</p>
            </div>
        </div>`);

        document.getElementById("wishlistOpen").addEventListener("click", openDrawer);
        document.getElementById("wishlistClose").addEventListener("click", closeDrawer);
        document.getElementById("drawerOverlay").addEventListener("click", closeDrawer);
        document.addEventListener("keydown", e => { if (e.key === "Escape") closeDrawer(); });
    }

    function openDrawer() {
        document.getElementById("wishlistDrawer").classList.add("open");
        document.getElementById("drawerOverlay").classList.add("open");
    }
    function closeDrawer() {
        document.getElementById("wishlistDrawer").classList.remove("open");
        document.getElementById("drawerOverlay").classList.remove("open");
    }

    // ── Wishlist (kept in this browser, shared by all pages) ───
    const WL_KEY = "fv_wishlist";
    let wishlist = [];
    try { wishlist = JSON.parse(localStorage.getItem(WL_KEY)) || []; } catch (e) { wishlist = []; }

    const slim = p => ({
        product_id: p.product_id, name: p.name, type: p.type, category: p.category, gender: p.gender,
        brand: p.brand, price: p.price, mrp: p.mrp, image_url: p.image_url,
    });

    const isWished = id => wishlist.some(w => w.product_id === id);

    function toggleWishlist(p) {
        const on = !isWished(p.product_id);
        wishlist = on ? [slim(p), ...wishlist] : wishlist.filter(w => w.product_id !== p.product_id);
        try { localStorage.setItem(WL_KEY, JSON.stringify(wishlist)); } catch (e) { /* storage full: keep in memory */ }
        refreshWishlistUI();
        toast(on ? "Added to wishlist" : "Removed from wishlist");
        return on;
    }

    function refreshWishlistUI() {
        const count = document.getElementById("wishlistCount");
        if (count) count.textContent = wishlist.length;
        document.querySelectorAll("[data-wish-id]").forEach(btn => {
            const on = isWished(btn.dataset.wishId);
            btn.classList.toggle("on", on);
            btn.setAttribute("aria-pressed", on ? "true" : "false");
            const label = btn.querySelector(".wish-label");
            if (label) label.textContent = on ? "Wishlisted" : "Wishlist";
        });
        renderDrawer();
    }

    function renderDrawer() {
        const box = document.getElementById("wishlistItems");
        if (!box) return;
        if (!wishlist.length) {
            box.innerHTML = `<div class="empty-wishlist">${HEART}<p>No items saved yet.<br>Tap the heart on any outfit.</p></div>`;
            return;
        }
        box.innerHTML = wishlist.map(p => `
            <div class="wishlist-item">
                <a href="${esc(productUrl(p))}"><img class="wishlist-item-thumb" src="${esc(p.image_url)}" alt="" referrerpolicy="no-referrer"></a>
                <a class="wishlist-item-info" href="${esc(productUrl(p))}">
                    <p class="wishlist-item-name">${esc(p.name)}</p>
                    <p class="wishlist-item-type">${esc(p.type || p.category || "")}</p>
                    <p class="wishlist-item-price">${rupees(p.price)}${p.mrp > p.price ? `<span class="wishlist-item-orig">${rupees(p.mrp)}</span>` : ""}</p>
                </a>
                <button class="wishlist-remove" type="button" data-remove="${esc(p.product_id)}" aria-label="Remove">&#x2715;</button>
            </div>`).join("");
        box.querySelectorAll("[data-remove]").forEach(btn => btn.addEventListener("click", () => {
            const item = wishlist.find(w => w.product_id === btn.dataset.remove);
            if (item) toggleWishlist(item);
        }));
    }

    function wishButton(p, extraClass = "") {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "wish-btn " + extraClass;
        btn.dataset.wishId = p.product_id;
        btn.setAttribute("aria-label", "Add " + p.name + " to wishlist");
        btn.innerHTML = HEART;
        btn.classList.toggle("on", isWished(p.product_id));
        btn.addEventListener("click", e => {
            e.preventDefault();
            e.stopPropagation();
            toggleWishlist(p);
        });
        return btn;
    }

    // ── Product card (home grid and "Pair it with") ────────────
    function makeCard(p) {
        const card = document.createElement("a");
        card.className = "cloth-card";
        card.href = productUrl(p);
        const pct = discountPct(p);
        card.innerHTML = `
            <div class="cloth-card-img-wrap">
                <img src="${esc(p.image_url)}" alt="${esc(p.name)}" loading="lazy" referrerpolicy="no-referrer">
                ${pct ? `<span class="card-discount-badge">${pct}% OFF</span>` : ""}
                <span class="card-tryon-chip">Try on</span>
            </div>
            <div class="cloth-card-info">
                ${p.brand ? `<span class="card-brand">${esc(p.brand)}</span>` : ""}
                <p class="card-name">${esc(p.name)}</p>
                <div class="card-bottom">
                    <div class="card-pricing">
                        <span class="card-price-sale">${rupees(p.price)}</span>
                        ${pct ? `<span class="card-price-orig">${rupees(p.mrp)}</span>` : ""}
                    </div>
                </div>
            </div>`;
        card.querySelector(".card-bottom").appendChild(wishButton(p, "card-wish"));
        return card;
    }

    // ── The customer's photo (chosen on any page, used on product pages) ──
    const PHOTO_KEY = "fv_user_photo";

    // Shrink to at most 1280 px so it fits in browser storage and uploads fast.
    function shrinkImage(file, maxSide = 1280) {
        return new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onerror = () => reject(new Error("Could not read the photo."));
            reader.onload = () => {
                const img = new Image();
                img.onerror = () => reject(new Error("Please choose a JPG, PNG or WEBP photo."));
                img.onload = () => {
                    const scale = Math.min(1, maxSide / Math.max(img.width, img.height));
                    const canvas = document.createElement("canvas");
                    canvas.width = Math.round(img.width * scale);
                    canvas.height = Math.round(img.height * scale);
                    canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
                    resolve(canvas.toDataURL("image/jpeg", 0.9));
                };
                img.src = reader.result;
            };
            reader.readAsDataURL(file);
        });
    }

    async function savePhoto(file) {
        const dataUrl = await shrinkImage(file);
        try { localStorage.setItem(PHOTO_KEY, dataUrl); } catch (e) { sessionPhoto = dataUrl; }
        sessionPhoto = dataUrl;
        return dataUrl;
    }
    let sessionPhoto = null;
    function getPhoto() {
        try { return localStorage.getItem(PHOTO_KEY) || sessionPhoto; } catch (e) { return sessionPhoto; }
    }
    function clearPhoto() {
        sessionPhoto = null;
        try { localStorage.removeItem(PHOTO_KEY); } catch (e) { /* ignore */ }
    }
    async function photoBlob() {
        const dataUrl = getPhoto();
        if (!dataUrl) return null;
        return (await fetch(dataUrl)).blob();
    }

    // ── Default try-on models (one per gender) ─────────────────
    let modelsPromise = null;
    function loadModels() {
        if (!modelsPromise) {
            modelsPromise = apiGet("/tryon-models").then(body => {
                const models = {};
                for (const m of body.data) if (!models[m.gender] || m.is_default) models[m.gender] = m;
                return models;
            }).catch(err => { modelsPromise = null; throw err; });
        }
        return modelsPromise;
    }

    // ── Try-on ─────────────────────────────────────────────────
    const ERROR_MESSAGES = {
        NO_IMAGE: "Please upload a photo first.",
        INVALID_IMAGE: "Please upload a JPG, PNG or WEBP photo.",
        MODEL_NOT_FOUND: "The default model photo could not be loaded. Please upload your own photo.",
        NO_PRODUCT: "Please select an outfit first.",
        PRODUCT_NOT_FOUND: "This outfit is no longer available.",
        CATALOG_UNAVAILABLE: "Our catalog is waking up. Please try again in a minute.",
        CLOTH_IMAGE_FAILED: "The outfit photo could not be loaded. Please try another outfit.",
        BACKEND_FAILED: "The try-on server is not responding. Please try again in a minute.",
        BACKEND_OFFLINE: "The try-on server is offline right now. Please try again later.",
        BACKEND_OUTDATED: "The try-on server needs an update. Please try again later.",
        GENERATION_FAILED: "The try-on could not be generated. Please try again.",
        BAD_IMAGE_URL: "The outfit photo link is not valid. Please try another outfit.",
        IMAGE_HOST_NOT_ALLOWED: "The outfit photo could not be loaded. Please try another outfit.",
        IMAGE_HOST_NOT_FOUND: "The outfit photo could not be loaded. Please try another outfit.",
        IMAGE_TOO_LARGE: "The photo is too large. Please use a smaller one.",
        INPUT_DOWNLOAD_FAILED: "The outfit photo could not be loaded. Please try another outfit.",
        IMAGE_DOWNLOAD_FAILED: "The result was generated but could not be downloaded. Please try again.",
        NOT_AN_IMAGE: "The try-on server returned an invalid image. Please try again.",
        SIGNIN_REQUIRED: "Please sign in to try outfits on.",
    };

    // Returns { image_url } on success, { cancelled: true } or { pro: true } when there is
    // nothing to show; throws an Error with a customer-friendly message otherwise.
    async function runTryOn({ product, modelId }) {
        const auth = window.FVAuth;
        const requireSignIn = CFG.REQUIRE_SIGNIN_FOR_TRYON !== false;
        if (requireSignIn && auth && !(await auth.requireSignIn("Sign in to try outfits on. It's free."))) {
            return { cancelled: true };
        }

        const form = new FormData();
        const blob = await photoBlob();
        if (blob) form.append("image", blob, "photo.jpg");
        else if (modelId) form.append("model_id", modelId);
        else throw new Error(ERROR_MESSAGES.NO_IMAGE);
        form.append("product_id", product.product_id);
        form.append("gender", product.gender === "women" ? "female" : "male");
        const token = auth ? await auth.getToken() : null;
        if (token) form.append("access_token", token);

        const response = await fetch("upload.php", { method: "POST", body: form });
        const text = await response.text();
        let result;
        try { result = JSON.parse(text); } catch (e) {
            console.error("upload.php returned non-JSON:", text);
            throw new Error("Unexpected server response. Please try again.");
        }
        if (auth && result.fast_remaining != null) auth.refreshQuota();
        if (result.error === "PRO_REQUIRED") {
            if (auth) auth.showPro();
            return { pro: true };
        }
        if (result.error === "SIGNIN_REQUIRED" && auth) {
            await auth.signOut();
            auth.requireSignIn("Your session ended. Please sign in again.");
            return { cancelled: true };
        }
        if (!result.success || !result.image_url) {
            throw new Error(ERROR_MESSAGES[result.error] || result.error || "Generation failed.");
        }
        await new Promise((resolve, reject) => {
            const img = new Image();
            img.onload = resolve;
            img.onerror = () => reject(new Error("Could not load the generated image."));
            img.src = result.image_url;
        });
        return result;
    }

    injectChrome();
    document.addEventListener("DOMContentLoaded", refreshWishlistUI);
    if (document.readyState !== "loading") refreshWishlistUI();

    window.FV = {
        API_BASE, apiGet, esc, rupees, discountPct, productUrl, toast,
        makeCard, wishButton, toggleWishlist, isWished, refreshWishlistUI, openDrawer, closeDrawer,
        savePhoto, getPhoto, clearPhoto, loadModels, runTryOn, ERROR_MESSAGES,
    };
})();
