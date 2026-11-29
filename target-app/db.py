"""
In-memory database for the e-commerce microservice.
Stores products, discount codes, and orders as simple dictionaries.
"""

# ---------------------------------------------------------------------------
# Product catalog
# ---------------------------------------------------------------------------
PRODUCTS = {
    "PROD-001": {"id": "PROD-001", "name": "Wireless Mouse", "price": 29.99, "stock": 150},
    "PROD-002": {"id": "PROD-002", "name": "Mechanical Keyboard", "price": 89.99, "stock": 75},
    "PROD-003": {"id": "PROD-003", "name": "USB-C Hub", "price": 49.99, "stock": 200},
    "PROD-004": {"id": "PROD-004", "name": "27\" Monitor", "price": 349.99, "stock": 30},
    "PROD-005": {"id": "PROD-005", "name": "Webcam HD", "price": 59.99, "stock": 120},
}

# ---------------------------------------------------------------------------
# Discount codes  (code -> fractional discount, e.g. 0.10 = 10 %)
# ---------------------------------------------------------------------------
DISCOUNTS = {
    "SAVE10": 0.10,
    "SAVE20": 0.20,
    "HALF": 0.50,
}

# ---------------------------------------------------------------------------
# Orders store  (order_id -> order dict)
# ---------------------------------------------------------------------------
ORDERS: dict[str, dict] = {
    "ORD-0001": {
        "order_id": "ORD-0001",
        "status": "confirmed",
        "created_at": "2026-11-29T08:00:00+00:00",
        "line_items": [
            {
                "product_id": "PROD-001",
                "name": "Wireless Mouse",
                "unit_price": 29.99,
                "quantity": 2,
                "line_total": 59.98,
            }
        ],
        "subtotal": 59.98,
        "discount_code": None,
        "discount_amount": 0.0,
        "total": 59.98,
    }
}

_order_counter = 1


def next_order_id() -> str:
    """Generate a sequential order ID."""
    global _order_counter
    _order_counter += 1
    return f"ORD-{_order_counter:04d}"


def reset():
    """Reset the in-memory stores (useful for tests)."""
    global _order_counter
    ORDERS.clear()
    _order_counter = 0
