# fashionvistar_vton

Indias First Fashion Virtual try on platform.
We help users in selecting their wearable items. So that we can express theirself in terms of fashion.

https://lustiness-patriarch-figure.ngrok-free.dev 

## What's in this repo

| Folder | What | Where it runs |
| --- | --- | --- |
| `index.html`, `js/`, `css/`, `upload.php` | the website | Hostinger |
| `api/` | FashionVistar API (FastAPI + MySQL): catalog, product photos, sign-in | Render (see `render.yaml`) |
| `backend/` | try-on server (FastAPI + ComfyUI) | your PC, through ngrok |

Hostinger web hosting runs PHP only, so the `api/` folder must be deployed on Render; on
Hostinger its `.htaccess` blocks it from being served. See `api/README.md` for setup.

### Changing the website without touching the backends

The website is only the files in the repo root: `index.html`, `product.html`, `css/`, `js/`,
`upload.php` and `.htaccess`. They can change as often as you like. The backends don't need to change
or be redeployed when they do:

- Pages: `index.html` (home: outfit grid and the customer's photo) and `product.html`
  (product page: try-on, offers, details, returns, pair-with). Every product opens at
  `product.html?id=<product_id>`.
- Look: `css/theme.css` (colours and fonts at the top) and `css/product.css`.
- Behaviour: `js/app.js` (home), `js/product.js` (product page), `js/shared.js` (header,
  wishlist, cards, photo, try-on call) and `js/auth.js` (sign-in, Pro box).
- Text that is the same on every product page (offers, return policy): `js/content.js`.
- Product details (fit, fabric, pattern, sustainable, material & care, description) come
  from the `product_details` table, one optional row per `product_id`.
- Settings: `js/config.js` (API address) and the constants at the top of `upload.php`
  (API address, PC try-on URL, sign-in required).
- The website only talks to the backends through their HTTP endpoints (`/products`,
  `/tryon-models`, `/auth/*`, `/tryon/*` on Render, and `/tryon` on the PC), so as long as
  those stay the same, either side can change on its own.

`api/` (Render) and `backend/` (PC) are separate programs with their own deploys. Both
folders have an `.htaccess` that stops Hostinger from serving them.

Google sign-in reads its client ID from the API (`GOOGLE_CLIENT_ID` on Render), so it only
has to be set there.

## How the site gets its catalog

Every product and model photo on the home page comes from the API in `api/`, which reads them from the
MySQL database. Nothing is hardcoded in `js/app.js`. **If the API is not deployed, the page shows
"Couldn't load outfits" and no photos.**

- `js/config.js` and `upload.php` hold the API address (`API_BASE`). Change both if the
  Render URL is different.
- The page calls `GET /products?gender=men|women&has_image=true&sort=featured` for the outfit
  grids and `GET /tryon-models` for the default person photo.
- `upload.php` receives a `product_id` (and a `model_id` when the user did not upload a
  photo), looks both up in the API, downloads the photos and sends them to the try-on
  backend as the `person` and `cloth` files.
- To add or change an outfit, change the database (see `api/README.md`), not the website files.
