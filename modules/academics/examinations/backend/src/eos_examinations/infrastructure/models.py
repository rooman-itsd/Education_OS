"""Tables of examinations. Every table carries organisation_id (TenantMixin), so eos_core applies the row-level-security
policy on Postgres. Table names are prefixed with the module name (the convention every module with a backend follows);
no foreign key leaves this module. academic_period_id, course_offering_id, course_id and department_id
(academic-management) and staff_id (platform/identity) are external ids, stored as plain strings.

This is the foundation: the configuration side of the PRD's data model (cycles, grading and assessment schemes, papers,
sessions, duties, the offering read model and the audit entry), and the `candidate` table (schema only: nothing writes
or reads it yet) and the `mark_entry` table. Not here, because they depend on decisions that are not taken
(docs/reviewer-decisions.md): none. `student_id` carries the
canonical `person_id` (decided on issue #325)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from eos_core.db import Base, TenantMixin, TimestampMixin, new_id
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

PREFIX = "examinations_"
PERCENT = Numeric(5, 2, asdecimal=True)  # 0 to 100, two places
MARKS = Numeric(8, 2, asdecimal=True)
POINTS = Numeric(5, 2, asdecimal=True)
CREDITS = Numeric(6, 2, asdecimal=True)


def as_utc(value: datetime | None) -> datetime | None:
    """SQLite hands back naive datetimes; everything stored is UTC."""
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def iso(value: datetime | date | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return as_utc(value).isoformat()
    return value.isoformat()


class GradingSchemeRow(Base, TenantMixin, TimestampMixin):
    """One organisation default at most (FR-3): the partial unique index allows a single row with `is_default` per
    organisation."""

    __tablename__ = f"{PREFIX}grading_scheme"
    __table_args__ = (
        Index(
            "uq_examinations_grading_scheme_default",
            "organisation_id",
            unique=True,
            postgresql_where=text("is_default"),
            sqlite_where=text("is_default"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200))
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)


class GradingBandRow(Base, TenantMixin):
    __tablename__ = f"{PREFIX}grading_band"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    grading_scheme_id: Mapped[str] = mapped_column(String(36), ForeignKey(f"{PREFIX}grading_scheme.id"), index=True)
    min_percent: Mapped[Decimal] = mapped_column(PERCENT)
    max_percent: Mapped[Decimal] = mapped_column(PERCENT)
    grade: Mapped[str] = mapped_column(String(20))
    grade_point: Mapped[Decimal] = mapped_column(POINTS)
    is_pass: Mapped[bool] = mapped_column(Boolean)


class ExamCycleRow(Base, TenantMixin, TimestampMixin):
    __tablename__ = f"{PREFIX}exam_cycle"
    __table_args__ = (Index("ix_examinations_cycle_period", "organisation_id", "academic_period_id", "status"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    academic_period_id: Mapped[str] = mapped_column(String(36))
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))
    cycle_type: Mapped[str] = mapped_column(String(20))
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    grading_scheme_id: Mapped[str] = mapped_column(String(36), ForeignKey(f"{PREFIX}grading_scheme.id"), index=True)
    eligibility_cutoff_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    min_attendance_percent: Mapped[Decimal | None] = mapped_column(PERCENT, nullable=True)
    check_dues: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20))


class AssessmentSchemeRow(Base, TenantMixin, TimestampMixin):
    """Versions of a course offering's assessment scheme are kept; the partial unique index allows one `active` row per
    organisation and offering (FR-2)."""

    __tablename__ = f"{PREFIX}assessment_scheme"
    __table_args__ = (
        UniqueConstraint(
            "organisation_id", "course_offering_id", "version", name="uq_examinations_assessment_scheme_version"
        ),
        Index(
            "uq_examinations_assessment_scheme_active",
            "organisation_id",
            "course_offering_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    course_offering_id: Mapped[str] = mapped_column(String(36))
    version: Mapped[int] = mapped_column(Integer)
    pass_percent: Mapped[Decimal] = mapped_column(PERCENT)
    status: Mapped[str] = mapped_column(String(20))


class AssessmentComponentRow(Base, TenantMixin):
    __tablename__ = f"{PREFIX}assessment_component"
    __table_args__ = (
        UniqueConstraint("organisation_id", "assessment_scheme_id", "code", name="uq_examinations_component_code"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    assessment_scheme_id: Mapped[str] = mapped_column(
        String(36), ForeignKey(f"{PREFIX}assessment_scheme.id"), index=True
    )
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))
    weightage_percent: Mapped[Decimal] = mapped_column(PERCENT)
    max_marks: Mapped[Decimal] = mapped_column(MARKS)
    pass_marks: Mapped[Decimal | None] = mapped_column(MARKS, nullable=True)


class ExamPaperRow(Base, TenantMixin, TimestampMixin):
    """One paper per examined component and cycle (FR-4)."""

    __tablename__ = f"{PREFIX}exam_paper"
    __table_args__ = (
        UniqueConstraint(
            "organisation_id", "exam_cycle_id", "assessment_component_id", name="uq_examinations_paper_component"
        ),
        Index("ix_examinations_paper_offering", "organisation_id", "course_offering_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    exam_cycle_id: Mapped[str] = mapped_column(String(36), ForeignKey(f"{PREFIX}exam_cycle.id"), index=True)
    course_offering_id: Mapped[str] = mapped_column(String(36))
    assessment_component_id: Mapped[str] = mapped_column(String(36), ForeignKey(f"{PREFIX}assessment_component.id"))
    max_marks: Mapped[Decimal] = mapped_column(MARKS)
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)  # ex_0002; set by updateExamPaper
    status: Mapped[str] = mapped_column(String(20))
    # Set by `completeModeration` (ex_0013): the paper in `moderation` is locked only after it. None until then.
    moderation_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    moderation_completed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class ExamSessionRow(Base, TenantMixin, TimestampMixin):
    __tablename__ = f"{PREFIX}exam_session"
    __table_args__ = (Index("ix_examinations_session_window", "organisation_id", "starts_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    exam_cycle_id: Mapped[str] = mapped_column(String(36), ForeignKey(f"{PREFIX}exam_cycle.id"), index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    venue_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    invigilators_required: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20))
    cancel_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)


class ExamSessionPaperRow(Base, TenantMixin):
    """The papers written in a session. A paper is in at most one session (FR-5)."""

    __tablename__ = f"{PREFIX}session_paper"
    __table_args__ = (UniqueConstraint("organisation_id", "exam_paper_id", name="uq_examinations_session_paper"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    exam_session_id: Mapped[str] = mapped_column(String(36), ForeignKey(f"{PREFIX}exam_session.id"), index=True)
    exam_paper_id: Mapped[str] = mapped_column(String(36), ForeignKey(f"{PREFIX}exam_paper.id"))


class ExamDutyRow(Base, TenantMixin, TimestampMixin):
    """Invigilation covers a session, evaluation and moderation a paper, never both (FR-9): a check constraint holds the
    rule below the application. `staff_id` is an identity user id kept as given: there is no identity lookup (Q11)."""

    __tablename__ = f"{PREFIX}exam_duty"
    __table_args__ = (
        CheckConstraint(
            "(duty_type = 'invigilation' AND exam_session_id IS NOT NULL AND exam_paper_id IS NULL) OR "
            "(duty_type <> 'invigilation' AND exam_paper_id IS NOT NULL AND exam_session_id IS NULL)",
            name="ck_examinations_duty_target",
        ),
        Index("ix_examinations_duty_staff", "organisation_id", "staff_id", "status"),
        # ex_0003: one live duty (assigned or completed) per staff member, type and target; a cancelled duty frees it.
        Index(
            "uq_examinations_duty_session_live",
            "organisation_id",
            "staff_id",
            "duty_type",
            "exam_session_id",
            unique=True,
            postgresql_where=text("exam_session_id IS NOT NULL AND status IN ('assigned', 'completed')"),
            sqlite_where=text("exam_session_id IS NOT NULL AND status IN ('assigned', 'completed')"),
        ),
        Index(
            "uq_examinations_duty_paper_live",
            "organisation_id",
            "staff_id",
            "duty_type",
            "exam_paper_id",
            unique=True,
            postgresql_where=text("exam_paper_id IS NOT NULL AND status IN ('assigned', 'completed')"),
            sqlite_where=text("exam_paper_id IS NOT NULL AND status IN ('assigned', 'completed')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    exam_cycle_id: Mapped[str] = mapped_column(String(36), ForeignKey(f"{PREFIX}exam_cycle.id"), index=True)
    staff_id: Mapped[str] = mapped_column(String(36))
    duty_type: Mapped[str] = mapped_column(String(20))
    exam_session_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey(f"{PREFIX}exam_session.id"), nullable=True, index=True
    )
    exam_paper_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey(f"{PREFIX}exam_paper.id"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(20))
    cancel_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)


class CandidateRow(Base, TenantMixin, TimestampMixin):
    """One student's candidacy for one exam paper (PRD 5.6): schema only, nothing creates or reads these rows yet.

    The unique key implements the PRD rule "One per (exam paper, student)" within an organisation: `organisation_id` is
    part of the key. Nothing yet ties a candidate's organisation to its paper's organisation (no composite foreign
    key), so future candidate-creation logic must set the candidate's organisation from the paper. `organisation_id`
    is NOT NULL on this table only (the TenantMixin column is nullable): a unique key with a NULL member lets
    duplicates through on Postgres and SQLite alike. `student_id` carries the canonical `person_id` and is an external
    id (no foreign key). The cycle and course offering are copies of the paper's, as the contract and the PRD list
    them; nothing here keeps them equal.
    `eligibility_status` and `eligibility_reasons` have no default: the writer sets them. `eligibility_reasons` is the
    contract's list of `{code, detail}`; `JSON(none_as_null=True)` stores a Python None as SQL NULL, which NOT NULL
    rejects. `pending_inputs` (contract) is not stored: it belongs to the eligibility workstream."""

    __tablename__ = f"{PREFIX}candidate"
    __table_args__ = (
        UniqueConstraint(
            "organisation_id", "exam_paper_id", "student_id", name="uq_examinations_candidate_paper_student"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    organisation_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)  # NOT NULL here only
    exam_cycle_id: Mapped[str] = mapped_column(String(36), ForeignKey(f"{PREFIX}exam_cycle.id"), index=True)
    exam_paper_id: Mapped[str] = mapped_column(String(36), ForeignKey(f"{PREFIX}exam_paper.id"))
    course_offering_id: Mapped[str] = mapped_column(String(36))
    student_id: Mapped[str] = mapped_column(String(36))
    eligibility_status: Mapped[str] = mapped_column(String(20))
    eligibility_reasons: Mapped[list] = mapped_column(JSON(none_as_null=True), nullable=False)
    overridden_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    override_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    determined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MarkEntryRow(Base, TenantMixin, TimestampMixin):
    """One candidate's marks for their paper (PRD FR-10 to FR-12): entered by an evaluator, adjusted by a moderator, then
    locked. The paper is the candidate's (`candidate.exam_paper_id`), so it is not repeated here.

    One row per candidate: the key is the candidate id alone, a globally unique id, so it carries no nullable
    `organisation_id` member (the candidate table's reason for NOT NULL). `marks_obtained` is NULL when `absent`;
    the original marks are never changed by moderation, which only sets `moderation_delta` (the adjustment to the
    original, replaced by a later moderation, not added to it), `moderation_reason` and `moderated_by`. The final marks
    are `marks_obtained + moderation_delta`, computed, not stored. Rows are never hard-deleted."""

    __tablename__ = f"{PREFIX}mark_entry"
    __table_args__ = (UniqueConstraint("candidate_id", name="uq_examinations_mark_entry_candidate"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    candidate_id: Mapped[str] = mapped_column(String(36), ForeignKey(f"{PREFIX}candidate.id"))
    marks_obtained: Mapped[Decimal | None] = mapped_column(MARKS, nullable=True)
    absent: Mapped[bool] = mapped_column(Boolean, default=False)
    entered_by: Mapped[str] = mapped_column(String(36))
    entered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    moderation_delta: Mapped[Decimal | None] = mapped_column(MARKS, nullable=True)
    moderation_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    moderated_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(20))


class OfferingRef(Base, TenantMixin, TimestampMixin):
    """Read model of an academic-management course offering (PRD section 9), for the papers of an offering and the
    reports that group by department. Written by the `offering.created` and `offering.status-changed` consumers
    (application/consumers.py). `offering.updated` and `course.*` carry no new values, so they are not consumed
    (docs/reviewer-decisions.md).

    Events are delivered unordered, so a status change can arrive before the creation: the row then exists with only
    its id and status, and the creation-event columns stay NULL until the creation arrives. A row is *known* only once
    `academic_period_id` is set. `status` is NULL until an event reports it: `offering.created` carries none.
    `status_as_of` is the envelope `occurred_at` of the event that set `status`, so an older status change never
    replaces a newer one. `department_id` is NULL when the event carried none."""

    __tablename__ = f"{PREFIX}offering_ref"
    __table_args__ = (UniqueConstraint("organisation_id", "course_offering_id", name="uq_examinations_offering_ref"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    course_offering_id: Mapped[str] = mapped_column(String(36))
    course_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    academic_period_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    course_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    course_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    credits: Mapped[Decimal | None] = mapped_column(CREDITS, nullable=True)
    department_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status_as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PersonAccount(Base, TenantMixin, TimestampMixin):
    """Which student-information person a sign-in account is (`student-information.person.account-linked`). A student's
    own reads (`/me/exam-schedule`, `/me/results`, `/me/hall-tickets`) name the caller by identity user id, while candidates,
    results and tickets are kept under the person id; this row maps one to the other. One row per person; `identity_user_id`
    is null once the link is cleared. `linked_as_of` is the envelope time of the event that set the row, so an older event
    never replaces it."""

    __tablename__ = f"{PREFIX}person_account"
    __table_args__ = (
        UniqueConstraint("organisation_id", "person_id", name="uq_examinations_person_account"),
        Index("ix_examinations_person_account_user", "organisation_id", "identity_user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    person_id: Mapped[str] = mapped_column(String(36))
    identity_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    linked_as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PersonStatus(Base, TenantMixin, TimestampMixin):
    """A student-information person's status (`person.created` and `person.status-changed`), the source of the
    eligibility input "student status" (FR-7). Kept as received: the module maps it to an outcome in domain/eligibility.py and
    never decides what a status means for the person. One row per person; `status_as_of` is the envelope time of the event that
    set it, so an older event never replaces a newer one."""

    __tablename__ = f"{PREFIX}person_status"
    __table_args__ = (UniqueConstraint("organisation_id", "person_id", name="uq_examinations_person_status"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    person_id: Mapped[str] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(40))
    status_as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RegistrationRef(Base, TenantMixin, TimestampMixin):
    """Read model of an enrolment-registration course registration (PRD section 9), the source of who may become a
    candidate. Written by the `course-registration.confirmed` and `.withdrawn` consumers (application/consumers.py).

    Events are delivered unordered, so a withdrawal can arrive before the confirmation: the row then exists with
    `status = withdrawn` and no `academic_period_id` or `registration_type`, which the confirmation fills in without
    undoing the withdrawal (a registration is withdrawn for good, as in academic-management's roster). A row is *known*
    for a cycle only once `academic_period_id` and `registration_type` are set. `person_id` is the canonical student id."""

    __tablename__ = f"{PREFIX}registration_ref"
    __table_args__ = (
        UniqueConstraint("organisation_id", "registration_id", name="uq_examinations_registration_ref"),
        Index("ix_examinations_registration_ref_offering", "organisation_id", "course_offering_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    registration_id: Mapped[str] = mapped_column(String(36))
    person_id: Mapped[str] = mapped_column(String(36))
    course_offering_id: Mapped[str] = mapped_column(String(36))
    academic_period_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    registration_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status: Mapped[str] = mapped_column(String(20))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ResultRow(Base, TenantMixin, TimestampMixin):
    """One student's result in one course offering and exam cycle, one row per version (PRD FR-13 to FR-17). A revision adds
    a row with the next `version` and turns the previous one `superseded`; no row is deleted. `components` holds the
    contract's ComponentScore list as computed. `student_id` carries the canonical `person_id`. Status runs
    computed, pending_approval (in platform/workflow), approved, published, or superseded (`department_approved` is
    legacy, from the retired module-owned approval)."""

    __tablename__ = f"{PREFIX}result"
    __table_args__ = (
        UniqueConstraint(
            "organisation_id",
            "exam_cycle_id",
            "student_id",
            "course_offering_id",
            "version",
            name="uq_examinations_result_version",
        ),
        Index("ix_examinations_result_cycle", "organisation_id", "exam_cycle_id", "status"),
        Index("ix_examinations_result_student", "organisation_id", "student_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    exam_cycle_id: Mapped[str] = mapped_column(String(36), ForeignKey(f"{PREFIX}exam_cycle.id"))
    student_id: Mapped[str] = mapped_column(String(36))
    course_offering_id: Mapped[str] = mapped_column(String(36))
    version: Mapped[int] = mapped_column(Integer, default=1)
    components: Mapped[list] = mapped_column(JSON(none_as_null=True), nullable=False)
    weighted_percent: Mapped[Decimal] = mapped_column(PERCENT)
    grade: Mapped[str] = mapped_column(String(20))
    grade_point: Mapped[Decimal] = mapped_column(POINTS)
    passed: Mapped[bool] = mapped_column(Boolean)
    status: Mapped[str] = mapped_column(String(20))
    computed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # The platform/workflow request the result was submitted in (its `examinations.result_set` id and the request id).
    approval_set_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    approval_request_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    department_approved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    department_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revision_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    revised_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class HallTicketRow(Base, TenantMixin, TimestampMixin):
    """One student's hall ticket for one exam cycle (PRD FR-8). `exam_paper_ids` lists the papers the student is eligible for
    when it was issued. At most one ticket per student and cycle is current (issued or withheld): a partial unique index
    enforces it, and a revoked ticket is kept, so issuing again makes a new row. `document_id` is the platform/documents file
    of the ticket, null until that client exists in packages/sdk. `student_id` carries the canonical `person_id`."""

    __tablename__ = f"{PREFIX}hall_ticket"
    __table_args__ = (
        Index(
            "uq_examinations_hall_ticket_current",
            "organisation_id",
            "exam_cycle_id",
            "student_id",
            unique=True,
            postgresql_where=text("status in ('issued', 'withheld')"),
            sqlite_where=text("status in ('issued', 'withheld')"),
        ),
        Index("ix_examinations_hall_ticket_student", "organisation_id", "student_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    exam_cycle_id: Mapped[str] = mapped_column(String(36), ForeignKey(f"{PREFIX}exam_cycle.id"), index=True)
    student_id: Mapped[str] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(20))
    exam_paper_ids: Mapped[list] = mapped_column(JSON(none_as_null=True), nullable=False)
    document_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    issued_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class ProcessedEvent(Base, TenantMixin, TimestampMixin):
    """The envelope ids this module has already applied, per organisation: delivery is at-least-once, so a handler
    that finds its event id here does nothing (platform/event-bus/contracts/events.yaml, idempotency)."""

    __tablename__ = f"{PREFIX}processed_event"
    __table_args__ = (UniqueConstraint("organisation_id", "event_id", name="uq_examinations_processed_event"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    event_id: Mapped[str] = mapped_column(String(36))
    name: Mapped[str] = mapped_column(String(120))


class AuditEntry(Base, TenantMixin):
    """Who changed what and when, for every state change (FR-19). Interim, until the audit SDK ships: the columns follow
    platform/audit's `Record` so each row can be backfilled to `POST /records` with its `client_token`, which makes the
    backfill idempotent. `before` and `after` hold changed fields only, never a whole entity or personal details."""

    __tablename__ = f"{PREFIX}audit_entry"
    __table_args__ = (
        Index("ix_examinations_audit_entity", "organisation_id", "entity_type", "entity_id"),
        UniqueConstraint("organisation_id", "client_token", name="uq_examinations_audit_client_token"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    client_token: Mapped[str] = mapped_column(String(120))
    actor: Mapped[str | None] = mapped_column(String(36), nullable=True)
    action: Mapped[str] = mapped_column(String(60))
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(36))
    summary: Mapped[str] = mapped_column(String(300))
    before: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)  # SQL NULL, not JSON null
    after: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


TABLES = [
    m.__table__
    for m in (
        GradingSchemeRow,
        GradingBandRow,
        ExamCycleRow,
        AssessmentSchemeRow,
        AssessmentComponentRow,
        ExamPaperRow,
        ExamSessionRow,
        ExamSessionPaperRow,
        ExamDutyRow,
        CandidateRow,
        MarkEntryRow,
        OfferingRef,
        RegistrationRef,
        ResultRow,
        HallTicketRow,
        PersonAccount,
        PersonStatus,
        ProcessedEvent,
        AuditEntry,
    )
]
