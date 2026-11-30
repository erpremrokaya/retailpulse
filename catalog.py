"""Demo stores and products. Replace with a real retailer's catalog via import_csv.py."""

STORES = [
    # name, type, open_hour, close_hour, orders per minute at an average moment, max items per order
    {"name": "Green Basket Grocery", "type": "grocery", "open": 8, "close": 22, "rate": 0.55, "max_items": 6},
    {"name": "Urban Thread Apparel", "type": "fashion", "open": 10, "close": 21, "rate": 0.18, "max_items": 3},
    {"name": "VoltHub Electronics", "type": "electronics", "open": 10, "close": 21, "rate": 0.12, "max_items": 2},
    {"name": "Corner Bean Café", "type": "cafe", "open": 7, "close": 20, "rate": 0.9, "max_items": 4},
]

PRODUCTS = {
    "grocery": [
        ("Organic bananas", "Produce", 1.99), ("Avocados (3)", "Produce", 4.49),
        ("Whole milk 1 gal", "Dairy", 4.29), ("Free-range eggs", "Dairy", 5.99),
        ("Greek yogurt", "Dairy", 1.49), ("Sourdough bread", "Bakery", 5.49),
        ("Chicken breast", "Meat", 9.99), ("Ground beef", "Meat", 7.49),
        ("Cold brew coffee", "Beverages", 3.99), ("Sparkling water 12pk", "Beverages", 6.99),
    ],
    "fashion": [
        ("Graphic tee", "Tops", 24.0), ("Hoodie", "Tops", 48.0),
        ("Slim-fit jeans", "Bottoms", 59.0), ("Chino shorts", "Bottoms", 39.0),
        ("Sneakers", "Shoes", 89.0), ("Summer dress", "Dresses", 64.0),
        ("Denim jacket", "Outerwear", 98.0), ("Leather belt", "Accessories", 29.0),
        ("Baseball cap", "Accessories", 22.0), ("Ankle socks 3pk", "Accessories", 12.0),
    ],
    "electronics": [
        ("Wireless earbuds", "Audio", 79.0), ("Bluetooth speaker", "Audio", 59.0),
        ("Noise-cancelling headphones", "Audio", 249.0), ("Smartwatch", "Wearables", 199.0),
        ("4K monitor", "Computers", 329.0), ("Mechanical keyboard", "Computers", 89.0),
        ("Gaming mouse", "Computers", 49.0), ("USB-C charger", "Accessories", 25.0),
        ("Phone case", "Accessories", 19.0), ("Power bank", "Accessories", 39.0),
    ],
    "cafe": [
        ("Latte", "Coffee", 4.95), ("Cappuccino", "Coffee", 4.75), ("Cold brew", "Coffee", 4.50),
        ("Matcha latte", "Drinks", 5.25), ("Iced tea", "Drinks", 3.25),
        ("Croissant", "Bakery", 3.75), ("Blueberry muffin", "Bakery", 3.50),
        ("Chocolate cookie", "Bakery", 2.75), ("Avocado toast", "Food", 9.50),
        ("Breakfast sandwich", "Food", 8.25),
    ],
}
