import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models.customer_address import CustomerAddress
from app.repositories import address_repo
from app.schemas.address import AddressCreate, AddressUpdate


def list_addresses(db: Session, customer_id: uuid.UUID) -> list[CustomerAddress]:
    return address_repo.list_for_customer(db, customer_id)


def _get(db: Session, customer_id: uuid.UUID, address_id: uuid.UUID) -> CustomerAddress:
    address = address_repo.get_owned(db, customer_id, address_id)
    if address is None:  # also hides other customers' addresses
        raise NotFoundError("Address not found")
    return address


def create_address(db: Session, customer_id: uuid.UUID, body: AddressCreate) -> CustomerAddress:
    # The first address of each type becomes the default automatically.
    make_default = body.is_default or address_repo.count_of_type(db, customer_id, body.address_type) == 0
    address = CustomerAddress(
        customer_id=customer_id, address_type=body.address_type, address_line1=body.address_line1.strip(),
        address_line2=body.address_line2, city=body.city.strip(), state_region=body.state_region,
        postal_code=body.postal_code, country_code=body.country_code, is_default=make_default,
    )
    address_repo.add(db, address)
    if make_default:
        address_repo.clear_default(db, customer_id, body.address_type, except_id=address.address_id)
    db.commit()
    db.refresh(address)
    return address


def update_address(db: Session, customer_id: uuid.UUID, address_id: uuid.UUID, body: AddressUpdate) -> CustomerAddress:
    address = _get(db, customer_id, address_id)
    data = body.model_dump(exclude_unset=True)
    for field in ("address_line1", "city", "country_code", "is_default"):
        if field in data and data[field] is None:
            raise ConflictError(f"{field} cannot be empty")
    if data.get("is_default") is False and address.is_default:
        raise ConflictError("Make another address the default instead")
    changes_content = any(f != "is_default" for f in data)
    if changes_content and address_repo.used_by_order(db, address_id):
        raise ConflictError("This address is part of an existing order, so its details cannot change. Add a new address instead.")
    for field, value in data.items():
        setattr(address, field, value.strip() if field in ("address_line1", "city") else value)
    if data.get("is_default"):
        address_repo.clear_default(db, customer_id, address.address_type, except_id=address.address_id)
    db.commit()
    db.refresh(address)
    return address


def delete_address(db: Session, customer_id: uuid.UUID, address_id: uuid.UUID) -> None:
    address = _get(db, customer_id, address_id)
    was_default, address_type = address.is_default, address.address_type
    try:
        address_repo.delete(db, address)
        if was_default:
            replacement = address_repo.latest_of_type(db, customer_id, address_type, exclude_id=address_id)
            if replacement is not None:
                replacement.is_default = True
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError("This address is part of an existing order, so it cannot be deleted.")
