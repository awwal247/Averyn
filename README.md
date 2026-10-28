# Averyn Nora

A complete Flask and SQLite storefront with customer accounts, product discovery, a stock-safe shopping bag, checkout, order history, and admin management.

## Storefront features

- Averyn Nora responsive editorial design
- Product search across names, descriptions, and categories
- Category filters and result counts
- Product detail pages with related products
- Quantity selection and editable shopping-bag quantities
- Stock validation when adding, updating, and placing orders
- Checkout with saved shipping details
- Order history with item counts and status tracking
- Admin product, category, image, inventory, and order management

## Run locally

1. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

2. Start the store:

   ```bash
   python app.py
   ```

3. Open `http://127.0.0.1:5000`.

Keep your existing `shop.db` beside `app.py`. Startup migrations preserve its data and add missing product, category, and shipping columns automatically. Existing products without a category are assigned to `General`.

## Default admin account

- Username: `admin`
- Password: `admin123`

Change this password before using the store in production. Set a strong `SECRET_KEY` environment variable as well.

## Configuration

- `SECRET_KEY`: Flask session signing key
- `DATABASE_PATH`: optional alternate SQLite database path
- `UPLOAD_FOLDER`: optional alternate product-upload directory
- `PORT`: server port, default `5000`
- `FLASK_DEBUG=1`: enable local debug mode

## Docker

```bash
docker build -t averyn-nora .
docker run -p 5000:5000 -e SECRET_KEY="replace-with-a-secret" averyn-nora
```

The Docker container listens on port `5000` by default. Set `PORT` when your host requires a different port.
