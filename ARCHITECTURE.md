# Architecture — Twiggy Genie

## Components

### 1. Commerce API
- Built using Python and FastAPI.
- Handles restaurant search, menus, carts, and orders.
- Manages order confirmation before placement.
- Supports order tracking and cancellation.

### 2. MCP Server
- Provides tools for restaurant search and order management.
- Uses typed tool inputs.
- Connects MCP operations with the Commerce API.
- Treats restaurant and menu descriptions as untrusted data.

### 3. Frontend
- Built using HTML, CSS, and JavaScript.
- Connects to the backend API.
- Displays restaurants, menus, cart, and order details.
- Shows order status and Genie activity.

## Order Flow

1. User searches for restaurants.
2. User selects dishes and adds them to the cart.
3. User previews the order.
4. The system generates a confirmation ID.
5. User confirms the order.
6. The API places the order.
7. User can track or cancel the order.

## Order Lifecycle

PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED

CANCELLED is a terminal state.

## Technology Stack

- Python
- FastAPI
- MCP
- HTML
- CSS
- JavaScript
- SQLite

## Current Status

The local REST-based ordering flow has been tested with sample restaurant data. Remote MCP client integration, complete guardrail testing, and production deployment still require validation.
