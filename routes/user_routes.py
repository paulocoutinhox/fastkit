from helpers.api.crud_helper import CrudHelper
from schemas.user_address_create import UserAddressCreate
from schemas.user_address_schema import UserAddressSchema
from schemas.user_address_update import UserAddressUpdate
from schemas.user_create import UserCreate
from schemas.user_group_create import UserGroupCreate
from schemas.user_group_member_create import UserGroupMemberCreate
from schemas.user_group_member_schema import UserGroupMemberSchema
from schemas.user_group_member_update import UserGroupMemberUpdate
from schemas.user_group_schema import UserGroupSchema
from schemas.user_group_update import UserGroupUpdate
from schemas.user_schema import UserSchema
from schemas.user_update import UserUpdate
from services.user_address_service import user_address_service
from services.user_group_member_service import user_group_member_service
from services.user_group_service import user_group_service
from services.user_service import user_service

router = CrudHelper.build_router(user_service, UserSchema, UserCreate, UserUpdate, "/users", "users")
address_router = CrudHelper.build_router(user_address_service, UserAddressSchema, UserAddressCreate, UserAddressUpdate, "/user-addresses", "user addresses")
group_router = CrudHelper.build_router(user_group_service, UserGroupSchema, UserGroupCreate, UserGroupUpdate, "/user-groups", "user groups")
group_member_router = CrudHelper.build_router(user_group_member_service, UserGroupMemberSchema, UserGroupMemberCreate, UserGroupMemberUpdate, "/user-group-members", "user group members")
