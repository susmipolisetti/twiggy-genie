"""
Dataset import helper.

The official file schema has not been provided in this workspace. This script
accepts normalized JSON arrays only; inspect the official files and map fields
before using it. It deliberately does not fabricate seed records.
"""
import json
import sys
from pathlib import Path
try:
    from .main import RestaurantIn, DishIn, upsert_restaurant, upsert_dish
except ImportError:  # Support direct execution: python app/import_dataset.py ...
    from app.main import RestaurantIn, DishIn, upsert_restaurant, upsert_dish

def main(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    restaurants = data.get("restaurants", [])
    dishes = data.get("dishes", [])
    for row in restaurants:
        upsert_restaurant(RestaurantIn(**row))
    for row in dishes:
        upsert_dish(DishIn(**row))
    print(f"Imported {len(restaurants)} restaurants and {len(dishes)} dishes.")

if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python import_dataset.py normalized_dataset.json")
    main(sys.argv[1])
