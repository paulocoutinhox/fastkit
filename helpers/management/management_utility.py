"""The management commands, found by file name in the `commands` folder and run the way Django runs one."""

import argparse
import difflib
import pkgutil
import sys
from importlib import import_module

import commands
from helpers.management.command_error import CommandError
from helpers.settings import settings

PROGRAM = "manage.py"

# What every command answers besides its own options, so no command declares them.
BASE_OPTIONS = {"verbosity", "traceback", "no_color", "force_color", "stdout", "stderr"}

# What a shell answers for a program that was interrupted from the keyboard, which is how a server a command started is stopped.
INTERRUPTED = 130


class ManagementUtility:
    @staticmethod
    def listing() -> str:
        width = max(len(name) for name in ManagementUtility.names())
        lines = [f"Type '{PROGRAM} help <command>' for the options of one command.", "", "Available commands:"]

        return "\n".join(lines + [f"  {name.ljust(width)}  {ManagementUtility.load(name).help}" for name in ManagementUtility.names()])

    @staticmethod
    def execute_from_command_line(argv: list[str]) -> int:
        """What `manage.py` does with what was typed: list the commands, describe one, or run it."""
        arguments = argv[1:]
        asked = arguments[0] if arguments else "help"

        if asked == "--version":
            print(settings.version)

            return 0

        if asked == "help" and len(arguments) > 1:
            return ManagementUtility.described(arguments[1])

        if asked in ("help", "--help", "-h"):
            print(ManagementUtility.listing())

            return 0

        if asked not in ManagementUtility.names():
            return ManagementUtility.unknown(asked)

        # A server a command started is stopped from the keyboard, which is the command ending as asked and not a traceback.
        try:
            return ManagementUtility.load(asked).run_from_argv(asked, arguments[1:])
        except KeyboardInterrupt:
            return INTERRUPTED

    @staticmethod
    def described(name: str) -> int:
        if name not in ManagementUtility.names():
            return ManagementUtility.unknown(name)

        ManagementUtility.load(name).create_parser(name).print_help()

        return 0

    @staticmethod
    def names() -> list[str]:
        """Every module of the commands folder is a command, typed with a hyphen where the python module has an underscore."""
        return sorted(module.name.replace("_", "-") for module in pkgutil.iter_modules(commands.__path__))

    @staticmethod
    def load(name: str):
        return import_module(f"commands.{name.replace('-', '_')}").Command()

    @staticmethod
    def call_command(name: str, *arguments, **options) -> None:
        """Runs a command from code, with positional arguments as they would be typed and options named by their destination."""
        command = ManagementUtility.load(name)
        parser = command.create_parser(name)
        unknown = sorted(set(options) - {action.dest for action in parser._actions} - BASE_OPTIONS)

        if unknown:
            raise TypeError(f"{name} has no option {', '.join(unknown)}")

        typed = [str(argument) for argument in arguments]
        named = dict(options)

        # A required option named from code is written into the line as it would have been typed, because that line is what argparse checks it against.
        for action in parser._actions:
            if action.required and action.dest in named:
                typed += [action.option_strings[0], str(named.pop(action.dest))]

        # Called from code, a refused line is a refusal the caller handles, and never the process leaving as it does in a terminal.
        parser.exit_on_error = False

        try:
            parsed = parser.parse_args(typed)
        except argparse.ArgumentError as refused:
            raise CommandError(str(refused), returncode=2) from refused

        command.execute(**(vars(parsed) | named))

    @staticmethod
    def unknown(name: str) -> int:
        close = difflib.get_close_matches(name, ManagementUtility.names())
        suggestion = f" Did you mean {' or '.join(close)}?" if close else ""

        print(f"Unknown command: '{name}'.{suggestion} Type '{PROGRAM} help' for usage.", file=sys.stderr)

        return 1
