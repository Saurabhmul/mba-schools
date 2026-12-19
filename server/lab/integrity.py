"""Keeping the student on the page: the rules, with no database and no clock.

PURE, like ``meta.py`` beside it — every rule takes what it needs as an
argument and returns a value. The database half is ``integrity_log.py``, the
same split ``server/guardrails/`` already uses between a decision and the row
it writes.

Ported from acharya-ai's ``server/online_test/integrity.py``, which has been in
front of real students. Its framing is kept because it is the honest one:

**Every control here is defeated by a second device, and none of them is
treated as if it were not.** A phone beside the laptop is invisible to a
browser, and no amount of fullscreen changes that. The deliverable is a clean,
countable record on the teacher's screen; the deterrence is a side effect of
the student knowing the record exists. So the bias throughout is **record
everything, count almost nothing**: a departure we are unsure about is logged
and not counted, never dropped.

Three rules, each here because the browser cannot be trusted with it:

  * ``counts_as_strike`` — a departure counts only once it has lasted
    ``MIN_COUNTED_SECONDS``, measured by the SERVER between the two edges the
    browser reports. A client trusted with the threshold reports every
    departure as just under it.
  * ``verdict_for`` — warnings and auto-submit are DESKTOP ONLY, and only when
    the teacher asked for them. A phone cannot hold fullscreen and an incoming
    call is not cheating; warning a student there would punish them for owning
    the cheaper device. Recording still happens, and the teacher still reads it.
  * ``STRIKE_LIMIT`` — warn twice, submit on the third. The two warnings are
    what make the third fair, which is why auto-submit cannot be switched on
    without recording: they are one switch.

**One rule differs from acharya-ai, deliberately.** There, a fullscreen exit
counts immediately and a focus loss has to last two seconds, on the reasoning
that "a key was pressed, so it was deliberate". That reasoning holds in an
invigilated exam hall. It does not hold here, for two reasons:

  * Fullscreen is dropped by things the student did not do — an OS
    notification, the screen locking, a display being plugged in. In a
    ninety-minute session those are ordinary, where in a short invigilated exam
    they are not.
  * The lab's case pane has its own "Full screen" reading view, which students
    have been trained by every other viewer to leave with Escape. Escape also
    drops browser fullscreen, and it cannot be cancelled.

So **both kinds wait for the same two seconds here**. The Escape habit is
removed separately, in the lab page, by taking the Escape affordance off the
case overlay while this is armed — a student should not be trained into a
keypress that costs them. This rule is the backstop for the blips, not for the
habit.

A consequence worth knowing: because neither kind can be judged at the moment
the student leaves, the strike lands on the **return** edge, which is also the
only moment the student is there to read the warning.
"""
from __future__ import annotations

from dataclasses import dataclass

# The two things a browser can tell us. ``fullscreen_exit`` means the lab shell
# stopped being fullscreen; ``focus_loss`` covers the page being hidden and the
# window losing focus, which are one fact to a teacher.
KIND_FULLSCREEN_EXIT = "fullscreen_exit"
KIND_FOCUS_LOSS = "focus_loss"
KINDS = (KIND_FULLSCREEN_EXIT, KIND_FOCUS_LOSS)

# Below this, a departure is a stray tap rather than an offence: a mis-hit key,
# a notification stealing focus for a frame, the screen waking. Recorded either
# way -- the teacher's total has to be the truth -- but not counted.
MIN_COUNTED_SECONDS = 2

# Warn on the first, warn harder on the second, submit on the third.
STRIKE_LIMIT = 3

# The away-time budget: counted time away, added up across the whole session.
# When it is spent, the session is submitted, exactly as the third strike
# submits it.
#
# **Why this exists.** Strikes count how OFTEN a student left and never how
# LONG. A student could leave once, spend fifteen minutes in ChatGPT with
# photos of the case, come back, and still hold two strikes. While they were
# away the server heard nothing at all, so the departure closed as one row with
# a fifteen-minute duration and remained one strike.
#
# **A total, not a per-departure limit.** A cap on a single departure is dodged
# by leaving for four and a half minutes, coming back, and leaving again. A
# budget cannot be split.
#
# **A constant, not a setting.** A school gets an on/off switch; the number is
# ours, so it is the same for every student everywhere and appears in exactly
# one place.
#
# It fires on the RETURN edge, because that is the only edge the server ever
# hears: the student arrives back with whatever they went to fetch, and the
# session is already in before they can type any of it.
MAX_AWAY_SECONDS = 300

PLATFORM_DESKTOP = "desktop"
PLATFORM_MOBILE = "mobile"
PLATFORMS = (PLATFORM_DESKTOP, PLATFORM_MOBILE)

# What the student is told, if anything, after the strike that just landed.
VERDICT_NONE = "none"
VERDICT_WARN = "warn"
VERDICT_FINAL_WARN = "final_warn"
VERDICT_SUBMITTED = "submitted"

# Which rule submitted the session. Not the same question as ``submitted_via``,
# which says WHO ended it: proctoring ends a session for one of two reasons, and
# the student must be told the right one.
REASON_STRIKES = "strikes"
REASON_AWAY_TIME = "away_time"

# Why a session ended. Written to ``Session.submitted_via``.
SUBMITTED_BY_STUDENT = "student"
SUBMITTED_BY_SWEEP = "sweep"
SUBMITTED_ON_INTEGRITY = "proctoring"
SUBMITTED_VIA = (SUBMITTED_BY_STUDENT, SUBMITTED_BY_SWEEP, SUBMITTED_ON_INTEGRITY)


@dataclass(frozen=True)
class Controls:
    """What one session was frozen with.

    **Read from the session, never from the assignment.** A session keeps the
    rules it started under, for the same reason it keeps its guardrail config:
    a window can be days long, and ``publish_lab`` can be re-run on a live
    assignment to move it. Reading the assignment here would let a teacher
    change the rules under a student already working.
    """

    recording: bool = False
    auto_submit: bool = False
    away_limit: bool = False

    @property
    def active(self) -> bool:
        """Whether this session records anything at all."""
        return self.recording


def controls_for(session) -> Controls:
    """The frozen controls on a session, tolerantly.

    Accepts anything with the two attributes, including a row written before
    the columns existed, so no caller has to branch on "does this session know
    about proctoring".
    """
    recording = bool(getattr(session, "integrity_recording", False))
    # Belt and braces over the validator and the CHECK constraint: strikes are
    # counted from recorded events, so enforcing without recording could only
    # ever fire on a count that is permanently zero.
    auto_submit = recording and bool(getattr(session, "integrity_auto_submit", False))
    return Controls(
        recording=recording,
        auto_submit=auto_submit,
        # The same chain one link further: the budget submits a session, so it
        # means nothing where submitting is switched off.
        away_limit=auto_submit and bool(getattr(session, "integrity_away_limit", False)),
    )


# Where the school's own default lives inside ``Tenant.settings``. A key in the
# existing JSONB rather than two more columns: it is a preference with no
# constraint worth expressing in SQL, nothing queries across tenants by it, and
# the invariant that matters is enforced by ``Controls`` on the way out.
SETTINGS_KEY = "exam_conditions"

# What a school gets before anyone visits the settings screen. **On**, because
# the lab exists to be sat under exam conditions and the professor who asked
# for this should not have to remember a switch for every case. A school that
# runs take-home work turns it off once, in one place, and every case built
# afterwards follows.
DEFAULT_RECORDING = True
DEFAULT_AUTO_SUBMIT = True
DEFAULT_AWAY_LIMIT = True


def defaults_for(tenant) -> Controls:
    """The school's default, which a new lab starts from.

    This is a *default*, never an enforcement: it seeds the switches on a lab
    being created and has no say afterwards. The lab's own values are what
    reach a session, and the session's frozen copy is what reaches a student.
    Three steps, each one a snapshot of the last, so changing this today cannot
    reach a lab published yesterday or a student working right now.
    """
    settings = getattr(tenant, "settings", None) or {}
    stored = settings.get(SETTINGS_KEY) or {}
    recording = bool(stored.get("recording", DEFAULT_RECORDING))
    auto_submit = recording and bool(stored.get("auto_submit", DEFAULT_AUTO_SUBMIT))
    return Controls(
        recording=recording,
        auto_submit=auto_submit,
        away_limit=auto_submit and bool(stored.get("away_limit", DEFAULT_AWAY_LIMIT)),
    )


def settings_payload(recording: bool, auto_submit: bool, away_limit: bool = False) -> dict:
    """The stored shape, with the invariant applied before it is written.

    Each switch depends on the one before it: auto-submit counts recorded
    departures, and the away-time budget submits a session. Storing any of
    them without its predecessor would persist a combination that every reader
    has to correct.
    """
    recording = bool(recording)
    auto_submit = recording and bool(auto_submit)
    return {"recording": recording, "auto_submit": auto_submit,
            "away_limit": auto_submit and bool(away_limit)}


def counts_as_strike(kind: str, seconds: float | None) -> bool:
    """Whether this departure is an offence rather than a blip.

    ``seconds`` is None while the student is still away, so nothing counts at
    that edge -- see the note in the module docstring about why this differs
    from acharya-ai, where a fullscreen exit counts at once.
    """
    if kind not in KINDS:
        return False
    return seconds is not None and seconds >= MIN_COUNTED_SECONDS


def enforces(controls: Controls, platform: str | None) -> bool:
    """Whether this departure is one where strikes are acted on at all.

    Desktop only, and only when the teacher asked for it. A NULL platform -- a
    session begun before this shipped, or a browser that sent nothing -- is
    read as "no enforcement" rather than as desktop: the honest reading of "we
    do not know what device this is" is the one that takes nothing away.
    """
    return controls.auto_submit and platform == PLATFORM_DESKTOP


def away_limit_reached(away_seconds: float, *, controls: Controls, platform: str | None) -> bool:
    """Whether the session's away-time budget is spent.

    ``away_seconds`` is the total of COUNTED, CLOSED departures, read back from
    the database. Two consequences of that, both deliberate:

      * blips under ``MIN_COUNTED_SECONDS`` never accumulate -- a student whose
        notifications steal focus for a frame a hundred times has not been
        away, and must not lose a session to it;
      * a departure still open contributes nothing until it closes, so this can
        only become true on a return edge.

    Only where submitting is enforced at all: the teacher switched it on, and
    the departure came from a declared desktop. A phone, or a device we do not
    know, is never submitted by this any more than by strikes.
    """
    return (enforces(controls, platform) and controls.away_limit
            and away_seconds >= MAX_AWAY_SECONDS)


def verdict_for(strikes: int, *, controls: Controls, platform: str | None,
                away_seconds: float = 0) -> str:
    """What to tell the student after the strike that has just been counted.

    ``strikes`` is the session's total of counted departures INCLUDING this
    one, read back from the database, which is what makes the ladder the
    server's rather than the browser's.

    ``away_seconds`` is the session's counted time away, read back the same
    way. Spending it submits the session for the same verdict the third strike
    produces, so everything downstream -- the row lock, the shared finalise,
    the audit row -- is one path rather than two.
    """
    if not enforces(controls, platform):
        return VERDICT_NONE
    if strikes >= STRIKE_LIMIT:
        return VERDICT_SUBMITTED
    if away_limit_reached(away_seconds, controls=controls, platform=platform):
        return VERDICT_SUBMITTED
    if strikes == STRIKE_LIMIT - 1:
        return VERDICT_FINAL_WARN
    if strikes >= 1:
        return VERDICT_WARN
    return VERDICT_NONE


def submit_reason(strikes: int, away_seconds: float, *, controls: Controls,
                  platform: str | None) -> str | None:
    """Which rule submitted the session, or None if neither did.

    **Strikes win a tie.** If the third departure also spends the budget, the
    student is told the rule they were warned about twice -- the warnings are
    what made the submission fair, and naming a different rule at the last
    moment would read as moving the goalposts.
    """
    if not enforces(controls, platform):
        return None
    if strikes >= STRIKE_LIMIT:
        return REASON_STRIKES
    if away_limit_reached(away_seconds, controls=controls, platform=platform):
        return REASON_AWAY_TIME
    return None


def warnings_remaining(strikes: int) -> int:
    """How many more departures before the session goes in.

    For the warning copy, which names the number rather than leaving a student
    to count. Never negative.
    """
    return max(STRIKE_LIMIT - 1 - strikes, 0)


@dataclass(frozen=True)
class Summary:
    """One student's record, as the teacher reads it."""

    away_count: int = 0
    away_seconds: int = 0
    strikes: int = 0
    open_count: int = 0

    @property
    def empty(self) -> bool:
        return self.away_count == 0


def summarise(events) -> Summary:
    """Roll one session's departures up into the line the teacher sees.

    ``events`` is any iterable of objects with ``started_at`` / ``ended_at`` /
    ``counted``. An event still open contributes to the count and to nothing
    else: its duration is not yet a fact, and inventing one -- "still away, so
    until now" -- would make the teacher's screen say something different every
    time it was refreshed.
    """
    count = seconds = strikes = still_open = 0
    for event in events:
        count += 1
        if event.counted:
            strikes += 1
        if event.ended_at is None:
            still_open += 1
        else:
            seconds += max(int((event.ended_at - event.started_at).total_seconds()), 0)
    return Summary(away_count=count, away_seconds=seconds, strikes=strikes, open_count=still_open)
