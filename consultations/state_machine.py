from .exceptions import InvalidTransition
from .models import SessionStatus as S

# (current status, action) -> next status
TRANSITIONS = {
    (S.UNASSIGNED, 'assign'): S.ASSIGNED,
    (S.ASSIGNED, 'accept'): S.ACCEPTED,
    (S.ACCEPTED, 'start'): S.IN_PROGRESS,
    (S.IN_PROGRESS, 'end_user'): S.COMPLETED,
    (S.IN_PROGRESS, 'end_provider'): S.COMPLETED,
    (S.IN_PROGRESS, 'end_system'): S.COMPLETED,
}


def can_transition(status, action):
    return (status, action) in TRANSITIONS


def next_status(status, action):
    try:
        return TRANSITIONS[(status, action)]
    except KeyError:
        raise InvalidTransition(
            f"Cannot '{action}' a session that is '{status}'."
        )


def allowed_actions(status):
    return [a for (s, a) in TRANSITIONS if s == status]
