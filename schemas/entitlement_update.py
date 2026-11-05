from schemas.entitlement_create import EntitlementCreate

EntitlementUpdate = EntitlementCreate.as_optional("EntitlementUpdate")
