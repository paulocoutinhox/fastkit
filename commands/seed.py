from helpers.database.database_helper import AsyncSessionLocal, DatabaseHelper
from helpers.database.schema_helper import SchemaHelper
from helpers.management.base_command import BaseCommand
from helpers.management.command_error import CommandError
from helpers.settings import settings
from services.seed_service import SeedService, seed_service


class Command(BaseCommand):
    help = "Rebuild the database and fill it with everything a local machine needs."

    def add_arguments(self, parser):
        parser.add_argument("--yes", action="store_true", help="confirm that the data of this database may be lost")

    async def handle(self, yes: bool, **options):
        # The seed owns the whole database, so it is refused where the data is not disposable.
        if settings.environment != "dev":
            raise CommandError(f"the seed only runs in dev and this is {settings.environment}")

        if not yes:
            raise CommandError(f"this would rebuild {DatabaseHelper.visible_database()} and fill it from scratch, so run it again with --yes once you are sure")

        await SchemaHelper.recreate_schema()
        await SeedService.discard_media()

        async with AsyncSessionLocal() as session:
            filled = await seed_service.run(session)

        for name, value in filled.items():
            self.stdout.write(f"{name}: {value}")
