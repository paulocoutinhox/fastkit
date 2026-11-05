from enum import StrEnum


class UserRole(StrEnum):
    NORMAL = "normal"
    EDITOR = "editor"
    ADMINISTRATOR = "administrator"


# Who works in the panel, named one by one: derived as every role but one, a role added later would reach it the day it is written.
PANEL_ROLES = (UserRole.EDITOR, UserRole.ADMINISTRATOR)

# What keeps the pages of the site current, which is the one thing a role short of an administrator is given here.
EDITING = (UserRole.ADMINISTRATOR, UserRole.EDITOR)
