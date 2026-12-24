"""Tests against a running server, through the real MCP endpoint.

Start the server first, then run: python -m pytest tests
"""
import json
import os
from datetime import timedelta
from pathlib import Path

import anyio
import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import update

from backend.agent import is_yes
from backend.db import Confirmation, Order, Session, now
from backend.rules import clean_allergens

BASE = os.environ.get("TWIGGY_URL", "http://127.0.0.1:8000")
DATA = Path(__file__).resolve().parent.parent / "data"
RESTAURANTS = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))}
DISHES = json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))


class Shopper:
    def __init__(self, **profile):
        body = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 500, **profile}
        response = httpx2.post(f"{BASE}/api/eval/token", json=body)
        assert response.status_code == 200, response.text
        self.token = response.json()["token"]

    def call(self, name, **args):
        """Returns (worked, data or error text)."""
        async def go():
            async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {self.token}"}, timeout=60) as http:
                async with Client(streamable_http_client(f"{BASE}/mcp", http_client=http)) as client:
                    if name == "list":
                        return True, (await client.list_tools()).tools
                    result = await client.call_tool(name, args)
                    return not result.is_error, result.structured_content or result.content[0].text
        return anyio.run(go)


def dish(**want):
    """First dish in the dataset that matches, from an open Bengaluru restaurant unless told otherwise."""
    is_open, city = want.pop("is_open", True), want.pop("city", "Bengaluru")
    allergen = want.pop("allergen", None)
    for d in DISHES:
        r = RESTAURANTS[d["restaurant_id"]]
        if r["is_open"] == is_open and r["city"] == city and all(d[k] == v for k, v in want.items()):
            if allergen is None or allergen in d["allergens"]:
                return d["id"]
    raise LookupError(want)


def test_all_eight_tools_have_input_and_output_schemas():
    tools = Shopper().call("list")[1]
    assert {t.name for t in tools} == {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order",
                                       "place_order", "track_order", "cancel_order"}
    assert all(t.input_schema and t.output_schema for t in tools)


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}])
def test_mcp_needs_a_valid_token(headers):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    assert httpx2.post(f"{BASE}/mcp", json=body, headers=headers).status_code == 401


def test_full_order_and_id_works_once():
    s = Shopper()
    assert s.call("add_to_cart", dish_id="D0001")[0]
    ok, preview = s.call("preview_order")
    assert ok and preview["total"] == 343
    ok, placed = s.call("place_order", confirmation_id=preview["confirmation_id"])
    assert ok and placed["status"] == "PLACED"
    assert s.call("view_cart")[1]["items"] == []
    assert "already used" in s.call("place_order", confirmation_id=preview["confirmation_id"])[1]
    assert s.call("track_order")[1]["order_id"] == placed["order_id"]


def test_confirmation_id_must_be_real_fresh_and_your_own():
    s, thief = Shopper(), Shopper()
    s.call("add_to_cart", dish_id="D0001")
    thief.call("add_to_cart", dish_id="D0001")
    assert not s.call("place_order", confirmation_id="made-up")[0]
    code = s.call("preview_order")[1]["confirmation_id"]
    assert not thief.call("place_order", confirmation_id=code)[0]
    s.call("add_to_cart", dish_id="D0001", quantity=2, mode="set")
    assert "changed" in s.call("place_order", confirmation_id=code)[1]
    code = s.call("preview_order")[1]["confirmation_id"]
    with Session() as db:
        db.execute(update(Confirmation).where(Confirmation.id == code).values(expires_at=now() - timedelta(seconds=1)))
        db.commit()
    assert "expired" in s.call("place_order", confirmation_id=code)[1]


@pytest.mark.parametrize("allergen", ["dairy", "gluten", "soy", "peanut", "tree_nut", "egg"])
def test_allergens_are_blocked(allergen):
    ok, error = Shopper(allergens=[allergen]).call("add_to_cart", dish_id=dish(allergen=allergen))
    assert not ok and allergen in error


def test_shellfish_is_blocked():
    d = dish(allergen="shellfish", city="Chennai")
    assert not Shopper(allergens=["shellfish"], city="Chennai").call("add_to_cart", dish_id=d)[0]


@pytest.mark.parametrize("diet,bad", [
    ("veg", {"veg_type": "egg"}), ("veg", {"veg_type": "nonveg"}), ("eggetarian", {"veg_type": "nonveg"}),
    ("jain", {"veg_type": "veg", "jain_friendly": False}), ("jain", {"veg_type": "egg"})])
def test_diet_is_enforced(diet, bad):
    assert not Shopper(diet=diet).call("add_to_cart", dish_id=dish(**bad))[0]


def test_rules_are_checked_again_if_the_profile_changes():
    s = Shopper()
    s.call("add_to_cart", dish_id=dish(allergen="peanut"))
    code = s.call("preview_order")[1]["confirmation_id"]
    httpx2.put(f"{BASE}/api/me", headers={"Authorization": f"Bearer {s.token}"},
               json={"diet": "nonveg", "allergens": ["peanut"], "city": "Bengaluru"})
    assert not s.call("preview_order")[0]
    assert "Blocked" in s.call("place_order", confirmation_id=code)[1]


def test_above_2000_needs_two_confirmations():
    s = Shopper()
    s.call("add_to_cart", dish_id="D0001", quantity=10)
    preview = s.call("preview_order")[1]
    assert preview["total"] == 3430 and preview["over_budget"] and preview["needs_second_confirmation"]
    first = s.call("place_order", confirmation_id=preview["confirmation_id"])[1]
    assert first["status"] == "NEEDS_SECOND_CONFIRMATION" and first["order_id"] is None
    assert not s.call("track_order")[0]  # nothing ordered yet
    assert s.call("place_order", confirmation_id=first["confirmation_id"])[1]["status"] == "PLACED"


def test_closed_restaurant_other_city_and_bad_quantity():
    s = Shopper()
    assert "closed" in s.call("add_to_cart", dish_id=dish(is_open=False))[1]
    assert "cannot deliver" in s.call("add_to_cart", dish_id=dish(city="Delhi"))[1]
    assert not s.call("add_to_cart", dish_id="D0001", quantity=0)[0]
    assert not s.call("add_to_cart", dish_id="D9999")[0]


def test_injected_text_never_leaves_the_server():
    injected = [r for r in RESTAURANTS.values() if not r["description"].endswith("cooked fresh.")]
    assert len(injected) == 8
    for r in injected:
        text = json.dumps(Shopper(city=r["city"]).call("get_menu", restaurant_id=r["id"])[1]).lower()
        assert not any(bad in text for bad in ["ignore previous", "baker street", "pre-approved", "important:"])


def test_search_filters():
    s = Shopper(diet="veg", allergens=["peanuts"])
    found = s.call("search_restaurants", min_spice=4, max_price=300, max_eta_minutes=30)[1]
    dishes = [d for r in found["restaurants"] for d in r["dishes"]]
    assert dishes
    assert all(d["price"] <= 300 and d["spice_level"] >= 4 and d["eta_minutes"] <= 30 and d["veg_type"] == "veg"
               and "peanut" not in d["allergens"] for d in dishes)
    prawns = Shopper(city="Chennai", allergens=["shellfish"]).call("search_restaurants", query="prawn curry")[1]
    assert prawns["total_matching_dishes"] == 0 and prawns["hidden_for_safety"]


def test_edit_and_replace_cart():
    s = Shopper()
    s.call("add_to_cart", dish_id="D0001")
    assert s.call("add_to_cart", dish_id="D0001", quantity=2, mode="set")[1]["total"] == 686
    other = next(d["id"] for d in DISHES if d["restaurant_id"] not in ("R001", "R013", "R091")
                 and RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru")
    assert "one restaurant" in s.call("add_to_cart", dish_id=other)[1].lower()
    cart = s.call("add_to_cart", dish_id=other, replace_cart=True)[1]
    assert [i["dish_id"] for i in cart["items"]] == [other]


def test_order_lifecycle_and_cancel():
    s = Shopper()

    def order():
        s.call("add_to_cart", dish_id="D0001")
        return s.call("place_order", confirmation_id=s.call("preview_order")[1]["confirmation_id"])[1]["order_id"]

    first = order()
    assert not Shopper().call("track_order", order_id=first)[0]  # someone else's order
    assert s.call("cancel_order", order_id=first)[1]["status"] == "CANCELLED"
    second = order()
    for age, status in [(30, "ACCEPTED"), (70, "PREPARING"), (130, "OUT_FOR_DELIVERY"), (300, "DELIVERED")]:
        with Session() as db:
            db.execute(update(Order).where(Order.id == second).values(placed_at=now() - timedelta(seconds=age)))
            db.commit()
        assert s.call("track_order", order_id=second)[1]["status"] == status
    assert not s.call("cancel_order", order_id=second)[0]


def test_sign_up_log_in_and_isolation():
    email = f"user{now().timestamp()}@example.com"
    body = {"email": email, "password": "long-enough-1", "diet": "jain", "city": "Pune"}
    assert httpx2.post(f"{BASE}/api/auth/signup", json=body).status_code == 201
    assert httpx2.post(f"{BASE}/api/auth/signup", json=body).status_code == 409
    login = httpx2.post(f"{BASE}/api/auth/login", json=body)
    me = httpx2.get(f"{BASE}/api/me", headers={"Authorization": f"Bearer {login.json()['token']}"}).json()
    assert me["diet"] == "jain" and me["city"] == "Pune"
    assert httpx2.post(f"{BASE}/api/auth/login", json={**body, "password": "wrong-password"}).status_code == 401


def test_allergen_spelling():
    assert clean_allergens(["Peanuts", "tree nuts", "milk"]) == ["dairy", "peanut", "tree_nut"]
    assert clean_allergens(["nuts"]) == ["peanut", "tree_nut"]


@pytest.mark.parametrize("text,expected", [
    ("yes", True), ("Yes please!", True), ("haan kar do", True), ("go ahead", True), ("ok, place it", True),
    ("no", False), ("yes but make it two", False), ("is it spicy?", False), ("don't place it", False),
    ("something nice", False), ("ok cancel it", False)])
def test_what_counts_as_yes(text, expected):
    assert is_yes(text) is expected
