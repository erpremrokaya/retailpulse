"""Create fake, paid test orders in your Square SANDBOX so square_sync.py has data to import.

Usage:
    python square_test_orders.py              # 20 orders
    python square_test_orders.py --count 50

Refuses to run against production. Uses Square's test card (cnon:card-nonce-ok), so no real money moves.
"""
import argparse
import random
import uuid

from square_client import SquareClient, SquareError

MENU = [
    ("Latte", 495), ("Cappuccino", 475), ("Cold brew", 450), ("Matcha latte", 525),
    ("Croissant", 375), ("Blueberry muffin", 350), ("Avocado toast", 950), ("Breakfast sandwich", 825),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=20)
    args = ap.parse_args()
    try:
        client = SquareClient()
        if client.env != "sandbox":
            raise SystemExit("Safety stop: test orders can only be created with SQUARE_ENV=sandbox.")
        loc = client.list_locations()[0]
        currency = loc.get("currency", "USD")
        print(f"Creating {args.count} test orders at '{loc.get('name')}' ({loc['id']})…")
        for i in range(args.count):
            items = random.sample(MENU, random.randint(1, 3))
            line_items = [{"name": n, "quantity": str(random.choice([1, 1, 2])),
                           "base_price_money": {"amount": cents, "currency": currency}} for n, cents in items]
            order = client.create_order(loc["id"], line_items, str(uuid.uuid4()))
            client.pay_order(order, str(uuid.uuid4()))  # fully paid -> order becomes COMPLETED
            print(f"  {i + 1:>3}. ${order['total_money']['amount'] / 100:.2f}  {', '.join(n for n, _ in items)}")
        print("Done. Now run: python square_sync.py")
    except SquareError as e:
        raise SystemExit(f"Square error: {e}")


if __name__ == "__main__":
    main()
