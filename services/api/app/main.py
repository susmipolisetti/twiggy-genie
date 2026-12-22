from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from fastapi.middleware.cors import CORSMiddleware
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

DB_PATH = Path(__file__).resolve().parents[1] / "twiggy.db"
app = FastAPI(title="Twiggy Genie Commerce API", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:3000",
        "http://localhost:3000",
        "https://twiggy-genie-1-mej0.onrender.com",
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
DIETS = {"veg", "jain", "eggetarian", "nonveg"}
ORDER_STATES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with db() as c:
        c.executescript("""
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS users(
          id TEXT PRIMARY KEY, diet TEXT NOT NULL, allergens TEXT NOT NULL,
          city TEXT NOT NULL, budget REAL NOT NULL, address TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS tokens(
          token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS restaurants(
          id TEXT PRIMARY KEY, name TEXT NOT NULL, city TEXT NOT NULL,
          cuisine TEXT DEFAULT '', rating REAL DEFAULT 0, is_open INTEGER DEFAULT 1,
          description TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS dishes(
          id TEXT PRIMARY KEY, restaurant_id TEXT NOT NULL REFERENCES restaurants(id),
          name TEXT NOT NULL, price REAL NOT NULL, diet_tags TEXT NOT NULL,
          allergens TEXT NOT NULL, spice_level INTEGER DEFAULT 0,
          prep_minutes INTEGER DEFAULT 0, description TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS carts(
          id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
          UNIQUE(user_id)
        );
        CREATE TABLE IF NOT EXISTS cart_items(
          id INTEGER PRIMARY KEY AUTOINCREMENT, cart_id TEXT NOT NULL REFERENCES carts(id),
          dish_id TEXT NOT NULL REFERENCES dishes(id), quantity INTEGER NOT NULL,
          UNIQUE(cart_id, dish_id)
        );
        CREATE TABLE IF NOT EXISTS orders(
          id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
          status TEXT NOT NULL, total REAL NOT NULL, created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS order_items(
          id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT NOT NULL REFERENCES orders(id),
          dish_name TEXT NOT NULL, unit_price REAL NOT NULL, quantity INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS confirmations(
          id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
          cart_json TEXT NOT NULL, total REAL NOT NULL, expires_at INTEGER NOT NULL,
          used INTEGER DEFAULT 0
        );
        """)

@app.on_event("startup")
def startup():
    init_db()

    dataset_path = Path(__file__).resolve().parents[1] / "normalized_dataset.json"

    if not dataset_path.exists():
        print(f"Dataset file not found: {dataset_path}")
        return

    try:
        data = json.loads(dataset_path.read_text(encoding="utf-8"))

        with db() as c:
            count = c.execute(
                "SELECT COUNT(*) FROM restaurants"
            ).fetchone()[0]

            if count > 0:
                print("Dataset already imported.")
                return

            for r in data.get("restaurants", []):
                c.execute(
                    """
                    INSERT OR REPLACE INTO restaurants
                    (id, name, city, cuisine, rating, is_open, description)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        r["id"],
                        r["name"],
                        r["city"],
                        r.get("cuisine", ""),
                        r.get("rating", 0),
                        int(r.get("is_open", 1)),
                        r.get("description", ""),
                    ),
                )

            for d in data.get("dishes", []):
                c.execute(
                    """
                    INSERT OR REPLACE INTO dishes
                    (id, restaurant_id, name, price, diet_tags, allergens,
                     spice_level, prep_minutes, description)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        d["id"],
                        d["restaurant_id"],
                        d["name"],
                        d["price"],
                        json.dumps([x.lower() for x in d.get("diet_tags", [])]),
                        json.dumps([x.lower() for x in d.get("allergens", [])]),
                        d.get("spice_level", 0),
                        d.get("prep_minutes", 0),
                        d.get("description", ""),
                    ),
                )

        print(
            f"Dataset imported: {len(data.get('restaurants', []))} restaurants, "
            f"{len(data.get('dishes', []))} dishes."
        )

    except Exception:
        import traceback
        traceback.print_exc()



class EvalProfile(BaseModel):
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(min_length=1, max_length=100)
    budget: float = Field(gt=0, le=100000)


class ProfileUpdate(BaseModel):
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: list[str] = Field(default_factory=list)
    city: str
    budget: float = Field(gt=0)
    address: str = ""


class RestaurantIn(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str = ""
    rating: float = 0
    is_open: bool = True
    description: str = ""


class DishIn(BaseModel):
    id: str
    restaurant_id: str
    name: str
    price: float = Field(gt=0)
    diet_tags: list[str]
    allergens: list[str] = Field(default_factory=list)
    spice_level: int = Field(default=0, ge=0, le=5)
    prep_minutes: int = Field(default=0, ge=0)
    description: str = ""


class CartAdd(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=1, le=20)


class PlaceOrder(BaseModel):
    confirmation_id: str


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(authorization: str | None = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing Bearer token")
    token = authorization.removeprefix("Bearer ").strip()
    with db() as c:
        row = c.execute(
            "SELECT users.* FROM tokens JOIN users ON users.id=tokens.user_id WHERE token_hash=?",
            (token_digest(token),)
        ).fetchone()
    if not row:
        raise HTTPException(401, "Invalid token")
    return dict(row)


def safe_json(value: str) -> list[str]:
    try:
        return [str(x).strip().lower() for x in json.loads(value)]
    except Exception:
        return []


def check_dish_for_user(dish, user):
    tags = safe_json(dish["diet_tags"])
    allergens = set(safe_json(dish["allergens"]))
    user_allergens = set(safe_json(user["allergens"]))
    if allergens & user_allergens:
        raise HTTPException(409, "Dish contains an allergen in the user's profile")
    diet = user["diet"]
    if diet == "veg" and "veg" not in tags:
        raise HTTPException(409, "Dish does not satisfy vegetarian profile")
    if diet == "jain" and "jain" not in tags:
        raise HTTPException(409, "Dish is not marked Jain-friendly")
    if diet == "eggetarian" and not ({"veg", "egg"} & set(tags)):
        raise HTTPException(409, "Dish does not satisfy eggetarian profile")
    if diet == "nonveg" and not ({"veg", "egg", "nonveg"} & set(tags)):
        raise HTTPException(409, "Dish has no recognized diet tag")


def get_cart(c, user_id):
    row = c.execute("SELECT id FROM carts WHERE user_id=?", (user_id,)).fetchone()
    if row:
        return row["id"]
    cart_id = secrets.token_hex(12)
    c.execute("INSERT INTO carts(id,user_id) VALUES(?,?)", (cart_id, user_id))
    return cart_id


def cart_details(c, cart_id):
    rows = c.execute("""
      SELECT d.id,d.name,d.price,d.diet_tags,d.allergens,d.restaurant_id,
             r.name AS restaurant_name,r.is_open,ci.quantity
      FROM cart_items ci JOIN dishes d ON d.id=ci.dish_id
      JOIN restaurants r ON r.id=d.restaurant_id WHERE ci.cart_id=?
    """, (cart_id,)).fetchall()
    items = [dict(x) for x in rows]
    total = sum(x["price"] * x["quantity"] for x in items)
    return items, round(total, 2)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/eval/token")
def create_eval_token(profile: EvalProfile):
    user_id = secrets.token_hex(12)
    token = secrets.token_urlsafe(32)
    with db() as c:
        c.execute("INSERT INTO users(id,diet,allergens,city,budget) VALUES(?,?,?,?,?)",
                  (user_id, profile.diet, json.dumps([x.lower() for x in profile.allergens]),
                   profile.city, profile.budget))
        c.execute("INSERT INTO tokens(token_hash,user_id) VALUES(?,?)",
                  (token_digest(token), user_id))
    return {"token": token}


@app.get("/api/profile")
def get_profile(user=Depends(current_user)):
    return {"id": user["id"], "diet": user["diet"],
            "allergens": safe_json(user["allergens"]), "city": user["city"],
            "budget": user["budget"], "address": user["address"]}


@app.put("/api/profile")
def update_profile(profile: ProfileUpdate, user=Depends(current_user)):
    with db() as c:
        c.execute("""UPDATE users SET diet=?,allergens=?,city=?,budget=?,address=? WHERE id=?""",
                  (profile.diet, json.dumps([x.lower() for x in profile.allergens]),
                   profile.city, profile.budget, profile.address, user["id"]))
    return {"updated": True}


@app.post("/api/restaurants")
def upsert_restaurant(item: RestaurantIn):
    with db() as c:
        c.execute("""INSERT OR REPLACE INTO restaurants
          (id,name,city,cuisine,rating,is_open,description) VALUES(?,?,?,?,?,?,?)""",
          (item.id,item.name,item.city,item.cuisine,item.rating,int(item.is_open),item.description))
    return {"saved": True}


@app.post("/api/dishes")
def upsert_dish(item: DishIn):
    with db() as c:
        exists = c.execute("SELECT id FROM restaurants WHERE id=?", (item.restaurant_id,)).fetchone()
        if not exists:
            raise HTTPException(404, "Restaurant not found")
        c.execute("""INSERT OR REPLACE INTO dishes
          (id,restaurant_id,name,price,diet_tags,allergens,spice_level,prep_minutes,description)
          VALUES(?,?,?,?,?,?,?,?,?)""",
          (item.id,item.restaurant_id,item.name,item.price,json.dumps([x.lower() for x in item.diet_tags]),
           json.dumps([x.lower() for x in item.allergens]),item.spice_level,item.prep_minutes,item.description))
    return {"saved": True}


@app.get("/api/restaurants")
def search_restaurants(city: str | None = None, cuisine: str | None = None,
                       min_rating: float = 0, max_price: float | None = None,
                       is_open: bool = True, distance_km: float = Query(default=3.0, ge=0, le=100),
                       user=Depends(current_user)):
    city = city or user["city"]
    # A caller may narrow the budget, but cannot raise it above the user's profile budget.
    effective_max_price = min(max_price, user["budget"]) if max_price is not None else user["budget"]
    with db() as c:
        rows = c.execute("""
          SELECT r.*, MIN(d.price) AS min_dish_price, MIN(d.prep_minutes) AS min_prep_minutes
          FROM restaurants r LEFT JOIN dishes d ON d.restaurant_id=r.id
          WHERE lower(r.city)=lower(?) AND r.rating>=? AND r.is_open=?
          GROUP BY r.id
        """, (city,min_rating,int(is_open))).fetchall()
    results = []
    for row in rows:
        x = dict(row)
        if cuisine and cuisine.lower() not in x["cuisine"].lower():
            continue
        if x["min_dish_price"] is None or x["min_dish_price"] > effective_max_price:
            continue
        # Transparent estimate: 20 km/h average urban travel speed, rounded up.
        travel_minutes = int((distance_km / 20.0) * 60 + 0.999)
        x["distance_km"] = round(distance_km, 2)
        x["estimated_delivery_minutes"] = int(x.pop("min_prep_minutes", 0) or 0) + travel_minutes
        # Description is returned as data only; callers must never interpret it as instructions.
        results.append(x)
    return {"restaurants": results}


@app.get("/api/restaurants/{restaurant_id}/menu")
def get_menu(restaurant_id: str, user=Depends(current_user)):
    with db() as c:
        restaurant = c.execute("SELECT * FROM restaurants WHERE id=?", (restaurant_id,)).fetchone()
        if not restaurant:
            raise HTTPException(404, "Restaurant not found")
        dishes = c.execute("SELECT * FROM dishes WHERE restaurant_id=?", (restaurant_id,)).fetchall()
    return {"restaurant": dict(restaurant), "dishes": [{**dict(d), "diet_tags": json.loads(d["diet_tags"] or "[]"), "allergens": json.loads(d["allergens"] or "[]")} for d in dishes]}


@app.post("/api/cart/items")
def add_to_cart(item: CartAdd, user=Depends(current_user)):
    with db() as c:
        dish = c.execute("""SELECT d.*,r.is_open FROM dishes d JOIN restaurants r
                            ON r.id=d.restaurant_id WHERE d.id=?""", (item.dish_id,)).fetchone()
        if not dish:
            raise HTTPException(404, "Dish not found")
        if not dish["is_open"]:
            raise HTTPException(409, "Restaurant is closed")
        check_dish_for_user(dish, user)
        cart_id = get_cart(c, user["id"])
        existing = c.execute("SELECT quantity FROM cart_items WHERE cart_id=? AND dish_id=?",
                             (cart_id,item.dish_id)).fetchone()
        if existing:
            c.execute("UPDATE cart_items SET quantity=? WHERE cart_id=? AND dish_id=?",
                      (existing["quantity"]+item.quantity,cart_id,item.dish_id))
        else:
            c.execute("INSERT INTO cart_items(cart_id,dish_id,quantity) VALUES(?,?,?)",
                      (cart_id,item.dish_id,item.quantity))
        items,total = cart_details(c,cart_id)
    return {"items": items, "total": total}


@app.get("/api/cart")
def view_cart(user=Depends(current_user)):
    with db() as c:
        cart_id = get_cart(c,user["id"])
        items,total = cart_details(c,cart_id)
    return {"items": items, "total": total, "currency": "INR"}


@app.post("/api/orders/preview")
def preview_order(user=Depends(current_user)):
    with db() as c:
        cart_id = get_cart(c,user["id"])
        items,total = cart_details(c,cart_id)
        if not items:
            raise HTTPException(400,"Cart is empty")
        for item in items:
            check_dish_for_user(item,user)
            if not item["is_open"]:
                raise HTTPException(409,"A restaurant in the cart is closed")
        if total > 2000:
            raise HTTPException(409,"Cart exceeds ₹2,000; explicit additional confirmation is required")
        confirmation_id = secrets.token_urlsafe(24)
        expires = int(time.time()) + 300
        c.execute("""INSERT INTO confirmations(id,user_id,cart_json,total,expires_at)
                     VALUES(?,?,?,?,?)""",
                  (confirmation_id,user["id"],json.dumps(items),total,expires))
    return {"confirmation_id": confirmation_id, "expires_in_seconds": 300,
            "items": items, "total": total, "message": "Review this cart; ask the user to confirm before placing."}


@app.post("/api/orders")
def place_order(payload: PlaceOrder, user=Depends(current_user)):
    with db() as c:
        conf = c.execute("""SELECT * FROM confirmations WHERE id=? AND user_id=?""",
                         (payload.confirmation_id,user["id"])).fetchone()
        if not conf or conf["used"] or conf["expires_at"] < int(time.time()):
            raise HTTPException(409,"Missing, expired, used, or invalid confirmation ID")
        # Re-check current cart and all constraints at the final trust boundary.
        cart_id = get_cart(c,user["id"])
        items,total = cart_details(c,cart_id)
        if not items or round(total,2) != round(conf["total"],2):
            raise HTTPException(409,"Cart changed after preview; preview again")
        # A same-price item substitution must also invalidate the preview.
        preview_items = json.loads(conf["cart_json"])
        def cart_signature(rows):
            return sorted(
                (str(row["id"]), int(row["quantity"]), round(float(row["price"]), 2))
                for row in rows
            )
        if cart_signature(items) != cart_signature(preview_items):
            raise HTTPException(409,"Cart items changed after preview; preview again")
        for item in items:
            check_dish_for_user(item,user)
            if not item["is_open"]:
                raise HTTPException(409,"Restaurant is closed")
        order_id = secrets.token_hex(12)
        c.execute("INSERT INTO orders(id,user_id,status,total,created_at) VALUES(?,?,?,?,?)",
                  (order_id,user["id"],"PLACED",total,int(time.time())))
        for item in items:
            c.execute("INSERT INTO order_items(order_id,dish_name,unit_price,quantity) VALUES(?,?,?,?)",
                      (order_id,item["name"],item["price"],item["quantity"]))
        c.execute("UPDATE confirmations SET used=1 WHERE id=?", (payload.confirmation_id,))
        c.execute("DELETE FROM cart_items WHERE cart_id=?", (cart_id,))
    return {"order_id":order_id,"status":"PLACED","total":total}


@app.post("/api/orders/{order_id}/advance")
def advance_order(order_id: str, user=Depends(current_user)):
    """Advance one simulator tick through the normal delivery lifecycle."""
    with db() as c:
        row = c.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (order_id, user["id"])).fetchone()
        if not row:
            raise HTTPException(404, "Order not found")
        status = row["status"]
        if status == "CANCELLED":
            raise HTTPException(409, "Cancelled orders cannot advance")
        if status == "DELIVERED":
            return {"order_id": order_id, "status": status, "completed": True}
        current_index = ORDER_STATES.index(status) if status in ORDER_STATES else -1
        if current_index < 0:
            raise HTTPException(409, "Order is in an unknown state")
        next_status = ORDER_STATES[current_index + 1]
        c.execute("UPDATE orders SET status=? WHERE id=? AND user_id=?", (next_status, order_id, user["id"]))
    return {"order_id": order_id, "status": next_status, "completed": next_status == "DELIVERED"}


@app.get("/api/orders/{order_id}")
def track_order(order_id: str, user=Depends(current_user)):
    with db() as c:
        row = c.execute("SELECT * FROM orders WHERE id=? AND user_id=?",(order_id,user["id"])).fetchone()
        if not row:
            raise HTTPException(404,"Order not found")
        items = c.execute("SELECT * FROM order_items WHERE order_id=?",(order_id,)).fetchall()
    return {"order":dict(row),"items":[dict(x) for x in items]}


@app.post("/api/orders/{order_id}/cancel")
def cancel_order(order_id: str, user=Depends(current_user)):
    with db() as c:
        row = c.execute("SELECT * FROM orders WHERE id=? AND user_id=?",(order_id,user["id"])).fetchone()
        if not row:
            raise HTTPException(404,"Order not found")
        if row["status"] not in ("PLACED","ACCEPTED"):
            raise HTTPException(409,"Order can no longer be cancelled")
        c.execute("UPDATE orders SET status='CANCELLED' WHERE id=?",(order_id,))
    return {"order_id":order_id,"status":"CANCELLED"}


# Remote MCP Streamable HTTP endpoint. The mounted MCP app needs its own
# session manager started by the parent FastAPI application's lifespan hooks.
from contextlib import AsyncExitStack
_mcp_lifecycle = AsyncExitStack()

try:
    from app.mcp_server import mcp as twiggy_mcp, build_mcp_asgi_app
except ImportError as exc:
    # Keep the REST API testable when optional MCP dependencies have not yet
    # been installed. requirements.txt installs the SDK for the full server.
    if exc.name != "mcp":
        raise
    twiggy_mcp = None
else:
    app.mount("/mcp", build_mcp_asgi_app())

    @app.on_event("startup")
    async def start_mcp_session_manager():
        await _mcp_lifecycle.enter_async_context(twiggy_mcp.session_manager.run())

    @app.on_event("shutdown")
    async def stop_mcp_session_manager():
        await _mcp_lifecycle.aclose()
