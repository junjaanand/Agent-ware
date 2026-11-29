"""
Pricing service — calculates order totals and applies discount codes.
"""

from db import PRODUCTS, DISCOUNTS

PREMIUM_DISCOUNTS = {
    "GOLD15": 0.15,
    "PLATINUM25": 0.25,
}


def apply_discount(price: float, discount: float | str) -> float | None:
    """Apply a fractional discount or discount code (standard or premium) to a unit price.

    Args:
        price: The original unit price.
        discount: Fractional discount (e.g. 0.10 for 10 %) or a discount code.

    Returns:
        The discounted price.
    """
    unit_price = float(price)
    if isinstance(discount, str):
        if discount in DISCOUNTS:
            rate = DISCOUNTS[discount]
            return round(unit_price - (rate * unit_price), 2)
        if discount in PREMIUM_DISCOUNTS:
            rate = PREMIUM_DISCOUNTS[discount]
            return round(unit_price - (rate * unit_price), 2)
        return None
    return round(unit_price - (discount * unit_price), 2)


def calculate_total(items: list[dict], discount_code: str | None = None) -> dict:
    """Calculate the total for a list of order items.

    Each item dict must contain:
        - product_id: str
        - quantity: int

    Args:
        items: List of order-line dicts.
        discount_code: Optional discount code string.

    Returns:
        A dict with ``line_items``, ``subtotal``, ``discount_code``,
        ``discount_amount``, and ``total``.

    Raises:
        ValueError: If items is empty, a product_id is unknown, or quantity < 1.
    """
    if not items:
        raise ValueError("Order must contain at least one item")

    line_items: list[dict] = []
    subtotal = 0.0
    discounted_subtotal = 0.0

    for item in items:
        product_id = item["product_id"]
        quantity = item.get("quantity", 1)

        if product_id not in PRODUCTS:
            raise ValueError(f"Unknown product: {product_id}")
        if quantity < 1:
            raise ValueError(f"Quantity must be >= 1, got {quantity}")

        unit_price = float(PRODUCTS[product_id]["price"])
        effective_price = apply_discount(unit_price, discount_code) if discount_code else unit_price

        raw_line_total = unit_price * float(quantity)
        line_total = effective_price * float(quantity)
        subtotal += raw_line_total
        discounted_subtotal += line_total

        line_items.append({
            "product_id": product_id,
            "name": PRODUCTS[product_id]["name"],
            "unit_price": unit_price,
            "quantity": quantity,
            "line_total": round(line_total, 2),
        })

    discount_amount = round(subtotal - discounted_subtotal, 2)
    total = round(discounted_subtotal, 2)

    return {
        "line_items": line_items,
        "subtotal": round(subtotal, 2),
        "discount_code": discount_code,
        "discount_amount": discount_amount,
        "total": total,
    }
