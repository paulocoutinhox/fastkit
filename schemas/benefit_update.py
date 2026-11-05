from schemas.benefit_create import BenefitCreate

BenefitUpdate = BenefitCreate.as_optional("BenefitUpdate")
