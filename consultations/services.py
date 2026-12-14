from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from rest_framework.exceptions import NotFound, PermissionDenied

from wallet.models import InsufficientBalance, Wallet

from . import clock
from .exceptions import BusinessRuleError, InvalidTransition
from .models import (
    MIN_BALANCE_MINUTES, BillingEntry, Session, SessionStateHistory, SessionStatus,
)
from .state_machine import next_status

User = get_user_model()
SYSTEM_REASON = 'Insufficient Balance'
SYSTEM_ENDED_BY = f'system: {SYSTEM_REASON}'


# ---------- helpers ----------

def _lock_session(session_id):
    try:
        return Session.objects.select_for_update().get(pk=session_id)
    except Session.DoesNotExist:
        raise NotFound('Session not found.')


def _lock_wallet(user_id):
    # Lock order everywhere: session first, then wallet.
    return Wallet.objects.select_for_update().get(user_id=user_id)


def _transition(session, action, actor=None, reason='', **fields):
    """Validate + change status + write history. Call inside transaction.atomic."""
    old = session.status
    session.status = next_status(old, action)
    for k, v in fields.items():
        setattr(session, k, v)
    session.save()
    SessionStateHistory.objects.create(
        session=session, from_status=old, to_status=session.status,
        action=action, actor=actor, reason=reason,
    )


def _require_owner(session, actor):
    if session.user_id != actor.id:
        raise PermissionDenied('Only the session owner can do this.')


def _require_assigned_provider(session, actor):
    if session.provider_id != actor.id:
        raise PermissionDenied('Only the assigned provider can do this.')


def _require_participant(session, actor):
    if actor.id not in (session.user_id, session.provider_id):
        raise PermissionDenied('You are not part of this session.')


# ---------- lifecycle ----------

@transaction.atomic
def create_session(user):
    session = Session.objects.create(user=user)
    SessionStateHistory.objects.create(
        session=session, from_status=None, to_status=session.status,
        action='create', actor=user,
    )
    return session


@transaction.atomic
def assign_session(session_id, actor, provider_id):
    session = _lock_session(session_id)
    _require_owner(session, actor)
    next_status(session.status, 'assign')  # validate first
    try:
        provider = User.objects.get(pk=provider_id, role='PROVIDER')
    except User.DoesNotExist:
        raise BusinessRuleError('Provider not found.')
    _transition(session, 'assign', actor, provider=provider)
    return session


@transaction.atomic
def accept_session(session_id, actor):
    session = _lock_session(session_id)
    _require_assigned_provider(session, actor)
    _transition(session, 'accept', actor)
    return session


@transaction.atomic
def start_session(session_id, actor):
    session = _lock_session(session_id)
    _require_owner(session, actor)
    next_status(session.status, 'start')  # validate first

    # The owner's wallet row doubles as a per-user mutex: two concurrent starts
    # of different sessions for the same user are serialized here.
    wallet = _lock_wallet(session.user_id)

    if Session.objects.filter(user=actor, status=SessionStatus.IN_PROGRESS).exists():
        raise BusinessRuleError('You already have a session in progress.')

    rate = session.provider.rate_per_min
    if rate is None:
        raise BusinessRuleError('Provider has no per-minute rate set.')
    required = rate * MIN_BALANCE_MINUTES
    if wallet.balance < required:
        raise BusinessRuleError(
            f'Insufficient balance: need at least {required} '
            f'({MIN_BALANCE_MINUTES} x {rate}) to start.'
        )

    now = clock.now()
    try:
        with transaction.atomic():  # savepoint: DB constraint is the final backstop
            # rate is frozen here and never changes for this session
            _transition(session, 'start', actor, rate_per_min=rate, started_at=now)
    except IntegrityError:
        raise BusinessRuleError('You already have a session in progress.')
    _bill_locked(session, wallet, now)  # minute 1 (prepaid)
    return session


@transaction.atomic
def end_session(session_id, actor):
    session = _lock_session(session_id)
    _require_participant(session, actor)
    action = 'end_user' if actor.id == session.user_id else 'end_provider'
    next_status(session.status, action)  # validate first

    wallet = _lock_wallet(session.user_id)
    now = clock.now()
    _bill_locked(session, wallet, now)  # charge any minute that is due
    if session.status != SessionStatus.IN_PROGRESS:
        return session  # system already ended it (balance ran out)

    _transition(
        session, action, actor,
        ended_at=now, ended_by='user' if action == 'end_user' else 'provider',
    )
    return session


# ---------- billing ----------

def _bill_locked(session, wallet, now):
    """
    Charge every minute that is due and not yet billed, one at a time.
    Needs session + wallet locked by the caller. Idempotent: it only charges
    minutes after session.billed_minutes, and (session, minute_index) is unique.
    Returns the amount charged by this call.
    """
    charged = Decimal('0.00')
    for minute in range(session.billed_minutes + 1, session.billable_minutes(now) + 1):
        try:
            wallet.debit(session.rate_per_min)
        except InsufficientBalance:
            _end_by_system(session, now)
            break
        BillingEntry.objects.create(
            session=session, minute_index=minute, amount=session.rate_per_min
        )
        session.billed_minutes = minute
        session.total_charged += session.rate_per_min
        session.save(update_fields=['billed_minutes', 'total_charged', 'updated_at'])
        charged += session.rate_per_min
    return charged


def _end_by_system(session, now):
    # Actual talk time = the minutes that were paid for.
    talk_end = session.started_at + timedelta(minutes=session.billed_minutes)
    _transition(
        session, 'end_system', actor=None, reason=SYSTEM_REASON,
        ended_at=min(now, talk_end), ended_by=SYSTEM_ENDED_BY,
    )


@transaction.atomic
def bill_session(session_id, actor):
    """Public billing operation: POST /sessions/{id}/bill/. Returns (session, charged_now)."""
    session = _lock_session(session_id)
    _require_participant(session, actor)
    if session.status != SessionStatus.IN_PROGRESS:
        raise InvalidTransition(f"Cannot bill a session that is '{session.status}'.")
    wallet = _lock_wallet(session.user_id)
    charged = _bill_locked(session, wallet, clock.now())
    return session, charged


@transaction.atomic
def bill_session_as_system(session_id):
    """Used by the background worker. No actor/permission check. Returns amount charged."""
    session = _lock_session(session_id)
    if session.status != SessionStatus.IN_PROGRESS:
        return Decimal('0.00')
    wallet = _lock_wallet(session.user_id)
    return _bill_locked(session, wallet, clock.now())
