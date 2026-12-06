

// ── Catalog (loaded from the FashionVistar API) ──────────────
// Every product and model image on this page comes from the API, which
// reads it from the database. Nothing is hardcoded here.
const API_BASE = (window.FV_CONFIG && window.FV_CONFIG.API_BASE || "").replace(/\/+$/, "");
const API_TIMEOUT_MS = 70000; // free hosting can take ~1 min to wake up

const catalog = { men: [], women: [] };   // products by section
const models  = { men: null, women: null }; // default try-on model per section

// ── State ────────────────────────────────────────────────────
let selectedProduct = null;
let isWomen         = false;
let wishlist        = [];

// ── DOM Refs ─────────────────────────────────────────────────
const photoInput   = document.getElementById("photoInput");
const previewBox   = document.querySelector(".preview-box");
const userImage    = document.getElementById("userImage");
const generateBtn  = document.getElementById("generateBtn");
const loaderBox    = document.getElementById("loaderBox");
const slides       = document.querySelectorAll(".slide");
const statusText   = document.getElementById("statusText");
const progressFill = document.getElementById("progressFill");

const currentSection = () => (isWomen ? "women" : "men");
const gridFor = section =>
    document.querySelector(`#${section === "women" ? "womenGrid" : "menGrid"} .shirts-grid`);

// Product names come from the database: never put them in HTML unescaped.
function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, c => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
}

// "\u20B9" is the rupee sign. Written as an escape so it shows correctly even if
// the server sends this file without a UTF-8 charset.
const rupees = n => "\u20B9" + Math.round(n).toLocaleString("en-IN");

async function apiGet(path, params = {}) {
    if (!API_BASE) throw new Error("API_BASE is not set in js/config.js");
    const url = new URL(API_BASE + path);
    Object.entries(params).forEach(([k, v]) => v != null && url.searchParams.set(k, v));

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), API_TIMEOUT_MS);
    try {
        const res = await fetch(url, { signal: controller.signal, headers: { Accept: "application/json" } });
        if (!res.ok) throw new Error(`API ${res.status} on ${path}`);
        return await res.json();
    } finally {
        clearTimeout(timer);
    }
}

// Fetch every product of a section (men / women) that has a photo,
// following pagination.
async function fetchSection(section) {
    const products = [];
    for (let page = 1; page <= 20; page++) {
        const body = await apiGet("/products", {
            gender: section, has_image: "true", sort: "featured", limit: 100, page,
        });
        products.push(...body.data);
        if (!body.pagination.has_more) break;
    }
    return products;
}

function showGridMessage(section, html) {
    gridFor(section).innerHTML = `<div class="grid-message">${html}</div>`;
}

async function loadCatalog() {
    ["men", "women"].forEach(s => showGridMessage(s, `<span class="grid-spinner"></span> Loading outfits...`));

    const results = await Promise.allSettled([
        fetchSection("men"),
        fetchSection("women"),
        apiGet("/tryon-models"),
    ]);
    const [men, women, modelList] = results;

    if (modelList.status === "fulfilled") {
        for (const m of modelList.value.data) {
            if (!models[m.gender] || m.is_default) models[m.gender] = m;
        }
        if (!photoInput.files[0]) showDefaultModel();
    } else {
        console.error("Could not load try-on models:", modelList.reason);
    }

    [["men", men], ["women", women]].forEach(([section, result]) => {
        if (result.status === "fulfilled") {
            catalog[section] = result.value;
            renderGrid(section);
        } else {
            console.error(`Could not load ${section} catalog:`, result.reason);
            showGridMessage(section,
                `Couldn't load outfits right now. <button type="button" class="grid-retry">Try again</button>`);
            gridFor(section).querySelector(".grid-retry").addEventListener("click", loadCatalog);
        }
    });
}

function renderGrid(section) {
    const grid = gridFor(section);
    grid.innerHTML = "";
    if (!catalog[section].length) {
        showGridMessage(section, "No outfits available yet.");
        return;
    }
    catalog[section].forEach(p => grid.appendChild(makeCard(p)));
}

function showDefaultModel() {
    const model = models[currentSection()];
    if (model) userImage.src = model.image_url;
}

function makeCard(p) {
    const hasDiscount = p.mrp && p.mrp > p.price;
    const discPct = hasDiscount ? Math.round((1 - p.price / p.mrp) * 100) : 0;
    const id = esc(p.product_id);

    const card = document.createElement("div");
    card.className  = "cloth-card";
    card.dataset.id = p.product_id;

    card.innerHTML = `
        <div class="cloth-card-img-wrap">
            <img src="${esc(p.image_url)}" alt="${esc(p.name)}" loading="lazy" referrerpolicy="no-referrer">
            ${discPct ? `<span class="card-discount-badge" style="display:block">${discPct}% OFF</span>` : ""}
            <button class="card-heart-btn${wishlist.some(w => w.product_id === p.product_id) ? " hearted" : ""}"
                    data-id="${id}" title="Add to wishlist">
                <svg viewBox="0 0 24 24">
                    <path stroke-linecap="round" stroke-linejoin="round"
                        d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06
                        a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78
                        1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/>
                </svg>
            </button>
        </div>
        <div class="cloth-card-info">
            <span class="card-type">${esc(p.type || p.category || "")}</span>
            <p class="card-name">${esc(p.name)}</p>
            <div class="card-pricing">
                <span class="card-price-sale">${rupees(p.price)}</span>
                ${hasDiscount ? `<span class="card-price-orig">${rupees(p.mrp)}</span>` : ""}
            </div>
        </div>
        <div class="card-selected-mark">
            <svg viewBox="0 0 24 24"><polyline points="20 6 9 17 4 12"/></svg>
        </div>`;

    card.querySelector(".card-heart-btn").addEventListener("click", e => {
        e.stopPropagation();
        cardToggleWishlist(p.product_id);
    });
    card.addEventListener("click", () => selectShirt(card, p));
    return card;
}

// ── Gender Toggle ─────────────────────────────────────────────
function toggleGender() {
    isWomen = !isWomen;
    const slider    = document.getElementById("toggleSlider");
    const textMan   = document.getElementById("textMan");
    const textWomen = document.getElementById("textWomen");

    if (isWomen) {
        slider.style.transform = "translateX(125px)";
        textWomen.classList.add("active"); textMan.classList.remove("active");
        document.getElementById("menGrid").style.display   = "none";
        document.getElementById("womenGrid").style.display = "block";
    } else {
        slider.style.transform = "translateX(0px)";
        textMan.classList.add("active"); textWomen.classList.remove("active");
        document.getElementById("menGrid").style.display   = "block";
        document.getElementById("womenGrid").style.display = "none";
    }
    // Switching section goes back to that section's default model.
    photoInput.value = "";
    showDefaultModel();

    selectedProduct = null;
    generateBtn.style.display = "none";
    document.querySelectorAll(".cloth-card").forEach(c => c.classList.remove("selected"));
}

// ── Select Shirt (click card) ─────────────────────────────────
function selectShirt(card, product) {
    document.querySelectorAll(".cloth-card").forEach(c => c.classList.remove("selected"));
    card.classList.add("selected");
    selectedProduct = product;
    generateBtn.style.display = "block";
}

// ── Wishlist (heart on card) ──────────────────────────────────
function findProduct(id) {
    return [...catalog.men, ...catalog.women].find(p => p.product_id === id);
}

function cardToggleWishlist(id) {
    const product = findProduct(id);
    if (!product) return;

    const idx = wishlist.findIndex(w => w.product_id === id);
    if (idx > -1) {
        wishlist.splice(idx, 1);
    } else {
        wishlist.push(product);
    }
    syncHearts(id);
    document.getElementById("wishlistCount").textContent = wishlist.length;
    renderWishlistDrawer();
}

function syncHearts(id) {
    const on = wishlist.some(w => w.product_id === id);
    document.querySelectorAll(".card-heart-btn").forEach(btn => {
        if (btn.dataset.id === id) btn.classList.toggle("hearted", on);
    });
}

function renderWishlistDrawer() {
    const container = document.getElementById("wishlistItems");
    if (!wishlist.length) {
        container.innerHTML = `
            <div class="empty-wishlist">
                <svg viewBox="0 0 24 24" stroke-width="1.5">
                    <path stroke-linecap="round" stroke-linejoin="round"
                        d="M21 8.25c0-2.485-2.099-4.5-4.688-4.5-1.935 0-3.597 1.126-4.312
                        2.733-.715-1.607-2.377-2.733-4.313-2.733C5.1 3.75 3 5.765 3 8.25c0
                        7.22 9 12 9 12s9-4.78 9-12Z"/>
                </svg>
                <p>No items saved yet.<br>Tap the heart on any outfit!</p>
            </div>`;
        return;
    }
    container.innerHTML = wishlist.map(p => {
        const origHTML = p.mrp && p.mrp > p.price
            ? `<span class="wishlist-item-orig">${rupees(p.mrp)}</span>`
            : "";
        return `
            <div class="wishlist-item">
                <img class="wishlist-item-thumb" src="${esc(p.image_url)}" alt="${esc(p.name)}"
                     referrerpolicy="no-referrer">
                <div class="wishlist-item-info">
                    <p class="wishlist-item-name">${esc(p.name)}</p>
                    <p class="wishlist-item-type">${esc(p.type || p.category || "")}</p>
                    <p class="wishlist-item-price">${rupees(p.price)}${origHTML}</p>
                </div>
                <button class="wishlist-remove" data-id="${esc(p.product_id)}" title="Remove">&#x2715;</button>
            </div>`;
    }).join("");
    container.querySelectorAll(".wishlist-remove").forEach(btn =>
        btn.addEventListener("click", () => removeFromWishlist(btn.dataset.id)));
}

function removeFromWishlist(id) {
    wishlist = wishlist.filter(w => w.product_id !== id);
    document.getElementById("wishlistCount").textContent = wishlist.length;
    renderWishlistDrawer();
    syncHearts(id);
}

function openDrawer() {
    document.getElementById("wishlistDrawer").classList.add("open");
    document.getElementById("drawerOverlay").classList.add("open");
}
function closeDrawer() {
    document.getElementById("wishlistDrawer").classList.remove("open");
    document.getElementById("drawerOverlay").classList.remove("open");
}

// ── Photo Upload Preview ──────────────────────────────────────
previewBox.addEventListener("click", () => photoInput.click());
photoInput.addEventListener("change", function () {
    const file = this.files[0];
    if (file) {
        const reader = new FileReader();
        reader.onload = e => userImage.src = e.target.result;
        reader.readAsDataURL(file);
    }
});

// ── Loader ────────────────────────────────────────────────────
let currentSlide = 0, progressValue = 0;
let slideTimer, progressTimer, statusTimer;

function showLoader() {
    loaderBox.style.display = "flex";
    startSlides(); startProgress(); startStatus();
}
function hideLoader() {
    loaderBox.style.display = "none";
    clearInterval(slideTimer); clearInterval(progressTimer); clearInterval(statusTimer);
    progressValue = 0; progressFill.style.width = "0%";
}
function startSlides() {
    slideTimer = setInterval(() => {
        slides[currentSlide].classList.remove("active");
        currentSlide = (currentSlide + 1) % slides.length;
        slides[currentSlide].classList.add("active");
    }, 11000);
}
function startProgress() {
    progressTimer = setInterval(() => {
        progressValue++;
        progressFill.style.width = progressValue + "%";
    }, 900);
}
function startStatus() {
    const messages = [
        "Preparing your outfit...", "Fitting analysis...",
        "Adjusting clothing...",   "Rendering look...",
        "Optimizing output...",    "Almost Ready..."
    ];
    let i = 0;
    statusTimer = setInterval(() => {
        statusText.innerText = messages[i];
        i = (i + 1) % messages.length;
    }, 15000);
}

// ── Generate Try-On ───────────────────────────────────────────
const ERROR_MESSAGES = {
    NO_IMAGE: "Please upload a photo first.",
    INVALID_IMAGE: "Please upload a JPG, PNG or WEBP photo.",
    MODEL_NOT_FOUND: "The default model photo could not be loaded. Please upload your own photo.",
    NO_PRODUCT: "Please select an outfit first.",
    PRODUCT_NOT_FOUND: "This outfit is no longer available.",
    PRODUCT_NOT_TRYON: "This outfit can't be tried on yet.",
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

async function generateTryOn() {
    const file = photoInput.files[0];

    if (!selectedProduct) {
        alert(ERROR_MESSAGES.NO_PRODUCT);
        return;
    }
    const model = models[currentSection()];
    if (!file && !model) {
        alert(ERROR_MESSAGES.NO_IMAGE);
        return;
    }
    const requireSignIn = !window.FV_CONFIG || window.FV_CONFIG.REQUIRE_SIGNIN_FOR_TRYON !== false;
    if (requireSignIn && window.FVAuth && !(await FVAuth.requireSignIn("Sign in to try outfits on. It's free."))) {
        return;
    }

    generateBtn.innerText = "Generating...";
    generateBtn.disabled = true;
    showLoader();

    const form = new FormData();
    if (file) {
        form.append("image", file);
    } else {
        // upload.php looks the model up in the API by id
        form.append("model_id", model.id);
    }
    form.append("product_id", selectedProduct.product_id);
    form.append("gender", isWomen ? "female" : "male");
    const token = window.FVAuth ? await FVAuth.getToken() : null;
    if (token) form.append("access_token", token);

    try {
        const response = await fetch("upload.php", { method: "POST", body: form });
        const text = await response.text();

        let result;
        try {
            result = JSON.parse(text);
        } catch (e) {
            console.error("upload.php returned non-JSON:", text);
            throw new Error("Unexpected server response.");
        }

        if (window.FVAuth && result.fast_remaining != null) FVAuth.refreshQuota();
        if (result.error === "PRO_REQUIRED") {
            if (window.FVAuth) FVAuth.showPro();
            return;
        }
        if (result.error === "SIGNIN_REQUIRED" && window.FVAuth) {
            await FVAuth.signOut();
            FVAuth.requireSignIn("Your session ended. Please sign in again.");
            return;
        }
        if (!result.success || !result.image_url) {
            throw new Error(ERROR_MESSAGES[result.error] || result.error || "Generation failed.");
        }

        // Wait for the saved image to load before swapping it in
        await new Promise((resolve, reject) => {
            const img = new Image();
            img.onload = resolve;
            img.onerror = () => reject(new Error("Could not load the generated image."));
            img.src = result.image_url;
        });
        userImage.src = result.image_url;

    } catch (error) {
        console.error(error);
        alert(error.message || "Error generating image.");
    } finally {
        hideLoader();
        generateBtn.innerText = "Generate Virtual Try-On";
        generateBtn.disabled = false;
    }
}


// ── Init ──────────────────────────────────────────────────────
renderWishlistDrawer();
loadCatalog();
