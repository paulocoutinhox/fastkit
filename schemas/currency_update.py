from schemas.currency_create import CurrencyCreate

CurrencyUpdate = CurrencyCreate.as_optional("CurrencyUpdate")
