from schemas.user_create import UserCreate

UserUpdate = UserCreate.as_optional("UserUpdate")
