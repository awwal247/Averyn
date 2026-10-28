from flask import Flask, render_template, redirect, url_for, session, flash, request, abort, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from dotenv import load_dotenv
import sqlite3
import os
import json
import uuid
import base64
import requests
from urllib.parse import urlparse
from datetime import datetime
import paystack
import currency

# Load environment variables from .env
load_dotenv()

# Load environment variables from .env
load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'averyn-nora-change-this-in-production')
DB_FILE = os.environ.get('DATABASE_PATH', os.path.join(BASE_DIR, 'shop.db'))
UPLOAD_FOLDER = os.environ.get('UPLOAD_FOLDER', os.path.join(BASE_DIR, 'static', 'uploads'))
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def save_image_from_url_or_data(image_input):
    """
    Downloads an image from a URL or decodes a data URI,
    saves it to static/uploads, and returns the local /static/uploads/... path.
    If it fails or input is empty, returns original or fallback.
    """
    if not image_input or not isinstance(image_input, str):
        return None

    image_input = image_input.strip()
    timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
    random_id = uuid.uuid4().hex[:6]

    # 1. Handle base64 Data URI (e.g. data:image/png;base64,...)
    if image_input.startswith('data:image/'):
        try:
            header, encoded = image_input.split(',', 1)
            ext = 'png'
            if 'image/jpeg' in header or 'image/jpg' in header:
                ext = 'jpg'
            elif 'image/webp' in header:
                ext = 'webp'
            elif 'image/gif' in header:
                ext = 'gif'

            filename = f'data_{timestamp}_{random_id}.{ext}'
            filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            with open(filepath, 'wb') as f:
                f.write(base64.b64decode(encoded))
            return f'/static/uploads/{filename}'
        except Exception as e:
            app.logger.warning(f'Failed to decode base64 image data: {e}')
            return image_input

    # 2. Handle HTTP/HTTPS URL
    if image_input.startswith('http://') or image_input.startswith('https://'):
        try:
            parsed = urlparse(image_input)
            ext = os.path.splitext(parsed.path)[1].lower().lstrip('.')
            if ext not in ALLOWED_EXTENSIONS:
                ext = 'jpg'

            filename = f'download_{timestamp}_{random_id}.{ext}'
            filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)

            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            }
            resp = requests.get(image_input, headers=headers, timeout=10)
            if resp.status_code == 200:
                # Detect image extension from Content-Type if available
                content_type = resp.headers.get('Content-Type', '')
                if 'image/png' in content_type:
                    ext = 'png'
                elif 'image/webp' in content_type:
                    ext = 'webp'
                elif 'image/gif' in content_type:
                    ext = 'gif'
                elif 'image/jpeg' in content_type:
                    ext = 'jpg'

                filename = f'download_{timestamp}_{random_id}.{ext}'
                filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)

                with open(filepath, 'wb') as f:
                    f.write(resp.content)
                return f'/static/uploads/{filename}'
        except Exception as e:
            app.logger.warning(f'Failed to download image from URL {image_input}: {e}')
            return image_input

    return image_input


def get_db_connection():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


@app.context_processor
def inject_store_context():
    cart = session.get('cart', {})
    cart_count = 0
    for quantity in cart.values():
        try:
            cart_count += max(0, int(quantity))
        except (TypeError, ValueError):
            continue

    # User active currency preference (stored in session, default NGN or env)
    active_currency = session.get('user_currency', os.environ.get('STORE_CURRENCY', 'NGN'))
    curr_info = currency.get_currency_info(active_currency)
    supported_currencies = currency.get_supported_currencies()

    return {
        'store_name': 'Averyn Nora',
        'cart_count': cart_count,
        'active_currency': active_currency,
        'currency_code': active_currency,
        'currency_symbol': curr_info['symbol'],
        'supported_currencies': supported_currencies,
        'convert_price': lambda p: currency.convert_price(p, active_currency),
        'paystack_public_key': paystack.get_public_key(),
        'paystack_configured': paystack.is_paystack_configured()
    }


def init_db():
    with get_db_connection() as conn:
        conn.execute('''CREATE TABLE IF NOT EXISTS products (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            name TEXT NOT NULL,
                            price REAL NOT NULL,
                            image_url TEXT,
                            description TEXT,
                            stock INTEGER DEFAULT 0,
                            category TEXT NOT NULL DEFAULT 'General')''')

        # CREATE TABLE IF NOT EXISTS does not upgrade older database schemas.
        required_product_columns = {
            'name': "TEXT NOT NULL DEFAULT ''",
            'price': 'REAL NOT NULL DEFAULT 0',
            'image_url': 'TEXT',
            'description': 'TEXT',
            'stock': 'INTEGER NOT NULL DEFAULT 0',
            'category': "TEXT NOT NULL DEFAULT 'General'",
        }
        existing_product_columns = {
            row['name']
            for row in conn.execute('PRAGMA table_info(products)').fetchall()
        }
        for column_name, column_definition in required_product_columns.items():
            if column_name not in existing_product_columns:
                conn.execute(
                    f'ALTER TABLE products ADD COLUMN {column_name} {column_definition}'
                )

        conn.execute('''CREATE TABLE IF NOT EXISTS users (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            username TEXT UNIQUE NOT NULL,
                            email TEXT UNIQUE NOT NULL,
                            password_hash TEXT NOT NULL,
                            is_admin INTEGER DEFAULT 0,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')

        conn.execute('''CREATE TABLE IF NOT EXISTS orders (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            order_id TEXT UNIQUE NOT NULL,
                            user_id INTEGER NOT NULL,
                            total_amount REAL NOT NULL,
                            status TEXT DEFAULT 'pending',
                            payment_status TEXT DEFAULT 'unpaid',
                            payment_reference TEXT UNIQUE,
                            payment_channel TEXT,
                            shipping_name TEXT,
                            shipping_email TEXT,
                            shipping_phone TEXT,
                            shipping_address TEXT,
                            shipping_city TEXT,
                            shipping_postal TEXT,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                            FOREIGN KEY (user_id) REFERENCES users (id))''')

        order_extension_columns = {
            'payment_status': "TEXT DEFAULT 'unpaid'",
            'payment_reference': 'TEXT',
            'payment_channel': 'TEXT',
            'shipping_name': 'TEXT',
            'shipping_email': 'TEXT',
            'shipping_phone': 'TEXT',
            'shipping_address': 'TEXT',
            'shipping_city': 'TEXT',
            'shipping_postal': 'TEXT',
        }
        existing_order_columns = {
            row['name']
            for row in conn.execute('PRAGMA table_info(orders)').fetchall()
        }
        for column_name, column_definition in order_extension_columns.items():
            if column_name not in existing_order_columns:
                conn.execute(
                    f'ALTER TABLE orders ADD COLUMN {column_name} {column_definition}'
                )

        conn.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_payment_reference ON orders(payment_reference) WHERE payment_reference IS NOT NULL')

        conn.execute('''CREATE TABLE IF NOT EXISTS order_items (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            order_id TEXT NOT NULL,
                            product_id INTEGER NOT NULL,
                            product_name TEXT NOT NULL,
                            price REAL NOT NULL,
                            quantity INTEGER NOT NULL,
                            FOREIGN KEY (order_id) REFERENCES orders (order_id),
                            FOREIGN KEY (product_id) REFERENCES products (id))''')

        cursor = conn.execute('SELECT COUNT(*) FROM users WHERE is_admin = 1')
        if cursor.fetchone()[0] == 0:
            admin_password = generate_password_hash('admin123')
            conn.execute(
                'INSERT INTO users (username, email, password_hash, is_admin) VALUES (?, ?, ?, ?)',
                ('admin', 'admin@averynnora.com', admin_password, 1)
            )

        cursor = conn.execute('SELECT COUNT(*) FROM products')
        if cursor.fetchone()[0] == 0:
            sample_items = [
                ('Wireless Headphones', 99.99, 'https://images.unsplash.com/photo-1505740420928-5e560c06d30e?w=900', 'Premium wireless headphones with noise cancellation and all-day comfort.', 10, 'Audio'),
                ('Minimalist Watch', 149.50, 'https://images.unsplash.com/photo-1523275335684-37898b6baf30?w=900', 'A refined minimalist watch with a clean dial and timeless profile.', 5, 'Accessories'),
                ('Mechanical Keyboard', 89.99, 'https://images.unsplash.com/photo-1541140532154-b024d705b90a?w=900', 'A tactile mechanical keyboard with RGB lighting and responsive switches.', 15, 'Workspace'),
                ('Smart Speaker', 79.99, 'https://images.unsplash.com/photo-1589003077984-894e133dabab?w=900', 'A compact voice-controlled speaker with rich, room-filling sound.', 8, 'Smart Home'),
            ]
            conn.executemany(
                'INSERT INTO products (name, price, image_url, description, stock, category) VALUES (?, ?, ?, ?, ?, ?)',
                sample_items
            )

        conn.commit()


def get_order_status_sequence(order_number):
    """Keep the original demo status sequence for newly placed orders."""
    sequence = ['successful', 'unsuccessful', 'pending']
    return sequence[(order_number - 1) % 3]


def get_cart_details():
    cart_items = []
    total = 0
    cart = session.get('cart', {})
    if not cart:
        return cart_items, total

    active_currency = session.get('user_currency', os.environ.get('STORE_CURRENCY', 'NGN'))

    with get_db_connection() as conn:
        for product_key, raw_quantity in cart.items():
            try:
                product_id = int(product_key)
                quantity = int(raw_quantity)
            except (TypeError, ValueError):
                continue
            if quantity <= 0:
                continue

            product = conn.execute(
                'SELECT * FROM products WHERE id = ?', (product_id,)
            ).fetchone()
            if product:
                converted_unit_price = currency.convert_price(product['price'], active_currency)
                subtotal = round(converted_unit_price * quantity, 2)
                total += subtotal
                cart_items.append({
                    'id': product['id'],
                    'name': product['name'],
                    'raw_price': product['price'],
                    'price': converted_unit_price,
                    'image_url': product['image_url'],
                    'category': product['category'] or 'General',
                    'stock': product['stock'],
                    'quantity': quantity,
                    'subtotal': subtotal,
                })

    return cart_items, round(total, 2)


@app.route('/set_currency', methods=['POST'])
def set_currency():
    new_currency = request.form.get('currency', '').upper()
    supported = currency.get_supported_currencies()
    if new_currency in supported:
        session['user_currency'] = new_currency
        session.modified = True
        flash(f'Currency updated to {new_currency} ({supported[new_currency]["symbol"]}).', 'info')
    referrer = request.referrer or url_for('index')
    return redirect(referrer)


# ==================== AUTH ROUTES ====================

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username'].strip()
        email = request.form['email'].strip()
        password = request.form['password']
        confirm_password = request.form['confirm_password']

        if password != confirm_password:
            flash('Passwords do not match.', 'danger')
            return redirect(url_for('register'))

        if len(password) < 6:
            flash('Password must be at least 6 characters.', 'danger')
            return redirect(url_for('register'))

        with get_db_connection() as conn:
            existing_user = conn.execute(
                'SELECT * FROM users WHERE username = ? OR email = ?',
                (username, email)
            ).fetchone()
            if existing_user:
                flash('Username or email already exists.', 'danger')
                return redirect(url_for('register'))

            password_hash = generate_password_hash(password)
            conn.execute(
                'INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)',
                (username, email, password_hash)
            )
            conn.commit()

        flash('Your Averyn Nora account is ready. Please sign in.', 'success')
        return redirect(url_for('login'))

    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']

        with get_db_connection() as conn:
            user = conn.execute(
                'SELECT * FROM users WHERE username = ?', (username,)
            ).fetchone()

            if user and check_password_hash(user['password_hash'], password):
                session['user_id'] = user['id']
                session['username'] = user['username']
                session['is_admin'] = user['is_admin']
                flash(f'Welcome back, {user["username"]}.', 'success')

                if user['is_admin']:
                    return redirect(url_for('admin_dashboard'))
                return redirect(url_for('index'))
            flash('Invalid username or password.', 'danger')

    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('You have been signed out.', 'info')
    return redirect(url_for('index'))


# ==================== SHOP ROUTES ====================

@app.route('/')
def index():
    query = request.args.get('q', '').strip()
    selected_category = request.args.get('category', '').strip()
    sort_by = request.args.get('sort', 'newest').strip()
    min_price = request.args.get('min_price', '').strip()
    max_price = request.args.get('max_price', '').strip()
    stock_status = request.args.get('stock', '').strip()

    # Base query
    sql = 'SELECT * FROM products'
    conditions = []
    params = []

    # 1. Search Query
    if query:
        search_term = f'%{query}%'
        conditions.append('(name LIKE ? OR description LIKE ? OR category LIKE ?)')
        params.extend([search_term, search_term, search_term])

    # 2. Category Filter
    if selected_category:
        conditions.append('category = ?')
        params.append(selected_category)

    # 3. Stock Status Filter
    if stock_status == 'in_stock':
        conditions.append('stock > 0')
    elif stock_status == 'out_of_stock':
        conditions.append('stock <= 0')

    # Active user currency conversion rate for price range filtering in local currency
    active_currency = session.get('user_currency', os.environ.get('STORE_CURRENCY', 'NGN'))
    curr_info = currency.get_currency_info(active_currency)
    rate = curr_info.get('rate', 1.0)

    # 4. Price Range (user inputs price in active currency -> converted to base USD)
    try:
        if min_price:
            min_val_usd = float(min_price) / rate
            conditions.append('price >= ?')
            params.append(min_val_usd)
    except (ValueError, TypeError):
        min_price = ''

    try:
        if max_price:
            max_val_usd = float(max_price) / rate
            conditions.append('price <= ?')
            params.append(max_val_usd)
    except (ValueError, TypeError):
        max_price = ''

    if conditions:
        sql += ' WHERE ' + ' AND '.join(conditions)

    # 5. Sorting
    sort_clauses = {
        'price_asc': 'price ASC',
        'price_desc': 'price DESC',
        'name_asc': 'name ASC',
        'name_desc': 'name DESC',
        'stock_desc': 'stock DESC',
        'newest': 'id DESC'
    }
    order_clause = sort_clauses.get(sort_by, 'id DESC')
    sql += f' ORDER BY {order_clause}'

    with get_db_connection() as conn:
        products = conn.execute(sql, params).fetchall()
        categories = conn.execute('''
            SELECT DISTINCT category, COUNT(*) as count FROM products
            WHERE category IS NOT NULL AND TRIM(category) <> ''
            GROUP BY category
            ORDER BY count DESC, category ASC
        ''').fetchall()
        featured_product = conn.execute('''
            SELECT * FROM products WHERE stock > 0 ORDER BY id ASC LIMIT 1
        ''').fetchone()

    return render_template(
        'index.html',
        products=products,
        categories=categories,
        featured_product=featured_product,
        query=query,
        selected_category=selected_category,
        sort_by=sort_by,
        min_price=min_price,
        max_price=max_price,
        stock_status=stock_status,
    )


@app.route('/product/<int:product_id>')
def product_detail(product_id):
    with get_db_connection() as conn:
        product = conn.execute(
            'SELECT * FROM products WHERE id = ?', (product_id,)
        ).fetchone()
        if not product:
            abort(404)
        related_products = conn.execute('''
            SELECT * FROM products
            WHERE category = ? AND id != ?
            ORDER BY id DESC LIMIT 3
        ''', (product['category'], product_id)).fetchall()

    return render_template(
        'product_detail.html', product=product, related_products=related_products
    )


@app.route('/add_to_cart/<int:product_id>', methods=['POST'])
def add_to_cart(product_id):
    if 'user_id' not in session:
        flash('Sign in to add items to your bag.', 'warning')
        return redirect(url_for('login'))

    try:
        quantity = int(request.form.get('quantity', 1))
    except (TypeError, ValueError):
        quantity = 0
    if quantity < 1:
        flash('Choose a quantity of at least 1.', 'danger')
        return redirect(url_for('product_detail', product_id=product_id))

    with get_db_connection() as conn:
        product = conn.execute(
            'SELECT * FROM products WHERE id = ?', (product_id,)
        ).fetchone()

    if not product:
        abort(404)
    if product['stock'] <= 0:
        flash(f'{product["name"]} is currently out of stock.', 'warning')
        return redirect(url_for('product_detail', product_id=product_id))

    cart = session.get('cart', {}).copy()
    product_key = str(product_id)
    current_quantity = int(cart.get(product_key, 0))
    if current_quantity + quantity > product['stock']:
        flash(
            f'Only {product["stock"]} units of {product["name"]} are available; '
            f'you already have {current_quantity} in your bag.',
            'warning'
        )
    else:
        cart[product_key] = current_quantity + quantity
        session['cart'] = cart
        session.modified = True
        flash(f'{product["name"]} was added to your bag.', 'success')

    if request.form.get('destination') == 'product':
        return redirect(url_for('product_detail', product_id=product_id))
    return redirect(url_for('index'))


@app.route('/cart')
def view_cart():
    cart_items, total = get_cart_details()
    return render_template('cart.html', cart_items=cart_items, total=total)


@app.route('/cart/update/<int:product_id>', methods=['POST'])
def update_cart(product_id):
    cart = session.get('cart', {}).copy()
    product_key = str(product_id)
    if product_key not in cart:
        return redirect(url_for('view_cart'))

    try:
        quantity = int(request.form.get('quantity', ''))
    except (TypeError, ValueError):
        flash('Enter a valid quantity.', 'danger')
        return redirect(url_for('view_cart'))

    if quantity < 0:
        flash('Quantity cannot be negative.', 'danger')
        return redirect(url_for('view_cart'))
    if quantity == 0:
        cart.pop(product_key, None)
        session['cart'] = cart
        session.modified = True
        flash('Item removed from your bag.', 'info')
        return redirect(url_for('view_cart'))

    with get_db_connection() as conn:
        product = conn.execute(
            'SELECT name, stock FROM products WHERE id = ?', (product_id,)
        ).fetchone()
    if not product:
        cart.pop(product_key, None)
        session['cart'] = cart
        session.modified = True
        flash('That product is no longer available and was removed.', 'warning')
    elif quantity > product['stock']:
        flash(f'Only {product["stock"]} units of {product["name"]} are available.', 'warning')
    else:
        cart[product_key] = quantity
        session['cart'] = cart
        session.modified = True
        flash('Bag updated.', 'success')

    return redirect(url_for('view_cart'))


@app.route('/clear_cart', methods=['POST'])
def clear_cart():
    session.pop('cart', None)
    flash('Your shopping bag has been cleared.', 'info')
    return redirect(url_for('view_cart'))


@app.route('/remove_from_cart/<int:product_id>', methods=['POST'])
def remove_from_cart(product_id):
    cart = session.get('cart', {}).copy()
    if cart.pop(str(product_id), None) is not None:
        session['cart'] = cart
        session.modified = True
        flash('Item removed from your bag.', 'info')
    return redirect(url_for('view_cart'))


# ==================== ORDER ROUTES ====================

@app.route('/checkout')
def checkout():
    if 'user_id' not in session:
        flash('Sign in to check out.', 'warning')
        return redirect(url_for('login'))

    cart_items, total = get_cart_details()
    if not cart_items:
        flash('Your bag is empty.', 'warning')
        return redirect(url_for('view_cart'))
    if any(item['quantity'] > item['stock'] for item in cart_items):
        flash('Some quantities exceed current stock. Update your bag before checkout.', 'warning')
        return redirect(url_for('view_cart'))

    with get_db_connection() as conn:
        user = conn.execute(
            'SELECT username, email FROM users WHERE id = ?', (session['user_id'],)
        ).fetchone()

    return render_template(
        'checkout.html', cart_items=cart_items, total=total, user=user
    )


def fulfill_order(conn, order_id, payment_channel=None):
    """
    Safely deducts product stock and marks the order as paid/successful.
    Returns True if successfully fulfilled, False if already fulfilled or insufficient stock.
    """
    order = conn.execute(
        'SELECT * FROM orders WHERE order_id = ?', (order_id,)
    ).fetchone()

    if not order or order['payment_status'] == 'paid':
        return False

    items = conn.execute(
        'SELECT * FROM order_items WHERE order_id = ?', (order_id,)
    ).fetchall()

    # Re-verify stock availability before deducting
    for item in items:
        prod = conn.execute(
            'SELECT stock FROM products WHERE id = ?', (item['product_id'],)
        ).fetchone()
        if not prod or prod['stock'] < item['quantity']:
            # Mark order as issue/unsuccessful
            conn.execute('''
                UPDATE orders
                SET status = 'unsuccessful', payment_status = 'failed'
                WHERE order_id = ?
            ''', (order_id,))
            return False

    # Deduct stock
    for item in items:
        conn.execute('''
            UPDATE products
            SET stock = stock - ?
            WHERE id = ?
        ''', (item['quantity'], item['product_id']))

    # Mark order as paid & successful
    conn.execute('''
        UPDATE orders
        SET status = 'successful',
            payment_status = 'paid',
            payment_channel = COALESCE(?, payment_channel)
        WHERE order_id = ?
    ''', (payment_channel, order_id))

    return True


@app.route('/place_order', methods=['POST'])
def place_order():
    if 'user_id' not in session:
        flash('Sign in to place an order.', 'warning')
        return redirect(url_for('login'))

    cart = session.get('cart', {})
    if not cart:
        flash('Your bag is empty.', 'warning')
        return redirect(url_for('view_cart'))

    shipping_fields = [
        'shipping_name', 'shipping_email', 'shipping_phone',
        'shipping_address', 'shipping_city', 'shipping_postal'
    ]
    shipping_data = {field: request.form.get(field, '').strip() for field in shipping_fields}
    # Require name, email, address, city, postal
    required_fields = ['shipping_name', 'shipping_email', 'shipping_address', 'shipping_city', 'shipping_postal']
    if not all(shipping_data.get(f) for f in required_fields):
        flash('Complete all required shipping fields before placing your order.', 'danger')
        return redirect(url_for('checkout'))

    with get_db_connection() as conn:
        conn.execute('BEGIN IMMEDIATE')
        products_to_order = []
        total = 0

        for product_key, raw_quantity in cart.items():
            try:
                product_id = int(product_key)
                quantity = int(raw_quantity)
            except (TypeError, ValueError):
                conn.rollback()
                flash('Your bag contains an invalid quantity.', 'danger')
                return redirect(url_for('view_cart'))

            product = conn.execute(
                'SELECT * FROM products WHERE id = ?', (product_id,)
            ).fetchone()
            if not product or quantity <= 0 or quantity > product['stock']:
                conn.rollback()
                product_name = product['name'] if product else 'An item'
                flash(
                    f'{product_name} does not have enough stock available.',
                    'warning'
                )
                return redirect(url_for('view_cart'))

            products_to_order.append((product, quantity))
            total += product['price'] * quantity

        if not products_to_order:
            conn.rollback()
            flash('Your bag is empty.', 'warning')
            return redirect(url_for('view_cart'))

        order_count = conn.execute(
            'SELECT COUNT(*) FROM orders WHERE user_id = ?', (session['user_id'],)
        ).fetchone()[0]
        order_number = order_count + 1
        timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
        order_id = f'AN{timestamp}{session["user_id"]}{order_number}'
        reference = f'ref_{order_id}_{uuid.uuid4().hex[:8]}'

        # Insert order with pending payment (stock NOT deducted until payment succeeds)
        conn.execute('''
            INSERT INTO orders (
                order_id, user_id, total_amount, status, payment_status, payment_reference,
                shipping_name, shipping_email, shipping_phone, shipping_address,
                shipping_city, shipping_postal
            ) VALUES (?, ?, ?, 'pending', 'unpaid', ?, ?, ?, ?, ?, ?, ?)
        ''', (
            order_id, session['user_id'], round(total, 2), reference,
            shipping_data['shipping_name'], shipping_data['shipping_email'],
            shipping_data['shipping_phone'], shipping_data['shipping_address'],
            shipping_data['shipping_city'], shipping_data['shipping_postal']
        ))

        for product, quantity in products_to_order:
            conn.execute('''
                INSERT INTO order_items (
                    order_id, product_id, product_name, price, quantity
                ) VALUES (?, ?, ?, ?, ?)
            ''', (
                order_id, product['id'], product['name'], product['price'], quantity
            ))

        conn.commit()

    # Initialize Paystack Payment
    amount_subunits = paystack.to_kobo(total)
    callback_url = url_for('paystack_callback', _external=True)
    metadata = {
        'order_id': order_id,
        'user_id': session['user_id'],
        'shipping_name': shipping_data['shipping_name']
    }

    pay_res = paystack.initialize_payment(
        email=shipping_data['shipping_email'],
        amount_in_subunits=amount_subunits,
        reference=reference,
        callback_url=callback_url,
        metadata=metadata
    )

    if pay_res.get('status') and pay_res.get('data'):
        auth_url = pay_res['data'].get('authorization_url')
        if auth_url:
            # Paystack live or test checkout redirect
            return redirect(auth_url)
        else:
            # Simulated sandbox mode when no API keys are provided yet
            return redirect(url_for('payment_checkout_screen', order_id=order_id))
    else:
        err_msg = pay_res.get('message', 'Unable to initiate payment with Paystack.')
        flash(f'Payment error: {err_msg}', 'danger')
        return redirect(url_for('payment_checkout_screen', order_id=order_id))


@app.route('/payment/<order_id>')
def payment_checkout_screen(order_id):
    """Payment portal/simulator screen when keys are being tested or before leaving to Paystack."""
    if 'user_id' not in session:
        return redirect(url_for('login'))

    with get_db_connection() as conn:
        order = conn.execute(
            'SELECT * FROM orders WHERE order_id = ? AND user_id = ?',
            (order_id, session['user_id'])
        ).fetchone()

        if not order:
            flash('Order not found.', 'danger')
            return redirect(url_for('index'))

        order_items = conn.execute(
            'SELECT * FROM order_items WHERE order_id = ?', (order_id,)
        ).fetchall()

    return render_template(
        'payment.html',
        order=order,
        order_items=order_items,
        is_mock=not paystack.is_paystack_configured()
    )


@app.route('/paystack/callback')
def paystack_callback():
    reference = request.args.get('reference') or request.args.get('trxref')
    if not reference:
        flash('No payment reference supplied.', 'danger')
        return redirect(url_for('my_orders'))

    verification = paystack.verify_payment(reference)
    if verification.get('status') and verification.get('data', {}).get('status') == 'success':
        data = verification['data']
        channel = data.get('channel', 'paystack')

        with get_db_connection() as conn:
            conn.execute('BEGIN IMMEDIATE')
            order = conn.execute(
                'SELECT * FROM orders WHERE payment_reference = ?', (reference,)
            ).fetchone()

            if order:
                fulfill_order(conn, order['order_id'], payment_channel=channel)
                conn.commit()
                session.pop('cart', None)
                flash('Payment completed successfully! Your order has been placed.', 'success')
                return redirect(url_for('order_confirmation', order_id=order['order_id']))
            else:
                conn.rollback()
                flash('Order for this transaction could not be located.', 'warning')
                return redirect(url_for('my_orders'))
    else:
        # Payment was not successful
        with get_db_connection() as conn:
            order = conn.execute(
                'SELECT * FROM orders WHERE payment_reference = ?', (reference,)
            ).fetchone()
            if order:
                conn.execute(
                    "UPDATE orders SET status = 'unsuccessful', payment_status = 'failed' WHERE id = ?",
                    (order['id'],)
                )
                conn.commit()
                flash('Payment was cancelled or unsuccessful.', 'warning')
                return redirect(url_for('payment_checkout_screen', order_id=order['order_id']))

        flash('Payment verification failed.', 'danger')
        return redirect(url_for('my_orders'))


@app.route('/webhook/paystack', methods=['POST'])
def paystack_webhook():
    signature = request.headers.get('X-Paystack-Signature')
    payload = request.get_data()

    if not paystack.verify_webhook_signature(payload, signature):
        abort(400)

    try:
        event_data = json.loads(payload)
    except Exception:
        abort(400)

    event_type = event_data.get('event')
    if event_type == 'charge.success':
        data = event_data.get('data', {})
        reference = data.get('reference')
        channel = data.get('channel')

        if reference:
            with get_db_connection() as conn:
                conn.execute('BEGIN IMMEDIATE')
                order = conn.execute(
                    'SELECT * FROM orders WHERE payment_reference = ?', (reference,)
                ).fetchone()
                if order:
                    fulfill_order(conn, order['order_id'], payment_channel=channel)
                    conn.commit()

    return jsonify({'status': 'ok'}), 200


@app.route('/order/<order_id>')
def order_confirmation(order_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    with get_db_connection() as conn:
        order = conn.execute('''
            SELECT o.*, u.username, u.email FROM orders o
            JOIN users u ON o.user_id = u.id
            WHERE o.order_id = ?
        ''', (order_id,)).fetchone()

        if not order or (order['user_id'] != session['user_id'] and not session.get('is_admin')):
            flash('Order not found.', 'danger')
            return redirect(url_for('index'))

        order_items = conn.execute(
            'SELECT * FROM order_items WHERE order_id = ?', (order_id,)
        ).fetchall()

    return render_template(
        'order_confirmation.html', order=order, order_items=order_items
    )


@app.route('/my_orders')
def my_orders():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    with get_db_connection() as conn:
        orders = conn.execute('''
            SELECT o.*, COALESCE(SUM(oi.quantity), 0) AS item_count
            FROM orders o
            LEFT JOIN order_items oi ON o.order_id = oi.order_id
            WHERE o.user_id = ?
            GROUP BY o.id
            ORDER BY o.created_at DESC
        ''', (session['user_id'],)).fetchall()

    return render_template('my_orders.html', orders=orders)


# ==================== ADMIN ROUTES ====================

def admin_required(f):
    from functools import wraps

    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get('is_admin'):
            flash('Admin access required.', 'danger')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function


@app.route('/admin')
@admin_required
def admin_dashboard():
    with get_db_connection() as conn:
        products = conn.execute('SELECT * FROM products ORDER BY id DESC').fetchall()
        orders = conn.execute('''
            SELECT o.*, u.username FROM orders o
            JOIN users u ON o.user_id = u.id
            ORDER BY o.created_at DESC
        ''').fetchall()
        users = conn.execute('SELECT COUNT(*) AS count FROM users').fetchone()
        total_orders = conn.execute('SELECT COUNT(*) AS count FROM orders').fetchone()
        total_revenue = conn.execute(
            "SELECT SUM(total_amount) AS total FROM orders WHERE status = 'successful'"
        ).fetchone()

    stats = {
        'total_products': len(products),
        'total_users': users['count'],
        'total_orders': total_orders['count'],
        'total_revenue': total_revenue['total'] or 0,
    }
    return render_template(
        'admin/dashboard.html', products=products, orders=orders, stats=stats
    )


@app.route('/admin/product/add', methods=['GET', 'POST'])
@admin_required
def add_product():
    if request.method == 'POST':
        name = request.form['name'].strip()
        price = float(request.form['price'])
        description = request.form['description'].strip()
        stock = int(request.form['stock'])
        category = request.form.get('category', 'General').strip() or 'General'

        image_url = None
        if 'image' in request.files:
            file = request.files['image']
            if file and file.filename and allowed_file(file.filename):
                filename = secure_filename(file.filename)
                timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
                filename = f'{timestamp}_{filename}'
                file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
                image_url = f'/static/uploads/{filename}'

        if not image_url:
            raw_url = request.form.get('image_url', '').strip()
            if raw_url:
                image_url = save_image_from_url_or_data(raw_url)
            else:
                image_url = url_for('static', filename='img/placeholder.svg')

        with get_db_connection() as conn:
            conn.execute('''
                INSERT INTO products (name, price, image_url, description, stock, category)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (name, price, image_url, description, stock, category))
            conn.commit()

        flash('Product added successfully.', 'success')
        return redirect(url_for('admin_dashboard'))

    return render_template('admin/add_product.html')


@app.route('/admin/product/edit/<int:product_id>', methods=['GET', 'POST'])
@admin_required
def edit_product(product_id):
    with get_db_connection() as conn:
        if request.method == 'POST':
            name = request.form['name'].strip()
            price = float(request.form['price'])
            description = request.form['description'].strip()
            stock = int(request.form['stock'])
            category = request.form.get('category', 'General').strip() or 'General'

            image_url = request.form.get('current_image')
            if 'image' in request.files:
                file = request.files['image']
                if file and file.filename and allowed_file(file.filename):
                    filename = secure_filename(file.filename)
                    timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
                    filename = f'{timestamp}_{filename}'
                    file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
                    image_url = f'/static/uploads/{filename}'

            raw_url = request.form.get('image_url', '').strip()
            if raw_url:
                image_url = save_image_from_url_or_data(raw_url)

            conn.execute('''
                UPDATE products
                SET name = ?, price = ?, image_url = ?, description = ?, stock = ?, category = ?
                WHERE id = ?
            ''', (name, price, image_url, description, stock, category, product_id))
            conn.commit()

            flash('Product updated successfully.', 'success')
            return redirect(url_for('admin_dashboard'))

        product = conn.execute(
            'SELECT * FROM products WHERE id = ?', (product_id,)
        ).fetchone()
        if not product:
            abort(404)

    return render_template('admin/edit_product.html', product=product)


@app.route('/admin/product/delete/<int:product_id>')
@admin_required
def delete_product(product_id):
    with get_db_connection() as conn:
        conn.execute('DELETE FROM products WHERE id = ?', (product_id,))
        conn.commit()

    flash('Product deleted successfully.', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/order/<order_id>', methods=['GET', 'POST'])
@admin_required
def admin_order_detail(order_id):
    with get_db_connection() as conn:
        if request.method == 'POST':
            new_status = request.form['status']
            new_payment_status = request.form.get('payment_status')
            
            if new_payment_status:
                conn.execute(
                    'UPDATE orders SET status = ?, payment_status = ? WHERE order_id = ?',
                    (new_status, new_payment_status, order_id)
                )
            else:
                conn.execute(
                    'UPDATE orders SET status = ? WHERE order_id = ?',
                    (new_status, order_id)
                )
            conn.commit()
            flash(f'Order {order_id} updated successfully.', 'success')
            return redirect(url_for('admin_order_detail', order_id=order_id))

        order = conn.execute('''
            SELECT o.*, u.username, u.email FROM orders o
            JOIN users u ON o.user_id = u.id
            WHERE o.order_id = ?
        ''', (order_id,)).fetchone()
        if not order:
            flash('Order not found.', 'danger')
            return redirect(url_for('admin_dashboard'))

        order_items = conn.execute(
            'SELECT * FROM order_items WHERE order_id = ?', (order_id,)
        ).fetchall()

    return render_template(
        'admin/order_detail.html', order=order, order_items=order_items
    )


@app.route('/admin/search_order', methods=['POST'])
@admin_required
def search_order():
    order_id = request.form['order_id'].strip()
    return redirect(url_for('admin_order_detail', order_id=order_id))


if __name__ == '__main__':
    init_db()
    app.run(
        host='0.0.0.0',
        port=int(os.environ.get('PORT', 5000)),
        debug=os.environ.get('FLASK_DEBUG', '0') == '1'
    )
