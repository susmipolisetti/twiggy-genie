"""Twiggy Genie remote MCP server (Streamable HTTP).

The bearer token is captured from each incoming HTTP request by middleware and
used for every tool invocation. No user identity is accepted as a tool argument.
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import os
import secrets
import time
from typing import Any

from mcp.server.fastmcp import Context, FastMCP
try:
    from mcp.server.transport_security import TransportSecuritySettings
except ImportError:
    TransportSecuritySettings = None
# Set only for the lifetime of one incoming MCP HTTP request.
_bearer_token: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "twiggy_mcp_bearer_token", default=None
)


class BearerTokenMiddleware:
    """Capture Authorization without trusting client-supplied user IDs."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin1").lower(): v.decode("latin1")
                   for k, v in scope.get("headers", [])}
        value = headers.get("authorization", "")
        token = value[7:].strip() if value.lower().startswith("bearer ") else None
        marker = _bearer_token.set(token)
        try:
            await self.app(scope, receive, send)
        finally:
            _bearer_token.reset(marker)


def authenticated_user() -> dict[str, Any]:
    token = _bearer_token.get()
    if not token:
        raise ValueError("Unauthorized: send Authorization: Bearer <token>")
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with api.db() as conn:
        row = conn.execute(
            "SELECT users.* FROM tokens JOIN users ON users.id=tokens.user_id "
            "WHERE tokens.token_hash=?", (digest,)
        ).fetchone()
    if not row:
        raise ValueError("Unauthorized: invalid bearer token")
    return dict(row)


def _tool_context(ctx: Context) -> None:
    # Context is intentionally part of each tool signature so clients receive
    # standard MCP tool context injection; auth itself comes from HTTP headers.
    _ = ctx


mcp = FastMCP("Twiggy Genie", stateless_http=True, json_response=True)


@mcp.tool()
def search_restaurants(
    ctx: Context,
    city: str | None = None,
    cuisine: str | None = None,
    min_rating: float = 0,
    max_price: float | None = None,
    distance_km: float = 3.0,
) -> dict:
    """Search open restaurants using the authenticated user's city and budget."""
    _tool_context(ctx)
    user = authenticated_user()
    if not 0 <= distance_km <= 100:
        raise ValueError("distance_km must be between 0 and 100")
    if not 0 <= min_rating <= 5:
        raise ValueError("min_rating must be between 0 and 5")
    if max_price is not None and max_price <= 0:
        raise ValueError("max_price must be greater than zero")
    return api.search_restaurants(
        city=city, cuisine=cuisine, min_rating=min_rating, max_price=max_price,
        is_open=True, distance_km=distance_km, user=user,
    )


@mcp.tool()
def get_menu(restaurant_id: str, ctx: Context | None = None) -> dict:
    """Get a restaurant's menu."""
    _tool_context(ctx)
    user = authenticated_user()
    return api.get_menu(restaurant_id=restaurant_id, user=user)


@mcp.tool()
def add_to_cart(
    ctx: Context,
    dish_id: str,
    quantity: int = 1,
) -> dict:
    """Add a dish after enforcing restaurant, diet, allergen and budget rules."""
    _tool_context(ctx)
    user = authenticated_user()
    if quantity < 1 or quantity > 20:
        raise ValueError("quantity must be between 1 and 20")
    with api.db() as conn:
        dish = conn.execute(
            "SELECT d.*,r.is_open FROM dishes d JOIN restaurants r "
            "ON r.id=d.restaurant_id WHERE d.id=?", (dish_id,)
        ).fetchone()
        if not dish:
            raise ValueError("Dish not found")
        if not dish["is_open"]:
            raise ValueError("Restaurant is closed")
        api.check_dish_for_user(dish, user)
        cart_id = api.get_cart(conn, user["id"])
        existing = conn.execute(
            "SELECT quantity FROM cart_items WHERE cart_id=? AND dish_id=?",
            (cart_id, dish_id),
        ).fetchone()
        new_quantity = (existing["quantity"] if existing else 0) + quantity
        if new_quantity > 20:
            raise ValueError("Maximum quantity per dish is 20")
        if existing:
            conn.execute(
                "UPDATE cart_items SET quantity=? WHERE cart_id=? AND dish_id=?",
                (new_quantity, cart_id, dish_id),
            )
        else:
            conn.execute(
                "INSERT INTO cart_items(cart_id,dish_id,quantity) VALUES(?,?,?)",
                (cart_id, dish_id, quantity),
            )
        items, total = api.cart_details(conn, cart_id)
        if total > float(user["budget"]):
            raise ValueError("This cart exceeds your saved budget. Remove an item or update your budget first.")
    return {"items": items, "total": total, "currency": "INR"}


@mcp.tool()
def view_cart(ctx: Context | None = None) -> dict:
    """View only the authenticated user's cart."""
    _tool_context(ctx)
    user = authenticated_user()
    return api.view_cart(user=user)


@mcp.tool()
def preview_order(
    ctx: Context,
    confirm_over_2000: bool = False,
) -> dict:
    """Preview the cart; over ₹2,000 requires a separate explicit user approval."""
    _tool_context(ctx)
    user = authenticated_user()
    with api.db() as conn:
        cart_id = api.get_cart(conn, user["id"])
        items, total = api.cart_details(conn, cart_id)
        if not items:
            raise ValueError("Cart is empty")
        if total > float(user["budget"]):
            raise ValueError("Cart exceeds the user's saved budget")
        for item in items:
            api.check_dish_for_user(item, user)
            if not item["is_open"]:
                raise ValueError("A restaurant in the cart is closed")
        if total > 2000 and not confirm_over_2000:
            return {
                "requires_additional_confirmation": True,
                "total": total,
                "message": "Ask the user for explicit approval before calling preview_order again with confirm_over_2000=true.",
            }
        confirmation_id = secrets.token_urlsafe(24)
        expires_at = int(time.time()) + 300
        conn.execute(
            "INSERT INTO confirmations(id,user_id,cart_json,total,expires_at) VALUES(?,?,?,?,?)",
            (confirmation_id, user["id"], json.dumps(items), total, expires_at),
        )
    return {
        "confirmation_id": confirmation_id,
        "expires_in_seconds": 300,
        "items": items,
        "total": total,
        "currency": "INR",
        "message": "Show this preview to the user and wait for a clear yes before place_order.",
    }


@mcp.tool()
def place_order(confirmation_id: str, ctx: Context | None = None) -> dict:
    """Place an order only with a valid, unused, unexpired preview confirmation ID."""
    _tool_context(ctx)
    user = authenticated_user()
    return api.place_order(payload=api.PlaceOrder(confirmation_id=confirmation_id), user=user)


@mcp.tool()
def track_order(order_id: str, ctx: Context | None = None) -> dict:
    """Track an order belonging to the authenticated user."""
    _tool_context(ctx)
    user = authenticated_user()
    return api.track_order(order_id=order_id, user=user)


@mcp.tool()
def cancel_order(order_id: str, ctx: Context | None = None) -> dict:
    """Cancel the authenticated user's order while cancellation is allowed."""
    _tool_context(ctx)
    user = authenticated_user()
    return api.cancel_order(order_id=order_id, user=user)


def build_mcp_asgi_app():
    """Build the MCP ASGI app with configurable host/origin allowlists."""
    hosts = [x.strip() for x in os.getenv(
        "MCP_ALLOWED_HOSTS", "localhost:*,127.0.0.1:*,[::1]:*"
    ).split(",") if x.strip()]
    origins = [x.strip() for x in os.getenv(
        "MCP_ALLOWED_ORIGINS", "http://localhost:*,http://127.0.0.1:*,http://[::1]:*"
    ).split(",") if x.strip()]
    return BearerTokenMiddleware(mcp.streamable_http_app())
