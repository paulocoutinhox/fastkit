from fastapi import APIRouter, Depends, File, UploadFile, status

from enums.upload_purpose import UploadPurpose
from helpers.api.crud_helper import CrudHelper
from helpers.database.database_helper import DatabaseSession
from schemas.upload_response import UploadResponse
from services.upload_service import upload_service

# The account sends its own picture through its own route, so what is left here is an operator filling in a record.
router = APIRouter(prefix="/uploads", tags=["uploads"])


class UploadRoutes:
    @staticmethod
    @router.post("/{purpose}", response_model=UploadResponse, status_code=status.HTTP_201_CREATED, summary="Store a file and answer its key", dependencies=[Depends(CrudHelper.uploader)])
    async def upload(db: DatabaseSession, purpose: UploadPurpose, file: UploadFile = File(...)):
        """The key is what the resource stores, and the URL is what a screen renders while editing."""
        return UploadResponse(**await upload_service.store(db, purpose, file))
