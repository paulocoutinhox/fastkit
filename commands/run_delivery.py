from helpers.database.database_helper import AsyncSessionLocal
from helpers.management.base_command import BaseCommand
from jobs.subscription_job import SubscriptionJob


class Command(BaseCommand):
    help = "Run one pass of the delivery jobs, the same one the scheduler runs."

    async def handle(self, **options):
        async with AsyncSessionLocal() as session:
            cycle = await SubscriptionJob.run_subscription_cycle(session)

        self.stdout.write(", ".join(f"{name.replace('_', ' ')}: {count}" for name, count in cycle.items()))
