from helpers.api.crud_helper import CrudHelper
from schemas.system_log_schema import SystemLogSchema
from services.system_log_service import system_log_service

router = CrudHelper.build_readonly_router(system_log_service, SystemLogSchema, "/system-logs", "system logs")
