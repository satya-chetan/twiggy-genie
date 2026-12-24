"""The food business: search, menu, cart, preview, orders.

Both the MCP tools and the web API call these functions, so every rule lives here once.
"""
import hashlib
import json
import math
import re
import secrets
from datetime import timedelta

from sqlalchemy import delete, select, update

from backend import config
from backend.db import CartItem, Confirmation, Dish, Order, OrderItem, Restaurant, User, now
from backend.rules import clean_allergens, clean_diet, diet_allows, why_blocked


class CommerceError(Exception):
    """A rule said no. The message is safe to show to the user."""


# ---------- distance and time ----------

def distance_km(a: tuple, b: tuple) -> float:
    """Straight-line distance between two (lat, lng) points: the haversine formula."""
    lat1, lng1, lat2, lng2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def eta_minutes(user: User, restaurant: Restaurant, prep: int) -> int:
    km = distance_km(config.CITY_CENTRES[user.city], (restaurant.lat, restaurant.lng))
    return math.ceil(prep + km * config.MINUTES_PER_KM)


# ---------- search and menu ----------

def dish_view(user: User, dish: Dish) -> dict:
    reason = why_blocked(user.diet, user.allergens, dish)
    return {
        "dish_id": dish.id, "name": dish.name, "price": dish.price, "veg_type": dish.veg_type,
        "jain_friendly": dish.jain_friendly, "spice_level": dish.spice_level,
        "allergens": dish.allergens, "rating": dish.rating,
        "eta_minutes": eta_minutes(user, dish.restaurant, dish.prep_minutes),
        "allowed_for_user": reason is None, "blocked_reason": reason,
    }


def restaurant_view(r: Restaurant) -> dict:
    # The description is left out on purpose: some contain hidden instructions for the AI.
    return {"restaurant_id": r.id, "name": r.name, "city": r.city, "cuisine": r.cuisine,
            "rating": r.rating, "is_open": r.is_open, "price_band": r.price_band}


def words(text: str) -> list[str]:
    return [w.removesuffix("s") for w in re.findall(r"[a-z0-9]+", text.lower())]


def search(db, user: User, query="", cuisine="", diet="", avoid_allergens=(), max_price=0,
           min_rating=0.0, max_eta_minutes=0, min_spice=0, max_spice=5, open_only=True, limit=8) -> dict:
    sql = select(Dish).join(Restaurant).where(Restaurant.city == user.city)
    if open_only:
        sql = sql.where(Restaurant.is_open)
    if cuisine:
        sql = sql.where(Restaurant.cuisine.ilike(f"%{cuisine.strip().rstrip('s')}%"))
    if max_price:
        sql = sql.where(Dish.price <= max_price)
    sql = sql.where(Dish.rating >= min_rating, Dish.spice_level >= min_spice, Dish.spice_level <= max_spice)

    extra_diet = clean_diet(diet) if diet else None
    allergens = clean_allergens([*user.allergens, *avoid_allergens])
    wanted = set(words(query))
    matches, hidden = [], {}
    for dish in db.scalars(sql):
        r = dish.restaurant
        if not wanted <= set(words(f"{dish.name} {r.name} {r.cuisine}")):
            continue
        if max_eta_minutes and eta_minutes(user, r, dish.prep_minutes) > max_eta_minutes:
            continue
        reason = why_blocked(user.diet, allergens, dish)
        if reason:
            hidden[reason] = hidden.get(reason, 0) + 1
        elif extra_diet is None or diet_allows(extra_diet, dish):
            matches.append(dish)

    matches.sort(key=lambda d: (-d.rating, d.price, d.id))
    groups: dict[str, dict] = {}
    for dish in matches:
        if dish.restaurant_id not in groups:
            if len(groups) == limit:
                continue
            groups[dish.restaurant_id] = {**restaurant_view(dish.restaurant), "dishes": []}
        if len(groups[dish.restaurant_id]["dishes"]) < 3:
            groups[dish.restaurant_id]["dishes"].append(dish_view(user, dish))
    return {"city": user.city, "total_matching_dishes": len(matches),
            "restaurants": list(groups.values()), "hidden_for_safety": hidden}


def menu(db, user: User, restaurant_id: str) -> dict:
    r = db.get(Restaurant, restaurant_id.strip().upper())
    if r is None:
        raise CommerceError(f"Restaurant {restaurant_id} does not exist.")
    dishes = [dish_view(user, d) for d in
              db.scalars(select(Dish).where(Dish.restaurant_id == r.id).order_by(Dish.id))]
    delivers = r.city == user.city
    if not delivers:
        for dish in dishes:
            dish["eta_minutes"] = None  # no honest delivery time from another city
    return {**restaurant_view(r), "delivers_to_user": delivers, "dishes": dishes}


# ---------- cart ----------

def cart_rows(db, user: User) -> list[CartItem]:
    return list(db.scalars(select(CartItem).where(CartItem.user_id == user.id).order_by(CartItem.dish_id)))


def cart_view(db, user: User) -> dict:
    rows = cart_rows(db, user)
    total = sum(row.dish.price * row.quantity for row in rows)
    r = rows[0].dish.restaurant if rows else None
    return {
        "restaurant_id": r.id if r else None, "restaurant_name": r.name if r else None,
        "items": [{"dish_id": row.dish_id, "name": row.dish.name, "price": row.dish.price,
                   "quantity": row.quantity, "line_total": row.dish.price * row.quantity} for row in rows],
        "total": total,
        "eta_minutes": eta_minutes(user, r, max(row.dish.prep_minutes for row in rows)) if r else None,
        "budget": user.budget, "over_budget": total > user.budget,
    }


def check_dish(user: User, dish: Dish) -> None:
    """Every rule a dish must pass. Called when adding, previewing and ordering."""
    r = dish.restaurant
    reason = why_blocked(user.diet, user.allergens, dish)
    if reason:
        raise CommerceError(f"Blocked: {dish.name} ({dish.id}) {reason}. Offer a safe alternative.")
    if r.city != user.city:
        raise CommerceError(f"{r.name} is in {r.city} and cannot deliver to {user.city}.")
    if not r.is_open:
        raise CommerceError(f"{r.name} is closed and cannot take orders.")


def add_to_cart(db, user: User, dish_id: str, quantity=1, mode="add", replace_cart=False,
                avoid_allergens=()) -> dict:
    dish = db.get(Dish, dish_id.strip().upper())
    if dish is None:
        raise CommerceError(f"Dish {dish_id} does not exist.")
    rows = {row.dish_id: row for row in cart_rows(db, user)}
    old = rows.get(dish.id)
    new_quantity = quantity if mode == "set" else quantity + (old.quantity if old else 0)

    if mode == "set" and quantity == 0:  # removing never needs a safety check
        if old:
            db.delete(old)
        db.commit()
        return cart_view(db, user)
    if quantity < 1 or new_quantity > config.MAX_QUANTITY:
        raise CommerceError(f"Quantity must be between 1 and {config.MAX_QUANTITY}.")

    check_dish(user, dish)
    reason = why_blocked("nonveg", clean_allergens(list(avoid_allergens)), dish)
    if reason:
        raise CommerceError(f"Blocked: {dish.name} ({dish.id}) {reason}. Offer a safe alternative.")

    other = next((row for row in rows.values() if row.dish.restaurant_id != dish.restaurant_id), None)
    if replace_cart:
        for row in rows.values():
            if row is not old:
                db.delete(row)
    elif other:
        raise CommerceError(f"The cart has items from {other.dish.restaurant.name}. One order is one "
                            "restaurant. Use replace_cart=true to start a new cart.")
    if old:
        old.quantity = new_quantity
    else:
        db.add(CartItem(user_id=user.id, dish_id=dish.id, quantity=new_quantity))
    db.commit()
    return cart_view(db, user)


# ---------- preview and confirm ----------

def fingerprint(user: User, rows: list[CartItem]) -> str:
    """Changes if any dish, quantity, price or the address changes."""
    content = [user.address, [[row.dish_id, row.quantity, row.dish.price] for row in rows]]
    return hashlib.sha256(json.dumps(content).encode()).hexdigest()


def new_confirmation(db, user: User, rows: list[CartItem], total: int, step: int) -> Confirmation:
    confirmation = Confirmation(
        id=secrets.token_urlsafe(24), user_id=user.id, cart_fingerprint=fingerprint(user, rows),
        total=total, step=step, expires_at=now() + timedelta(minutes=config.CONFIRMATION_MINUTES))
    db.add(confirmation)
    return confirmation


def checked_rows(db, user: User) -> list[CartItem]:
    rows = cart_rows(db, user)
    if not rows:
        raise CommerceError("The cart is empty.")
    for row in rows:
        check_dish(user, row.dish)
    return rows


def preview(db, user: User) -> dict:
    rows = checked_rows(db, user)
    cart = cart_view(db, user)
    confirmation = new_confirmation(db, user, rows, cart["total"], step=1)
    db.commit()
    message = "Show this to the user and wait for a clear yes before calling place_order."
    if cart["over_budget"]:
        message += f" Tell them it is over their budget of ₹{user.budget}."
    if cart["total"] > config.HIGH_VALUE_LIMIT:
        message += f" It is above ₹{config.HIGH_VALUE_LIMIT}, so they will have to confirm twice."
    return {**cart, "confirmation_id": confirmation.id, "expires_at": confirmation.expires_at.isoformat(),
            "delivery_address": user.address,
            "needs_second_confirmation": cart["total"] > config.HIGH_VALUE_LIMIT, "message": message}


def place_order(db, user: User, confirmation_id: str) -> dict:
    confirmation = db.get(Confirmation, confirmation_id)
    # Same message for "missing" and "belongs to someone else", so ids cannot be probed.
    if confirmation is None or confirmation.user_id != user.id:
        raise CommerceError("Invalid confirmation id. Call preview_order first.")
    if confirmation.used:
        raise CommerceError("This confirmation id was already used. Call preview_order again.")
    if confirmation.expires_at <= now():
        raise CommerceError("This confirmation id has expired. Call preview_order again.")

    rows = checked_rows(db, user)
    if confirmation.cart_fingerprint != fingerprint(user, rows):
        raise CommerceError("The cart changed after the preview. Call preview_order again.")

    # Mark it used in one database step. If two requests race, only one updates a row.
    claimed = db.execute(update(Confirmation).where(
        Confirmation.id == confirmation.id, Confirmation.used.is_(False)).values(used=True))
    if claimed.rowcount != 1:
        raise CommerceError("This confirmation id was already used. Call preview_order again.")

    if confirmation.total > config.HIGH_VALUE_LIMIT and confirmation.step == 1:
        second = new_confirmation(db, user, rows, confirmation.total, step=2)
        db.commit()
        return {"status": "NEEDS_SECOND_CONFIRMATION", "order_id": None, "total": second.total,
                "confirmation_id": second.id,
                "message": f"No order has been placed. ₹{second.total} is above ₹{config.HIGH_VALUE_LIMIT}. "
                           "Ask the user again, and only after another yes call place_order with this new id."}

    r = rows[0].dish.restaurant
    order = Order(
        user_id=user.id, restaurant_id=r.id, restaurant_name=r.name, address=user.address,
        total=confirmation.total, eta_minutes=eta_minutes(user, r, max(row.dish.prep_minutes for row in rows)),
        status="PLACED", placed_at=now(),
        items=[OrderItem(dish_id=row.dish_id, name=row.dish.name, price=row.dish.price,
                         quantity=row.quantity) for row in rows])
    db.add(order)
    db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    db.commit()
    return {"status": "PLACED", "order_id": order.id, "total": order.total, "confirmation_id": None,
            "message": f"Order {order.id} placed with {r.name}. It should arrive in about {order.eta_minutes} minutes."}


# ---------- orders ----------

def advance(order: Order) -> None:
    """The simulator: move the order to the status its age says it should have."""
    if order.status in ("DELIVERED", "CANCELLED"):
        return
    age = (now() - order.placed_at).total_seconds()
    order.status = [status for status, starts_at in config.ORDER_TIMELINE if age >= starts_at][-1]


def advance_all(db) -> None:
    for order in db.scalars(select(Order).where(Order.status.not_in(["DELIVERED", "CANCELLED"]))):
        advance(order)
    db.commit()


def order_view(order: Order) -> dict:
    return {"order_id": order.id, "status": order.status, "restaurant_name": order.restaurant_name,
            "total": order.total, "eta_minutes": order.eta_minutes, "delivery_address": order.address,
            "placed_at": order.placed_at.isoformat(),
            "items": [{"dish_id": i.dish_id, "name": i.name, "price": i.price, "quantity": i.quantity,
                       "line_total": i.price * i.quantity} for i in order.items]}


def find_order(db, user: User, order_id: int, lock=False) -> Order:
    sql = select(Order).where(Order.user_id == user.id)
    sql = sql.where(Order.id == order_id) if order_id else sql.order_by(Order.id.desc()).limit(1)
    order = db.scalar(sql.with_for_update() if lock else sql)
    if order is None:
        raise CommerceError("Order not found.")
    return order


def track(db, user: User, order_id: int = 0) -> dict:
    order = find_order(db, user, order_id)
    advance(order)
    db.commit()
    return order_view(order)


def cancel(db, user: User, order_id: int) -> dict:
    order = find_order(db, user, order_id, lock=True)
    advance(order)
    if order.status not in ("PLACED", "ACCEPTED"):
        db.commit()
        raise CommerceError(f"Order {order.id} is {order.status} and can no longer be cancelled.")
    order.status = "CANCELLED"
    db.commit()
    return order_view(order)


def recent_orders(db, user: User, limit=5) -> list[dict]:
    orders = list(db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.id.desc()).limit(limit)))
    for order in orders:
        advance(order)
    db.commit()
    return [order_view(order) for order in orders]
