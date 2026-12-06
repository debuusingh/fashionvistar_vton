// ── Home page: outfit grids and the customer's photo ──────────
// Every product and model photo comes from the API (the database).
// Clicking an outfit opens its product page (product.html), where the try-on happens.

const catalog = { men: [], women: [] };
let models = {};
let isWomen = localStorage.getItem("fv_section") === "women";

const photoInput  = document.getElementById("photoInput");
const previewBox  = document.getElementById("previewBox");
const userImage   = document.getElementById("userImage");
const photoStatus = document.getElementById("photoStatus");
const useModelBtn = document.getElementById("useModelBtn");

const currentSection = () => (isWomen ? "women" : "men");
const gridFor = section =>
    document.querySelector(`#${section === "women" ? "womenGrid" : "menGrid"} .shirts-grid`);

// Fetch every product of a section (men / women) that has a photo.
async function fetchSection(section) {
    const products = [];
    for (let page = 1; page <= 20; page++) {
        const body = await FV.apiGet("/products", {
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

    const [men, women, modelList] = await Promise.allSettled([
        fetchSection("men"), fetchSection("women"), FV.loadModels(),
    ]);

    if (modelList.status === "fulfilled") {
        models = modelList.value;
        showPhoto();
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
        showGridMessage(section, "New outfits are coming soon.");
        return;
    }
    catalog[section].forEach(p => grid.appendChild(FV.makeCard(p)));
}

// ── Men / Women ───────────────────────────────────────────────
function applySection() {
    document.getElementById("toggleSlider").style.transform = isWomen ? "translateX(125px)" : "translateX(0px)";
    document.getElementById("textWomen").classList.toggle("active", isWomen);
    document.getElementById("textMan").classList.toggle("active", !isWomen);
    document.getElementById("menGrid").style.display   = isWomen ? "none" : "block";
    document.getElementById("womenGrid").style.display = isWomen ? "block" : "none";
    showPhoto();
}

function toggleGender() {
    isWomen = !isWomen;
    localStorage.setItem("fv_section", currentSection());
    applySection();
}

// ── Customer photo ────────────────────────────────────────────
function showPhoto() {
    const own = FV.getPhoto();
    if (own) {
        userImage.src = own;
        photoStatus.textContent = "Your photo is ready. Open any outfit and tap Try it on.";
        useModelBtn.hidden = false;
    } else {
        const model = models[currentSection()];
        if (model) userImage.src = model.image_url;
        photoStatus.textContent = "Showing our model. Upload your own photo for a real look.";
        useModelBtn.hidden = true;
    }
}

function pickPhoto() { photoInput.click(); }
previewBox.addEventListener("click", pickPhoto);
previewBox.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pickPhoto(); } });
document.getElementById("uploadBtn").addEventListener("click", pickPhoto);
useModelBtn.addEventListener("click", () => { FV.clearPhoto(); showPhoto(); FV.toast("Using our model photo"); });

photoInput.addEventListener("change", async function () {
    const file = this.files[0];
    this.value = "";
    if (!file) return;
    try {
        await FV.savePhoto(file);
        showPhoto();
        FV.toast("Photo saved. Pick an outfit to try it on.");
    } catch (e) {
        alert(e.message);
    }
});

// ── Init ──────────────────────────────────────────────────────
applySection();
loadCatalog();
