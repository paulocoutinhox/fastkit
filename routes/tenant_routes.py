from helpers.api.crud_helper import CrudHelper
from schemas.tenant_create import TenantCreate
from schemas.tenant_schema import TenantSchema
from schemas.tenant_update import TenantUpdate
from services.tenant_service import tenant_service

router = CrudHelper.build_router(tenant_service, TenantSchema, TenantCreate, TenantUpdate, "/tenants", "tenants")
