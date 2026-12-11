import uuid
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, InvalidRequestError, NotFoundError
from app.core.text import unique_slug
from app.models.brand import Brand
from app.repositories import brand_repo
from app.schemas.brand import BrandCreate, BrandUpdate


def create_brand(db: Session, body: BrandCreate) -> Brand:
    if brand_repo.name_exists(db, body.name.strip()):
        raise ConflictError("A brand with this name already exists")
    if body.slug and brand_repo.slug_exists(db, body.slug):
        raise ConflictError("This slug is already used by another brand")
    slug = body.slug or unique_slug(body.name, lambda s: brand_repo.slug_exists(db, s), 140)
    brand = Brand(
        name=body.name.strip(), slug=slug, description=body.description,
        logo_url=body.logo_url, is_active=body.is_active,
    )
    brand_repo.add(db, brand)
    db.commit()
    db.refresh(brand)
    return brand


def get_brand(db: Session, brand_id: uuid.UUID) -> Brand:
    brand = brand_repo.get(db, brand_id)
    if brand is None:
        raise NotFoundError("Brand not found")
    return brand


def update_brand(db: Session, brand_id: uuid.UUID, body: BrandUpdate) -> Brand:
    brand = get_brand(db, brand_id)
    data = body.model_dump(exclude_unset=True)
    for field in ("name", "slug", "is_active"):
        if field in data and data[field] is None:
            raise InvalidRequestError(f"{field} cannot be empty")
    if "name" in data and brand_repo.name_exists(db, data["name"].strip(), exclude_id=brand_id):
        raise ConflictError("A brand with this name already exists")
    if "slug" in data and brand_repo.slug_exists(db, data["slug"], exclude_id=brand_id):
        raise ConflictError("This slug is already used by another brand")
    for field, value in data.items():
        setattr(brand, field, value.strip() if field == "name" else value)
    db.commit()
    db.refresh(brand)
    return brand


def delete_brand(db: Session, brand_id: uuid.UUID) -> None:
    brand = get_brand(db, brand_id)
    if brand_repo.has_products(db, brand_id):
        raise ConflictError("This brand has products. Move them first, or deactivate the brand instead.")
    brand_repo.delete(db, brand)
    db.commit()
