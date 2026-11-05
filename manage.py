import sys

from helpers.management.management_utility import ManagementUtility

if __name__ == "__main__":
    raise SystemExit(ManagementUtility.execute_from_command_line(sys.argv))
