from helpers.management.base_command import BaseCommand


class Command(BaseCommand):
    help = "Check the backend and both front ends against the lint and the formatters without writing anything."

    def handle(self, **options):
        self.python("ruff", "check", ".")
        self.python("ruff", "format", "--check", ".")
        self.npm("admin", "run", "format:check")
        self.npm("site", "run", "format:check")
