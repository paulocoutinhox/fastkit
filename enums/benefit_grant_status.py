from enum import StrEnum


class BenefitGrantStatus(StrEnum):
    PROCESSING = "processing"
    COMPLETED = "completed"
    SKIPPED = "skipped"
    FAILED = "failed"


# The outcomes of a cycle that happened, which move the schedule on while a failed one holds its date for the retry.
SCHEDULE_ADVANCE_STATUSES = frozenset({BenefitGrantStatus.COMPLETED, BenefitGrantStatus.SKIPPED})
