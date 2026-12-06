// ── Product page (product.html?id=...) ────────────────────────
// Shows one product from the API, the try-on box, offers, details,
// returns and "Pair it with". The try-on result is shown here.

const $ = id => document.getElementById(id);
const params = new URLSearchParams(location.search);
const productId = params.get("id") || "";
const CONTENT = window.FV_CONTENT || {};

let product = null;
let model = null;
let selectedSize = null;
let appliedOffer = null;

// ── Load ──────────────────────────────────────────────────────
async function load() {
    if (!/^[A-Za-z0-9_-]{1,64}$/.test(productId)) return showError("This outfit link is not valid.");
    try {
        product = await FV.apiGet("/products/" + encodeURIComponent(productId));
    } catch (e) {
        console.error(e);
        return showError(e.status === 404
            ? "This outfit is no longer available."
            : "We couldn't load this outfit. Please try again in a minute.", e.status !== 404);
    }
    render();
    loadModel();
    loadPairs();
}

function showError(message, retry) {
    $("pdpLoading").hidden = true;
    const box = $("pdpError");
    box.hidden = false;
    box.innerHTML = `${FV.esc(message)} ${retry ? '<button type="button" class="grid-retry">Try again</button>' : ""}
        <a class="link-btn" href="index.html">Back to all outfits</a>`;
    const btn = box.querySelector(".grid-retry");
    if (btn) btn.addEventListener("click", () => location.reload());
    $("crumbName").textContent = "Not found";
}

// ── Render ────────────────────────────────────────────────────
function render() {
    const p = product;
    document.title = `${p.name} | FashionVistar`;
    $("pdpLoading").hidden = true;
    $("pdp").hidden = false;

    const section = p.gender === "women" ? "Women" : "Men";
    $("crumbSection").textContent = section;
    $("crumbSection").addEventListener("click", () => localStorage.setItem("fv_section", p.gender));
    $("crumbName").textContent = p.name;

    $("pdpBrand").textContent = p.brand || "";
    $("pdpTitle").textContent = p.name;

    if (p.rating) {
        const r = $("pdpRating");
        r.hidden = false;
        r.innerHTML = `<span class="star-chip">${Number(p.rating).toFixed(1)} &#9733;</span>
            ${p.rating_count ? `<span>${p.rating_count.toLocaleString("en-IN")} ratings</span>` : ""}`;
    }

    $("priceNow").textContent = FV.rupees(p.price);
    const pct = FV.discountPct(p);
    if (pct) {
        $("priceMrp").textContent = "MRP " + FV.rupees(p.mrp);
        $("priceOff").textContent = `(${pct}% OFF)`;
    }

    // Sizes
    if (p.sizes && p.sizes.length) {
        $("sizeBlock").hidden = false;
        const list = $("sizeList");
        p.sizes.forEach(size => {
            const b = document.createElement("button");
            b.type = "button";
            b.className = "size-chip";
            b.textContent = size;
            b.setAttribute("role", "radio");
            b.setAttribute("aria-checked", "false");
            b.addEventListener("click", () => {
                selectedSize = size;
                list.querySelectorAll(".size-chip").forEach(c => {
                    c.classList.toggle("on", c === b);
                    c.setAttribute("aria-checked", c === b ? "true" : "false");
                });
            });
            list.appendChild(b);
        });
    }

    // Buy / wishlist / share
    if (p.affiliate_redirect_url) {
        const buy = $("buyBtn");
        buy.hidden = false;
        buy.href = /^https?:/.test(p.affiliate_redirect_url) ? p.affiliate_redirect_url : FV.API_BASE + p.affiliate_redirect_url;
    }
    const wish = $("wishBtn");
    wish.dataset.wishId = p.product_id;
    wish.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round"
        d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/></svg>
        <span class="wish-label">Wishlist</span>`;
    wish.addEventListener("click", () => FV.toggleWishlist(p));
    $("shareBtn").addEventListener("click", share);
    FV.refreshWishlistUI();

    renderGallery();
    renderOffers();
    renderDetails();
    renderReturns();

    $("garmentThumb").src = p.image_url || "";
    $("garmentThumb").alt = p.name;
}

function renderGallery() {
    const images = (product.images && product.images.length) ? product.images : [product.image_url].filter(Boolean);
    const main = $("mainImage");
    main.src = images[0] || "";
    main.alt = product.name;
    const thumbs = $("thumbs");
    thumbs.innerHTML = "";
    if (images.length < 2) return;
    images.forEach((src, i) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "thumb" + (i === 0 ? " on" : "");
        b.innerHTML = `<img src="${FV.esc(src)}" alt="" referrerpolicy="no-referrer">`;
        b.addEventListener("click", () => {
            main.src = src;
            thumbs.querySelectorAll(".thumb").forEach(t => t.classList.toggle("on", t === b));
        });
        thumbs.appendChild(b);
    });
}

// ── Offers ────────────────────────────────────────────────────
function offerSaving(offer, price) {
    if (price < (offer.minOrder || 0)) return 0;
    let off = offer.percent ? price * offer.percent / 100 : (offer.flat || 0);
    if (offer.maxOff) off = Math.min(off, offer.maxOff);
    return Math.max(0, Math.min(Math.round(off), price));
}

function renderOffers() {
    const offers = CONTENT.offers || [];
    const list = $("offerList");
    list.innerHTML = "";
    if (!offers.length) { list.closest(".pdp-card").hidden = true; return; }

    const best = offers.reduce((a, o) => (offerSaving(o, product.price) > offerSaving(a, product.price) ? o : a), offers[0]);
    if (!appliedOffer && offerSaving(best, product.price) > 0) appliedOffer = best;

    offers.forEach(o => {
        const saving = offerSaving(o, product.price);
        const li = document.createElement("li");
        li.className = "offer" + (appliedOffer === o ? " applied" : "") + (saving ? "" : " unavailable");
        li.innerHTML = `
            <div class="offer-text">
                <p class="offer-title">${FV.esc(o.title)}</p>
                <p class="offer-meta">Code <span class="offer-code">${FV.esc(o.code)}</span>
                ${saving ? ` &middot; You save ${FV.rupees(saving)}` : o.minOrder ? ` &middot; On orders above ${FV.rupees(o.minOrder)}` : ""}</p>
            </div>
            <button type="button" class="offer-apply" ${saving ? "" : "disabled"}>${appliedOffer === o ? "Applied" : "Apply"}</button>`;
        li.querySelector(".offer-apply").addEventListener("click", () => {
            appliedOffer = appliedOffer === o ? null : o;
            if (appliedOffer && navigator.clipboard) navigator.clipboard.writeText(o.code).catch(() => {});
            if (appliedOffer) FV.toast(`${o.code} applied. Code copied for checkout.`);
            renderOffers();
        });
        list.appendChild(li);
    });

    const saving = appliedOffer ? offerSaving(appliedOffer, product.price) : 0;
    $("bestPrice").innerHTML = saving
        ? `Best price <strong>${FV.rupees(product.price - saving)}</strong> with code <strong>${FV.esc(appliedOffer.code)}</strong>`
        : "Apply an offer to see your best price.";
}

// ── Details and returns ───────────────────────────────────────
function renderDetails() {
    const d = product.details || {};
    if (d.description) { $("pdpDesc").hidden = false; $("pdpDesc").textContent = d.description; }
    const rows = [
        ["Size", product.sizes && product.sizes.length ? product.sizes.join(", ") : null],
        ["Fit", d.fit],
        ["Fabric", d.fabric],
        ["Pattern", d.pattern],
        ["Sustainable", d.sustainable],
        ["Material & care", d.material_care],
        ["Type", product.type || product.category],
    ].filter(([, v]) => v);
    $("specList").innerHTML = rows.length
        ? rows.map(([k, v]) => `<div class="spec"><dt>${FV.esc(k)}</dt><dd>${FV.esc(v)}</dd></div>`).join("")
        : `<p class="muted">More details coming soon.</p>`;
}

function renderReturns() {
    const r = CONTENT.returns;
    if (!r) { $("returnsTitle").closest(".pdp-card").hidden = true; return; }
    $("returnsTitle").textContent = r.title;
    $("returnsList").innerHTML = (r.points || []).map(t => `<li>${FV.esc(t)}</li>`).join("");
}

// ── Share ─────────────────────────────────────────────────────
async function share() {
    const data = { title: product.name, text: `Check out ${product.name} on FashionVistar`, url: location.href };
    if (navigator.share) {
        try { await navigator.share(data); return; } catch (e) { if (e.name === "AbortError") return; }
    }
    try {
        await navigator.clipboard.writeText(location.href);
        FV.toast("Link copied");
    } catch (e) {
        prompt("Copy this link:", location.href);
    }
}

// ── Pair it with ──────────────────────────────────────────────
async function loadPairs() {
    try {
        const body = await FV.apiGet("/products", { gender: product.gender, has_image: "true", sort: "featured", limit: 40 });
        const others = body.data.filter(p => p.product_id !== product.product_id);
        const different = others.filter(p => p.category_slug !== product.category_slug);
        const picks = [...different, ...others.filter(p => !different.includes(p))].slice(0, 8);
        if (!picks.length) return;
        const row = $("pairRow");
        picks.forEach(p => row.appendChild(FV.makeCard(p)));
        $("pairSection").hidden = false;
        FV.refreshWishlistUI();
    } catch (e) {
        console.error("Could not load pair-with items:", e);
    }
}

// ── Try-on box ────────────────────────────────────────────────
async function loadModel() {
    try { model = (await FV.loadModels())[product.gender]; } catch (e) { console.error(e); }
    showPerson();
}

function showPerson() {
    const own = FV.getPhoto();
    $("personImage").src = own || (model ? model.image_url : "");
    $("personCaption").textContent = own ? "Your photo" : "Our model";
    $("changePhotoBtn").textContent = own ? "Change photo" : "Upload your photo";
    $("useModelBtn").hidden = !own;
    document.querySelector(".tryon-sub [aria-hidden]").hidden = !own;
}

function setView(view) {
    document.querySelectorAll(".tryon-tab").forEach(t => t.classList.toggle("active", t.dataset.view === view));
    document.querySelector('[data-panel="tryon"]').hidden = view !== "tryon";
    document.querySelector('[data-panel="product"]').hidden = view !== "product";
}
document.querySelectorAll(".tryon-tab").forEach(t => t.addEventListener("click", () => setView(t.dataset.view)));

$("changePhotoBtn").addEventListener("click", () => $("photoInput").click());
$("useModelBtn").addEventListener("click", () => { FV.clearPhoto(); showPerson(); clearResult(); });
$("photoInput").addEventListener("change", async function () {
    const file = this.files[0];
    this.value = "";
    if (!file) return;
    try {
        await FV.savePhoto(file);
        showPerson();
        clearResult();
        FV.toast("Photo saved");
    } catch (e) { alert(e.message); }
});

function clearResult() {
    $("resultBox").hidden = true;
    document.querySelector(".tryon-pair").hidden = false;
    $("downloadBtn").hidden = true;
    $("tryonBtn").lastChild.textContent = " Generate my try-on";
}

let loadingTimers = [];
function setLoading(on) {
    $("tryonLoading").hidden = !on;
    $("tryonBtn").disabled = on;
    loadingTimers.forEach(clearInterval);
    loadingTimers = [];
    if (!on) return;
    const messages = ["Preparing your look...", "Matching the outfit to you...", "Adjusting fit and fabric...",
                      "Rendering your look...", "Almost ready..."];
    let i = 0, progress = 0;
    $("tryonStatus").textContent = messages[0];
    $("tryonProgress").style.width = "0%";
    loadingTimers.push(setInterval(() => { i = Math.min(i + 1, messages.length - 1); $("tryonStatus").textContent = messages[i]; }, 9000));
    loadingTimers.push(setInterval(() => { progress = Math.min(progress + 1, 95); $("tryonProgress").style.width = progress + "%"; }, 700));
}

$("tryonBtn").addEventListener("click", async () => {
    if (!product) return;
    setView("tryon");
    setLoading(true);
    try {
        const result = await FV.runTryOn({ product, modelId: model && model.id });
        if (!result.image_url) return;
        $("resultImage").src = result.image_url;
        $("resultBox").hidden = false;
        document.querySelector(".tryon-pair").hidden = true;
        const dl = $("downloadBtn");
        dl.hidden = false;
        dl.onclick = () => {
            const a = document.createElement("a");
            a.href = result.image_url;
            a.download = `fashionvistar-${product.product_id}.jpg`;
            a.click();
        };
        $("tryonBtn").lastChild.textContent = " Generate again";
        $("resultBox").scrollIntoView({ behavior: "smooth", block: "center" });
    } catch (e) {
        console.error(e);
        alert(e.message || "Error generating image.");
    } finally {
        setLoading(false);
    }
});

load();
