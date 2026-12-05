# fashionvistar_vton

Indias First Fashion Virtual try on platform.
We help users in selecting their wearable items. So that we can express theirself in terms of fashion.

https://lustiness-patriarch-figure.ngrok-free.dev 

## How the site gets its catalog

Every product and model photo on the home page comes from the FashionVistar API
([debuusingh/fvst_apis](https://github.com/debuusingh/fvst_apis)), which reads them from the
MySQL database. Nothing is hardcoded in `js/app.js` any more.

- `js/config.js` and `upload.php` hold the API address (`API_BASE`). Change both if the
  Render URL is different.
- The page calls `GET /products?category=men|women&tryon=true&sort=featured` for the outfit
  grids and `GET /tryon-models` for the default person photo.
- `upload.php` receives a `product_id` (and a `model_id` when the user did not upload a
  photo), looks both up in the API, downloads the photos and sends them to the try-on
  backend as the `person` and `cloth` files.
- To add or change an outfit, change the database (see the API README), not this repo.
