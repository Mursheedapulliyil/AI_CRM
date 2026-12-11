"""Seed a starter category tree. Safe to run more than once.

Run from the backend folder:
    python -m scripts.seed_categories
"""
import re

from sqlalchemy import select

from app.db.base import Base  # noqa: F401  (loads every model)
from app.db.session import SessionLocal
from app.models.category import Category

TREE = {
    "Kitchen & Dining": ["Cookware", "Kitchen Utensils", "Cutlery", "Food Storage"],
    "Home Storage & Organization": ["Storage Racks", "Shelves", "Boxes & Baskets", "Hangers"],
    "Car Accessories": ["Interior Accessories", "Exterior Accessories", "Car Care"],
    "Cleaning Supplies": ["Cleaning Tools", "Detergents", "Mops & Brooms"],
    "Toys": ["Toddler Toys", "Kids Toys", "Educational Toys"],
    "Sports & Outdoors": ["Fitness", "Balls & Games", "Outdoor"],
    "Electronics": ["Laptops", "Mobile Phones", "Tablets", "Headphones & Audio", "TVs & Displays"],
}


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def get_or_create(db, name: str, parent_id=None, sort_order: int = 0) -> Category:
    slug = slugify(name)
    category = db.scalar(select(Category).where(Category.slug == slug))
    if category is None:
        category = Category(name=name, slug=slug, parent_id=parent_id, sort_order=sort_order)
        db.add(category)
        db.flush()
    return category


def main() -> None:
    with SessionLocal() as db:
        for i, (parent_name, children) in enumerate(TREE.items()):
            parent = get_or_create(db, parent_name, sort_order=i)
            for j, child_name in enumerate(children):
                get_or_create(db, child_name, parent_id=parent.category_id, sort_order=j)
        db.commit()
        total = len(db.scalars(select(Category)).all())
    print(f"Categories in database: {total}")


if __name__ == "__main__":
    main()
