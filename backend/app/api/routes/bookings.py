import uuid

from fastapi import APIRouter, status

from app.api.deps import CurrentUser, SessionDep
from app.schemas.booking import BookingOut, HoldRequest
from app.services import bookings as booking_service

router = APIRouter(prefix="/api", tags=["bookings"])


@router.post("/holds", status_code=status.HTTP_201_CREATED)
async def create_hold(body: HoldRequest, user: CurrentUser, session: SessionDep) -> BookingOut:
    booking = await booking_service.create_hold(session, user.user_id, body.table_id)
    return BookingOut.model_validate(booking)


@router.get("/bookings")
async def my_bookings(user: CurrentUser, session: SessionDep) -> list[BookingOut]:
    return [
        BookingOut.model_validate(b)
        for b in await booking_service.list_for_user(session, user.user_id)
    ]


@router.get("/bookings/{booking_id}")
async def get_booking(booking_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> BookingOut:
    return BookingOut.model_validate(await booking_service.get_for_actor(session, user, booking_id))


@router.post("/bookings/{booking_id}/cancel")
async def cancel_booking(
    booking_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> BookingOut:
    return BookingOut.model_validate(await booking_service.cancel_hold(session, user, booking_id))
