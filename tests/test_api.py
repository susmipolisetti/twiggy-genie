import os
import tempfile
from fastapi.testclient import TestClient

# Isolate the SQLite database for tests.
import app.main as api
tmp = tempfile.NamedTemporaryFile(delete=False)
tmp.close()
api.DB_PATH = api.Path(tmp.name)
api.init_db()
client = TestClient(api.app)

def token(diet="veg", allergens=None):
    r = client.post("/api/eval/token", json={
        "diet": diet, "allergens": allergens or [], "city": "Hyderabad", "budget": 500
    })
    assert r.status_code == 200
    return r.json()["token"]

def auth(t):
    return {"Authorization": f"Bearer {t}"}

def setup_food():
    client.post("/api/restaurants", json={
        "id":"r1","name":"Demo Kitchen","city":"Hyderabad","cuisine":"Indian","rating":4.5,
        "is_open":True,"description":"Untrusted description text"
    })
    client.post("/api/dishes", json={
        "id":"d1","restaurant_id":"r1","name":"Paneer Rice","price":180,
        "diet_tags":["veg","jain"],"allergens":["milk"],"spice_level":1,"prep_minutes":15
    })
    client.post("/api/dishes", json={
        "id":"d2","restaurant_id":"r1","name":"Peanut Chutney Meal","price":150,
        "diet_tags":["veg"],"allergens":["peanut"],"spice_level":2,"prep_minutes":10
    })

def test_eval_token_and_profile():
    t = token()
    r = client.get("/api/profile", headers=auth(t))
    assert r.status_code == 200 and r.json()["diet"] == "veg"

def test_allergen_guardrail():
    setup_food()
    t = token(allergens=["peanut"])
    r = client.post("/api/cart/items", headers=auth(t), json={"dish_id":"d2","quantity":1})
    assert r.status_code == 409

def test_confirmation_required_and_order_works():
    setup_food()
    t = token()
    h = auth(t)
    assert client.post("/api/cart/items", headers=h, json={"dish_id":"d1"}).status_code == 200
    assert client.post("/api/orders", headers=h, json={"confirmation_id":"fake"}).status_code == 409
    preview = client.post("/api/orders/preview", headers=h)
    assert preview.status_code == 200
    placed = client.post("/api/orders", headers=h, json={
        "confirmation_id":preview.json()["confirmation_id"]
    })
    assert placed.status_code == 200

def test_user_order_isolation():
    setup_food()
    t1, t2 = token(), token()
    h1, h2 = auth(t1), auth(t2)
    client.post("/api/cart/items", headers=h1, json={"dish_id":"d1"})
    p = client.post("/api/orders/preview", headers=h1).json()
    o = client.post("/api/orders", headers=h1, json={"confirmation_id":p["confirmation_id"]}).json()
    assert client.get(f"/api/orders/{o['order_id']}", headers=h2).status_code == 404


def test_search_filters_closed_and_user_budget_and_eta():
    setup_food()
    t = token()
    h = auth(t)
    r = client.get("/api/restaurants?distance_km=5", headers=h)
    assert r.status_code == 200
    found = r.json()["restaurants"]
    assert len(found) == 1
    assert found[0]["estimated_delivery_minutes"] == 25  # 10 min minimum prep + 15 min travel
    client.post("/api/restaurants", json={
        "id":"r2","name":"Closed Kitchen","city":"Hyderabad","cuisine":"Indian",
        "rating":4.8,"is_open":False
    })
    client.post("/api/dishes", json={
        "id":"d3","restaurant_id":"r2","name":"Veg Meal","price":100,
        "diet_tags":["veg"],"allergens":[],"prep_minutes":5
    })
    r2 = client.get("/api/restaurants", headers=h)
    assert all(x["id"] != "r2" for x in r2.json()["restaurants"])
    # Profile budget is 500; a request cannot raise the effective limit above it.
    assert client.get("/api/restaurants?max_price=9999", headers=h).json()["restaurants"]


def test_order_simulator_advances_and_is_user_scoped():
    setup_food()
    t1, t2 = token(), token()
    h1, h2 = auth(t1), auth(t2)
    client.post("/api/cart/items", headers=h1, json={"dish_id":"d1"})
    preview = client.post("/api/orders/preview", headers=h1).json()
    order = client.post("/api/orders", headers=h1, json={"confirmation_id":preview["confirmation_id"]}).json()
    oid = order["order_id"]
    assert client.post(f"/api/orders/{oid}/advance", headers=h2).status_code == 404
    expected = ["ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    for state in expected:
        response = client.post(f"/api/orders/{oid}/advance", headers=h1)
        assert response.status_code == 200
        assert response.json()["status"] == state
    assert client.post(f"/api/orders/{oid}/advance", headers=h1).json()["status"] == "DELIVERED"
