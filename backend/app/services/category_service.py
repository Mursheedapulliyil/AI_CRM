import uuid
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, InvalidRequestError, NotFoundError
from app.core.text import unique_slug
from app.models.category import Category
from app.repositories import category_repo
from app.schemas.category import CategoryCreate, CategoryDetail, CategoryNode, CategoryRef, CategoryUpdate


def descendant_ids(categories: list[Category], root_id: uuid.UUID) -> set[uuid.UUID]:
    """root_id plus the ids of all its sub-categories, at any depth."""
    children: dict[uuid.UUID, list[uuid.UUID]] = {}
    for c in categories:
        if c.parent_id is not None:
            children.setdefault(c.parent_id, []).append(c.category_id)
    found, stack = {root_id}, [root_id]
    while stack:
        for child in children.get(stack.pop(), []):
            if child not in found:
                found.add(child)
                stack.append(child)
    return found


def _breadcrumbs(by_id: dict[uuid.UUID, Category], category: Category) -> list[CategoryRef]:
    chain, seen = [], set()
    current = category
    while current is not None and current.category_id not in seen:
        seen.add(current.category_id)
        chain.append(CategoryRef.model_validate(current))
        current = by_id.get(current.parent_id) if current.parent_id else None
    return list(reversed(chain))


# ------------------------------------------------------------------ public
def public_tree(db: Session) -> list[CategoryNode]:
    """Active categories only. A sub-category under an inactive parent is hidden too."""
    categories = category_repo.list_all(db, active_only=True)
    kids: dict[uuid.UUID, list[Category]] = {}
    for c in categories:
        if c.parent_id is not None:
            kids.setdefault(c.parent_id, []).append(c)

    def build(c: Category) -> CategoryNode:
        return CategoryNode(
            category_id=c.category_id, name=c.name, slug=c.slug, description=c.description,
            image_url=c.image_url, children=[build(k) for k in kids.get(c.category_id, [])],
        )

    return [build(c) for c in categories if c.parent_id is None]


def public_detail(db: Session, slug: str) -> CategoryDetail:
    category = category_repo.get_by_slug(db, slug)
    if category is None or not category.is_active:
        raise NotFoundError("Category not found")
    everything = category_repo.list_all(db)
    by_id = {c.category_id: c for c in everything}
    breadcrumbs = _breadcrumbs(by_id, category)
    if any(not by_id[b.category_id].is_active for b in breadcrumbs):
        raise NotFoundError("Category not found")
    children = [CategoryRef.model_validate(c) for c in everything if c.parent_id == category.category_id and c.is_active]
    return CategoryDetail(
        category_id=category.category_id, name=category.name, slug=category.slug,
        description=category.description, image_url=category.image_url,
        breadcrumbs=breadcrumbs, children=children,
    )


def category_ids_for_slug(db: Session, slug: str) -> list[uuid.UUID]:
    """The category and all its sub-categories, so 'Kitchen & Dining' also lists Cookware products."""
    category = category_repo.get_by_slug(db, slug)
    if category is None or not category.is_active:
        raise NotFoundError("Category not found")
    return sorted(descendant_ids(category_repo.list_all(db, active_only=True), category.category_id))


# ------------------------------------------------------------------- admin
def _reject_nulls(data: dict, fields: tuple[str, ...]) -> None:
    for field in fields:
        if field in data and data[field] is None:
            raise InvalidRequestError(f"{field} cannot be empty")


def create_category(db: Session, body: CategoryCreate) -> Category:
    if body.parent_id is not None and category_repo.get(db, body.parent_id) is None:
        raise InvalidRequestError("Parent category not found")
    if body.slug and category_repo.slug_exists(db, body.slug):
        raise ConflictError("This slug is already used by another category")
    slug = body.slug or unique_slug(body.name, lambda s: category_repo.slug_exists(db, s), 140)
    category = Category(
        name=body.name.strip(), slug=slug, parent_id=body.parent_id, description=body.description,
        image_url=body.image_url, sort_order=body.sort_order, is_active=body.is_active,
    )
    category_repo.add(db, category)
    db.commit()
    db.refresh(category)
    return category


def get_category(db: Session, category_id: uuid.UUID) -> Category:
    category = category_repo.get(db, category_id)
    if category is None:
        raise NotFoundError("Category not found")
    return category


def update_category(db: Session, category_id: uuid.UUID, body: CategoryUpdate) -> Category:
    category = get_category(db, category_id)
    data = body.model_dump(exclude_unset=True)
    _reject_nulls(data, ("name", "slug", "sort_order", "is_active"))

    if "parent_id" in data and data["parent_id"] is not None:
        if category_repo.get(db, data["parent_id"]) is None:
            raise InvalidRequestError("Parent category not found")
        if data["parent_id"] in descendant_ids(category_repo.list_all(db), category_id):
            raise InvalidRequestError("A category cannot be moved under itself or one of its own sub-categories")
    if "slug" in data and category_repo.slug_exists(db, data["slug"], exclude_id=category_id):
        raise ConflictError("This slug is already used by another category")

    for field, value in data.items():
        setattr(category, field, value.strip() if field == "name" else value)
    db.commit()
    db.refresh(category)
    return category


def delete_category(db: Session, category_id: uuid.UUID) -> None:
    category = get_category(db, category_id)
    if category_repo.has_children(db, category_id):
        raise ConflictError("This category has sub-categories. Move or delete them first.")
    if category_repo.has_products(db, category_id):
        raise ConflictError("This category has products. Move them first, or deactivate the category instead.")
    category_repo.delete(db, category)
    db.commit()
