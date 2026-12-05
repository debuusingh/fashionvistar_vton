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

## How the site gets its catalog

Every product and model photo on the home page comes from the API in `api/`, which reads them from the
MySQL database. Nothing is hardcoded in `js/app.js`. **If the API is not deployed, the page shows
"Couldn't load outfits" and no photos.**

- `js/config.js` and `upload.php` hold the API address (`API_BASE`). Change both if the
  Render URL is different.
- The page calls `GET /products?category=men|women&tryon=true&sort=featured` for the outfit
  grids and `GET /tryon-models` for the default person photo.
- `upload.php` receives a `product_id` (and a `model_id` when the user did not upload a
  photo), looks both up in the API, downloads the photos and sends them to the try-on
  backend as the `person` and `cloth` files.
- To add or change an outfit, change the database (see `api/README.md`), not the website files.
