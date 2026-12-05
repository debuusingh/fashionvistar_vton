# FashionVistar API

> Lives in the `api/` folder of the fashionvistar_vton repo. Run every command below from inside `api/`.

FastAPI service behind [fashionvistar.com](https://fashionvistar.com). It serves the product
catalog (every product image on the try-on home page comes from here), the default try-on
models, login/signup, and affiliate redirects. Data lives in the Hostinger MySQL database.

```
app/
  main.py           app setup, CORS, /media static files, health checks
  config.py         settings from environment variables (.env)
  db.py             MySQL connection helper
  repository.py     all catalog SQL
  schemas.py        response models (drive the /docs page)
  routers/          catalog.py, auth.py, affiliate.py
  services/         security (JWT, bcrypt), identity linking, OTP, Google/Facebook
media/              product and model photos served at /media/...
sql/schema.sql      full database schema (CREATE TABLE IF NOT EXISTS)
scripts/manage.py   migrate + seed commands
data/seed/          catalog.json (site catalog, try-on models) and the Myntra scrape
tests/              pytest suite, runs against a real MySQL/MariaDB
```

## Endpoints

| Method | Path | What it does |
| --- | --- | --- |
| GET | `/` , `/health` | service info; `/health` also checks the database |
| GET | `/products` | paginated list. Filters: `category` (a parent slug like `men` includes its children), `brand`/`vendor`, `min_price`, `max_price`, `size`, `q`, `tryon`, `in_stock`. `sort`: `featured`, `newest` (default), `price_asc`, `price_desc`, `rating_desc`, `discount_desc` |
| GET | `/products/{product_id}` | one product with all images |
| GET | `/categories`, `/categories/{id or slug}/products` | category tree and its products |
| GET | `/brands`, `/brands/{id or slug}/products` | brands and their products |
| GET | `/search?q=` | search by name, brand or type |
| GET | `/tryon-models?gender=men\|women` , `/tryon-models/{id}` | default people for the try-on preview |
| POST | `/auth/signup`, `/auth/login`, `/auth/google`, `/auth/facebook`, `/auth/phone/otp/send`, `/auth/phone/otp/verify`, `/auth/refresh`, `/auth/logout` | auth (JWT access token + rotating refresh token) |
| GET/PATCH | `/users/me` | current user |
| GET | `/affiliate/redirect/{product_id}` | logs the click, then 302s to the affiliate link |

Full interactive docs: `/docs`.

Image URLs in responses are always absolute. In the database an image is either a full URL
(e.g. a Myntra CDN link) or a path inside `media/` such as `products/men/shirt1.jpg`.

## Run locally

```bash
python3 -m venv venv && source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                                   # fill in DB settings
python -m scripts.manage migrate                       # create missing tables/columns
python -m scripts.manage seed                          # site catalog + try-on models
python -m scripts.manage seed --myntra                 # optional: the 50 scraped Myntra items
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs.

`migrate` and `seed` are safe to run again: they only add missing tables/columns and upsert
rows, they never delete. Seeded site products use ids `FV-M1`..`FV-M7` and `FV-W1`..`FV-W11`.
Myntra items are seeded with `tryon_supported = 0` (bottom-wear on models), so the try-on page
does not show them; set the flag to 1 for any item you want on the page.

### Adding a product

Insert a row into `products` (with `tryon_supported = 1` to show it on the try-on page), its
primary photo into `products_image` (`is_primary = 1`), and optionally sizes and an affiliate
link. Put the photo in `media/products/...` and store the relative path, or store a full URL.

## Tests

The tests need an empty MySQL or MariaDB database they are allowed to wipe:

```bash
TEST_DB_HOST=127.0.0.1 TEST_DB_USER=root TEST_DB_PASSWORD=... TEST_DB_NAME=fv_test pytest
```

GitHub Actions (`.github/workflows/api-ci.yml`) runs them against MySQL 8.4 whenever `api/` changes.

## Deploy on Render

1. render.com > **New > Blueprint** > pick the fashionvistar_vton repo. The `render.yaml` at the repo root deploys only this `api/` folder.
2. In the service's **Environment** tab fill in `DB_HOST`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`,
   `CORS_ORIGINS` (e.g. `https://fashionvistar.com,https://www.fashionvistar.com`) and
   `PUBLIC_BASE_URL` (the `https://....onrender.com` URL Render gives you).
3. Let Render reach the database: in Render open the service's **Connect > Outbound** tab and
   copy its outbound IP addresses, then add each one in Hostinger hPanel > **Databases > Remote MySQL**.
4. Nothing to run by hand: every Render build runs `migrate` (adds missing tables/columns and
   reshapes tables imported from CSV, keeping all rows) and, on the very first deploy only,
   `seed --myntra`. To reload the seed data later, run `python -m scripts.manage seed --myntra`
   from your laptop with `.env` pointing at the Hostinger DB.
5. Check `https://<your-service>.onrender.com/health` shows `"database": "ok"`.

The free plan sleeps after 15 idle minutes, so the first visit after a quiet spell takes
around 30-60 seconds. The website shows a loading state meanwhile.

## Users and sign-in

What is stored when someone signs in:

| Table | What | When |
| --- | --- | --- |
| `users` | name, email, phone, avatar URL | first sign-in by any method |
| `auth_identities` | one row per login method (email / google / facebook / phone) and its provider id; for email, a bcrypt password hash | each login method a user adds |
| `refresh_tokens` | SHA-256 hash of each refresh token, expiry, revoked time | every login and refresh |
| `otp_verifications` | hashed OTP code, attempts | phone login |
| `product_clicks` | product id + user id (null for guests) | every affiliate redirect |

Passwords and tokens are never stored in plain text. Sign-in methods:

- **Email**: `POST /auth/signup`, `POST /auth/login`.
- **Google**: the website gets an ID token from Google Identity Services and sends it to
  `POST /auth/google`. The API checks the token's signature and that it was issued for
  `GOOGLE_CLIENT_ID`. Needs `GOOGLE_CLIENT_ID` set, otherwise it returns 500.
- **Facebook**: needs `FACEBOOK_APP_ID` and `FACEBOOK_APP_SECRET`; the API checks the token
  was issued for this app before trusting it.
- **Phone OTP**: works in development (code is printed to the log); disabled in production
  until an SMS provider is added.

The try-on website does not have a sign-in screen yet, so today nobody can sign in from it.

## Security notes

- Never commit `.env`. It is in `.gitignore`; use `.env.example` as the template.
- `APP_ENV=production` requires `JWT_SECRET_KEY` and disables the dev-only OTP logging.
- Email signup never attaches a password to an existing account (prevents account takeover);
  Google logins link to an existing account only when Google says the email is verified.
