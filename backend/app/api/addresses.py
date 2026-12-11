import uuid
"""Customer address book. Customer login required; a customer only ever sees their own addresses."""
from fastapi import APIRouter, Response, status

from app.api.deps import CurrentCustomer, DbSession
from app.schemas.address import AddressCreate, AddressOut, AddressUpdate
from app.services import address_service

router = APIRouter(prefix="/addresses", tags=["Customer Addresses"])


@router.get("", response_model=list[AddressOut])
def list_addresses(customer: CurrentCustomer, db: DbSession):
    return address_service.list_addresses(db, customer.customer_id)


@router.post("", response_model=AddressOut, status_code=status.HTTP_201_CREATED)
def create_address(body: AddressCreate, customer: CurrentCustomer, db: DbSession):
    return address_service.create_address(db, customer.customer_id, body)


@router.patch("/{address_id}", response_model=AddressOut)
def update_address(address_id: uuid.UUID, body: AddressUpdate, customer: CurrentCustomer, db: DbSession):
    return address_service.update_address(db, customer.customer_id, address_id, body)


@router.delete("/{address_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_address(address_id: uuid.UUID, customer: CurrentCustomer, db: DbSession):
    address_service.delete_address(db, customer.customer_id, address_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
