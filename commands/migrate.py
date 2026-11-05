from helpers.database.database_helper import DatabaseHelper
from helpers.database.schema_helper import SchemaHelper
from helpers.management.base_command import BaseCommand


class Command(BaseCommand):
    help = "Create every table the application needs, leaving the ones it already has untouched."

    async def handle(self, **options):
        await SchemaHelper.create_schema()
        self.stdout.write(f"schema is up to date at {DatabaseHelper.visible_database()}", self.style.SUCCESS)
