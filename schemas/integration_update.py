from schemas.integration_create import IntegrationCreate

IntegrationUpdate = IntegrationCreate.as_optional("IntegrationUpdate")
