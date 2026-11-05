from schemas.country_create import CountryCreate

CountryUpdate = CountryCreate.as_optional("CountryUpdate")
