from fastapi import APIRouter, Request, status

from helpers.auth.auth_helper import CurrentBrand
from helpers.captcha.captcha_helper import CaptchaHelper
from helpers.database.database_helper import DatabaseSession
from helpers.errors.validation_error import ValidationError
from schemas.contact_request import ContactRequest
from services.contact_service import contact_service

router = APIRouter(prefix="/contact", tags=["contact"])


class ContactRoutes:
    @staticmethod
    @router.post("", status_code=status.HTTP_204_NO_CONTENT, summary="Write to the operator of a tenant")
    async def send(request: Request, db: DatabaseSession, brand: CurrentBrand, payload: ContactRequest):
        """A form anybody may send is a form anybody may flood, so it carries the same challenge the site draws."""
        if not await CaptchaHelper.verify(payload.captcha_answer, payload.captcha_token, request.client.host if request.client else None):
            raise ValidationError("error.captcha-invalid", "captcha_answer")

        await contact_service.send(db, brand, payload.name, payload.email, payload.message)
