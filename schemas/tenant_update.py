from schemas.tenant_create import TenantCreate

TenantUpdate = TenantCreate.as_optional("TenantUpdate")
