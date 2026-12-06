// ── Customer sign-in (email + Google) and the Pro prompt ──────
// Talks to the FashionVistar API: /auth/signup, /auth/login, /auth/google,
// /auth/refresh, /auth/logout, /users/me, /tryon/quota, /pro/interest.
// Tokens are kept in localStorage so customers stay signed in.
(function () {
    const CFG = window.FV_CONFIG || {};
    const BASE = (CFG.API_BASE || "").replace(/\/+$/, "");
    const KEY = "fv_auth";

    let state = load();          // { access_token, refresh_token, user }
    let pending = null;          // resolve() of a requireSignIn() waiting for the modal
    let mode = "login";          // or "signup"

    function load() {
        try { return JSON.parse(localStorage.getItem(KEY)) || null; } catch (e) { return null; }
    }
    function save(s) {
        state = s;
        if (s) localStorage.setItem(KEY, JSON.stringify(s)); else localStorage.removeItem(KEY);
        renderAccount();
    }

    async function call(path, { method = "GET", body, token } = {}) {
        const headers = { Accept: "application/json" };
        if (body) headers["Content-Type"] = "application/json";
        if (token) headers.Authorization = "Bearer " + token;
        const res = await fetch(BASE + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
        let data = null;
        try { data = await res.json(); } catch (e) { /* empty body */ }
        if (!res.ok) {
            const msg = data && (typeof data.detail === "string" ? data.detail
                : Array.isArray(data.detail) ? "Please check the details you entered." : data.error);
            const err = new Error(msg || "Something went wrong. Please try again.");
            err.status = res.status;
            throw err;
        }
        return data;
    }

    function tokenExpired(token) {
        try {
            const payload = JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
            return !payload.exp || payload.exp * 1000 < Date.now() + 60000;
        } catch (e) { return true; }
    }

    // A valid access token, refreshed when needed; null when signed out.
    async function getToken() {
        if (!state) return null;
        if (!tokenExpired(state.access_token)) return state.access_token;
        try {
            const t = await call("/auth/refresh", { method: "POST", body: { refresh_token: state.refresh_token } });
            save({ ...state, access_token: t.access_token, refresh_token: t.refresh_token });
            return t.access_token;
        } catch (e) {
            if (e.status === 401) save(null);
            return null;
        }
    }

    async function finishLogin(tokens) {
        const user = await call("/users/me", { token: tokens.access_token });
        save({ access_token: tokens.access_token, refresh_token: tokens.refresh_token, user });
        const waiting = pending;
        pending = null;               // signed in: don't treat closing the box as "cancelled"
        closeModal("authModal");
        refreshQuota();
        if (waiting) waiting(true);
    }

    async function signOut() {
        const s = state;
        save(null);
        setQuotaText(null);
        if (s && s.refresh_token) {
            try { await call("/auth/logout", { method: "POST", body: { refresh_token: s.refresh_token } }); } catch (e) { /* ignore */ }
        }
    }

    // ── UI ────────────────────────────────────────────────────
    const $ = id => document.getElementById(id);

    function openModal(id) { $(id).classList.add("open"); }
    function closeModal(id) {
        $(id).classList.remove("open");
        if (id === "authModal" && pending) { pending(false); pending = null; }
    }

    function setMode(m) {
        mode = m;
        $("authTitle").textContent = m === "signup" ? "Create your account" : "Sign in";
        $("authNameRow").style.display = m === "signup" ? "" : "none";
        $("authSubmit").textContent = m === "signup" ? "Create account" : "Sign in";
        $("authSwitch").innerHTML = m === "signup"
            ? 'Already have an account? <a href="#" data-mode="login">Sign in</a>'
            : 'New here? <a href="#" data-mode="signup">Create an account</a>';
        $("authError").textContent = "";
    }

    function renderAccount() {
        const box = $("accountBox");
        if (!box) return;
        if (state && state.user) {
            const name = state.user.name || state.user.email || "there";
            box.innerHTML = "";
            const hi = document.createElement("span");
            hi.className = "account-name";
            hi.textContent = "Hi, " + name.split(" ")[0];
            const out = document.createElement("button");
            out.className = "account-btn secondary";
            out.textContent = "Sign out";
            out.onclick = signOut;
            box.append(hi, out);
        } else {
            box.innerHTML = '<button class="account-btn" id="signInBtn">Sign in</button>';
            $("signInBtn").onclick = () => requireSignIn("Sign in to save your looks and try outfits on.");
        }
    }

    function setQuotaText(q) {
        const el = $("quotaText");
        if (!el) return;
        if (!q || !q.fast_enabled) { el.textContent = ""; return; }
        el.textContent = q.fast_remaining > 0
            ? `${q.fast_remaining} of ${q.daily_limit} fast try-ons left today`
            : "Fast try-ons used for today. Try-ons now use our standard engine.";
    }

    async function refreshQuota() {
        const token = await getToken();
        if (!token) { setQuotaText(null); return; }
        try { setQuotaText(await call("/tryon/quota", { token })); } catch (e) { /* API asleep: skip */ }
    }

    // Resolves true once the customer is signed in, false if they close the box.
    function requireSignIn(message) {
        if (state) return Promise.resolve(true);
        $("authMessage").textContent = message || "Sign in to try outfits on.";
        setMode("login");
        openModal("authModal");
        return new Promise(resolve => { pending = resolve; });
    }

    function showPro() {
        $("proThanks").style.display = "none";
        $("proBtn").style.display = "";
        openModal("proModal");
    }

    async function joinPro() {
        const token = await getToken();
        $("proBtn").style.display = "none";
        $("proThanks").style.display = "";
        if (token) { try { await call("/pro/interest", { method: "POST", token }); } catch (e) { /* ignore */ } }
    }

    // The Google client ID comes from js/config.js if set there, otherwise
    // from the API (GOOGLE_CLIENT_ID on Render), so it only needs setting once.
    async function googleClientId() {
        if (CFG.GOOGLE_CLIENT_ID) return CFG.GOOGLE_CLIENT_ID;
        try { return (await call("/auth/config")).google_client_id || ""; } catch (e) { return ""; }
    }

    async function initGoogle() {
        $("googleBox").style.display = "none";
        const clientId = await googleClientId();
        if (!clientId) {
            console.warn("Google sign-in is off: set GOOGLE_CLIENT_ID on Render (or in js/config.js).");
            return;
        }
        const s = document.createElement("script");
        s.src = "https://accounts.google.com/gsi/client";
        s.async = true;
        s.onerror = () => console.warn("Could not load Google sign-in.");
        s.onload = () => {
            google.accounts.id.initialize({
                client_id: clientId,
                callback: async resp => {
                    $("authError").textContent = "";
                    try {
                        await finishLogin(await call("/auth/google", { method: "POST", body: { id_token: resp.credential } }));
                    } catch (e) {
                        console.error("Google sign-in failed:", e.message);
                        $("authError").textContent = "Google sign-in failed. Please try email instead.";
                    }
                },
            });
            const width = 300;
            google.accounts.id.renderButton($("googleBtn"), {
                theme: "outline", size: "large", shape: "pill", width, text: "continue_with",
            });
            $("googleBox").style.display = "";
        };
        document.head.appendChild(s);
    }

    function init() {
        $("authForm").addEventListener("submit", async ev => {
            ev.preventDefault();
            const email = $("authEmail").value.trim();
            const password = $("authPassword").value;
            const name = $("authName").value.trim();
            $("authError").textContent = "";
            $("authSubmit").disabled = true;
            try {
                const tokens = mode === "signup"
                    ? await call("/auth/signup", { method: "POST", body: { email, password, name } })
                    : await call("/auth/login", { method: "POST", body: { email, password } });
                await finishLogin(tokens);
                $("authForm").reset();
            } catch (e) {
                $("authError").textContent = e.status === 401 ? "Wrong email or password."
                    : e.status === 409 ? "This email already has an account. Please sign in."
                    : e.message;
            } finally {
                $("authSubmit").disabled = false;
            }
        });
        $("authSwitch").addEventListener("click", ev => {
            const m = ev.target.dataset && ev.target.dataset.mode;
            if (m) { ev.preventDefault(); setMode(m); }
        });
        document.querySelectorAll("[data-close]").forEach(b => b.addEventListener("click", () => closeModal(b.dataset.close)));
        $("proBtn").addEventListener("click", joinPro);
        renderAccount();
        initGoogle();
        refreshQuota();
    }

    window.FVAuth = { getToken, requireSignIn, refreshQuota, setQuotaText, showPro, signOut,
                      isSignedIn: () => !!state };
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
