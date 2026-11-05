from helpers.database.database_helper import DatabaseHelper
from helpers.database.schema_helper import SchemaHelper
from helpers.management.base_command import BaseCommand
from helpers.management.command_error import CommandError
from helpers.settings import settings


class Command(BaseCommand):
    help = "Drop every table and build them again, losing all data."

    def add_arguments(self, parser):
        parser.add_argument("--yes", action="store_true", help="confirm that the data of this database may be lost")

    async def handle(self, yes: bool, **options):
        # Recreating drops data, so it never happens as a side effect of typing the command.
        if not yes:
            raise CommandError(f"this would drop every table of {settings.environment} at {DatabaseHelper.visible_database()}, so run it again with --yes once you are sure")

        await SchemaHelper.recreate_schema()
        self.stdout.write(f"schema recreated at {DatabaseHelper.visible_database()}", self.style.SUCCESS)
