from schemas.plan_create import PlanCreate

PlanUpdate = PlanCreate.as_optional("PlanUpdate")
