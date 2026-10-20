"""Typed seams for shared-project state.

The first activity implementation returned unstructured dictionaries and
treated every contribution as a story paragraph.  That was enough for C0, but
it made the next project kind require another set of UI and SQL special cases.
This module is deliberately boring: immutable value objects and a static
allow-list of artifact kinds.  Runtime code can add a new kind by composing a
new registry; it never executes code discovered from the data directory.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal

ProjectActor = Literal["user", "companion", "system"]
ProjectOwner = Literal["shared", "companion"]
ProjectStatus = Literal["active", "paused", "done", "invalidated"]
ContributionStatus = Literal[
    "recorded",
    "proposed",
    "in_progress",
    "completed",
    "blocked",
    "cancelled",
    "invalidated",
]
QuestionStatus = Literal["open", "answered", "dismissed", "invalidated"]
DecisionStatus = Literal["proposed", "accepted", "superseded", "invalidated"]
NextStepStatus = Literal[
    "proposed", "ready", "waiting", "completed", "cancelled", "invalidated"
]

PROJECT_ACTORS = frozenset({"user", "companion", "system"})
PROJECT_OWNERS = frozenset({"shared", "companion"})
PROJECT_STATUSES = frozenset({"active", "paused", "done", "invalidated"})
CONTRIBUTION_STATUSES = frozenset(
    {
        "recorded",
        "proposed",
        "in_progress",
        "completed",
        "blocked",
        "cancelled",
        "invalidated",
    }
)
QUESTION_STATUSES = frozenset({"open", "answered", "dismissed", "invalidated"})
DECISION_STATUSES = frozenset({"proposed", "accepted", "superseded", "invalidated"})
# A disagreement is born open and ends settled or forgotten -- there is no
# "proposed" half-state, because a divergence either stands between the
# two participants or it does not.
DISAGREEMENT_STATUSES = frozenset({"open", "settled", "invalidated"})
NEXT_STEP_STATUSES = frozenset(
    {"proposed", "ready", "waiting", "completed", "cancelled", "invalidated"}
)


def normalize_actor(value: str) -> ProjectActor:
    normalized = value.strip().casefold()
    if normalized in {"assistant", "sora"}:
        normalized = "companion"
    if normalized not in PROJECT_ACTORS:
        raise ValueError(f"invalid project actor: {value}")
    return normalized  # type: ignore[return-value]


def normalize_owner(value: str) -> ProjectOwner:
    """``shared`` is today's 共同项目 and needs no consent; ``companion`` is hers.

    The distinction is the design review's owner/参与者 semantics: a companion-owned
    project is not a SharedProject masquerading as an independent life -- it is the
    same storage with an explicit owner column and a consent gate in front of every
    companion write.
    """

    normalized = value.strip().casefold()
    if normalized not in PROJECT_OWNERS:
        raise ValueError(f"invalid project owner: {value}")
    return normalized  # type: ignore[return-value]


def _require_choice(value: str, choices: frozenset[str], *, label: str) -> str:
    normalized = value.strip()
    if normalized not in choices:
        raise ValueError(f"invalid {label}: {value}")
    return normalized


@dataclass(frozen=True, slots=True)
class ProjectArtifactKind:
    """Static metadata for one project artifact/contribution kind."""

    id: str
    label: str
    allows_companion_completion: bool = True

    def __post_init__(self) -> None:
        if not self.id.strip() or not self.label.strip():
            raise ValueError("project artifact kind id and label must be non-empty")


@dataclass(frozen=True, slots=True)
class ProjectArtifactRegistry:
    """Immutable allow-listed artifact kinds.

    This is the extension seam for future shared projects (outline, research
    note, design task, and so on).  The registry contains metadata only; it
    does not load or execute implementation code.
    """

    kinds: tuple[ProjectArtifactKind, ...]

    def __post_init__(self) -> None:
        ids = [item.id for item in self.kinds]
        if len(ids) != len(set(ids)):
            raise ValueError("project artifact kind ids must be unique")
        object.__setattr__(self, "kinds", tuple(self.kinds))

    @classmethod
    def from_kinds(cls, kinds: Iterable[ProjectArtifactKind]) -> ProjectArtifactRegistry:
        return cls(tuple(kinds))

    def register(self, kind: ProjectArtifactKind) -> ProjectArtifactRegistry:
        return type(self)(self.kinds + (kind,))

    def contains(self, kind_id: str) -> bool:
        return any(kind.id == kind_id for kind in self.kinds)

    def get(self, kind_id: str) -> ProjectArtifactKind:
        for kind in self.kinds:
            if kind.id == kind_id:
                return kind
        raise ValueError(f"unknown project artifact kind: {kind_id}")


DEFAULT_PROJECT_ARTIFACT_REGISTRY = ProjectArtifactRegistry.from_kinds(
    (
        ProjectArtifactKind("story", "共同故事"),
        ProjectArtifactKind("outline", "共同大纲"),
        ProjectArtifactKind("note", "共同笔记"),
        ProjectArtifactKind("decision", "共同决策记录"),
    )
)


@dataclass(frozen=True, slots=True)
class ProjectVersion:
    artifact_id: str
    project_id: str
    version: int
    content: str
    actor: ProjectActor
    kind: str
    status: ContributionStatus
    source_evidence_id: str | None
    revision: int
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "artifact_id": self.artifact_id,
            "project_id": self.project_id,
            "version": self.version,
            "content": self.content,
            "author": self.actor,
            "actor": self.actor,
            "kind": self.kind,
            "status": self.status,
            "source_evidence_id": self.source_evidence_id,
            "revision": self.revision,
            "created_at": self.created_at,
        }


@dataclass(frozen=True, slots=True)
class Contribution:
    contribution_id: str
    project_id: str
    actor: ProjectActor
    text: str
    kind: str
    status: ContributionStatus
    source_evidence_id: str | None
    revision: int
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.contribution_id,
            "project_id": self.project_id,
            "author": self.actor,
            "actor": self.actor,
            "text": self.text,
            "kind": self.kind,
            "status": self.status,
            "source_evidence_id": self.source_evidence_id,
            "revision": self.revision,
            "created_at": self.created_at,
        }


@dataclass(frozen=True, slots=True)
class Decision:
    decision_id: str
    project_id: str
    actor: ProjectActor
    question: str
    selected_option: str
    rationale: str
    status: DecisionStatus
    source_evidence_id: str | None
    revision: int
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "project_id": self.project_id,
            "actor": self.actor,
            "question": self.question,
            "selected_option": self.selected_option,
            "rationale": self.rationale,
            "status": self.status,
            "source_evidence_id": self.source_evidence_id,
            "revision": self.revision,
            "created_at": self.created_at,
        }


@dataclass(frozen=True, slots=True)
class OpenQuestion:
    question_id: str
    project_id: str
    question: str
    actor: ProjectActor
    status: QuestionStatus
    source_evidence_id: str | None
    revision: int
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.question_id,
            "project_id": self.project_id,
            "question": self.question,
            "actor": self.actor,
            "status": self.status,
            "source_evidence_id": self.source_evidence_id,
            "revision": self.revision,
            "created_at": self.created_at,
        }


@dataclass(frozen=True, slots=True)
class Disagreement:
    """One still-standing (or settled) divergence between the participants.

    Kept apart from :class:`Decision` on purpose: a decision records the
    choice that was made, a disagreement records the two positions that
    had not converged when the choice was still open. §10's
    「需要用户选择时进入 waiting，不替用户决定」 is only checkable if the
    positions themselves survive the choice.
    """

    disagreement_id: str
    project_id: str
    topic: str
    position: str
    actor: ProjectActor
    status: str
    source_evidence_id: str | None
    revision: int
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.disagreement_id,
            "project_id": self.project_id,
            "topic": self.topic,
            "position": self.position,
            "actor": self.actor,
            "status": self.status,
            "source_evidence_id": self.source_evidence_id,
            "revision": self.revision,
            "created_at": self.created_at,
        }


@dataclass(frozen=True, slots=True)
class NextStep:
    next_step_id: str
    project_id: str
    text: str
    actor: ProjectActor
    status: NextStepStatus
    waiting_on: str | None
    source_evidence_id: str | None
    revision: int
    created_at: str
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "next_step_id": self.next_step_id,
            "project_id": self.project_id,
            "text": self.text,
            "actor": self.actor,
            "status": self.status,
            "waiting_on": self.waiting_on,
            "source_evidence_id": self.source_evidence_id,
            "revision": self.revision,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True, slots=True)
class SharedProject:
    project_id: str
    title: str
    kind: str
    status: ProjectStatus
    current_version: int
    shared_goal: str
    participant_roles: dict[str, str]
    waiting_on: str | None
    source_evidence_id: str | None
    revision: int
    created_at: str
    updated_at: str
    owner: str = "shared"
    versions: tuple[ProjectVersion, ...] = ()
    contributions: tuple[Contribution, ...] = ()
    decisions: tuple[Decision, ...] = ()
    open_questions: tuple[OpenQuestion, ...] = ()
    disagreements: tuple[Disagreement, ...] = ()
    next_step: NextStep | None = None
    artifact_count: int = 0
    has_more_artifacts: bool = False

    def timeline(self) -> list[dict[str, Any]]:
        """One chronological trail of the project's reasoning (P-58).

        The panel could show the decisions, the open questions and the
        disagreements -- but each in its own list, and each WITHOUT a time. So
        the user could not see when anything happened, nor in what order the
        reasoning unfolded: "why are we doing this" had no answer, because a
        decision that came before a question looked like one that came after.

        This merges them into one trail, oldest first. **No new facts**: every
        row is a row the project already holds, with its own created_at. The
        versions stay out of it on purpose (D2.3: the work itself comes first,
        in its own section).
        """
        rows: list[dict[str, Any]] = []
        for decision in self.decisions:
            text = f"{decision.question} -> {decision.selected_option}"
            if decision.rationale:
                text = f"{text}: {decision.rationale}"
            rows.append(
                {
                    "at": decision.created_at,
                    "kind": "decision",
                    "who": decision.actor,
                    "text": text,
                    "id": decision.decision_id,
                    "status": decision.status,
                }
            )
        for question in self.open_questions:
            rows.append(
                {
                    "at": question.created_at,
                    "kind": "question",
                    "who": question.actor,
                    "text": question.question,
                    "id": question.question_id,
                    "status": question.status,
                }
            )
        for disagreement in self.disagreements:
            rows.append(
                {
                    "at": disagreement.created_at,
                    "kind": "disagreement",
                    "who": disagreement.actor,
                    "text": f"{disagreement.topic}: {disagreement.position}",
                    "id": disagreement.disagreement_id,
                    "status": disagreement.status,
                }
            )
        # The order is the point of the trail, so it is sorted by the row's own
        # timestamp; the kind breaks a tie so the order is deterministic.
        rows.sort(key=lambda row: (str(row["at"]), str(row["kind"]), str(row["id"])))
        return rows

    def to_dict(self) -> dict[str, Any]:
        versions = [item.to_dict() for item in self.versions]
        return {
            "project_id": self.project_id,
            "title": self.title,
            "kind": self.kind,
            "status": self.status,
            "current_version": self.current_version,
            "shared_goal": self.shared_goal,
            "participant_roles": dict(self.participant_roles),
            "owner": self.owner,
            "waiting_on": self.waiting_on,
            "source_evidence_id": self.source_evidence_id,
            "revision": self.revision,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            # ``artifacts`` is the C0-compatible name; ``versions`` makes the
            # typed lifecycle contract explicit for new clients.
            "artifacts": versions,
            "versions": versions,
            "contributions": [item.to_dict() for item in self.contributions],
            "decisions": [item.to_dict() for item in self.decisions],
            "open_questions": [item.to_dict() for item in self.open_questions],
            "disagreements": [item.to_dict() for item in self.disagreements],
            # The trail the panel shows: the project's reasoning in order, each
            # row with the time it happened (P-58).
            "timeline": self.timeline(),
            "next_step": self.next_step.to_dict() if self.next_step else None,
            "artifact_count": self.artifact_count,
            "has_more_artifacts": self.has_more_artifacts,
        }


def validate_contribution(
    *,
    actor: str,
    status: str,
    source_evidence_id: str | None,
    kind: str,
    registry: ProjectArtifactRegistry = DEFAULT_PROJECT_ARTIFACT_REGISTRY,
) -> tuple[ProjectActor, ContributionStatus, ProjectArtifactKind]:
    normalized_actor = normalize_actor(actor)
    normalized_status = _require_choice(
        status, CONTRIBUTION_STATUSES, label="contribution status"
    )
    artifact_kind = registry.get(kind.strip())
    # A planned assistant action is not a completed artifact.  Evidence is the
    # minimum runtime proof that a companion/tool-backed action really ran.
    if (
        normalized_actor == "companion"
        and normalized_status == "completed"
        and not (source_evidence_id and source_evidence_id.strip())
        and artifact_kind.allows_companion_completion
    ):
        raise ValueError("companion completion requires source evidence")
    return (
        normalized_actor,
        normalized_status,  # type: ignore[return-value]
        artifact_kind,
    )


def validate_project_status(value: str) -> ProjectStatus:
    return _require_choice(value, PROJECT_STATUSES, label="project status")  # type: ignore[return-value]


def validate_question_status(value: str) -> QuestionStatus:
    return _require_choice(value, QUESTION_STATUSES, label="question status")  # type: ignore[return-value]


def validate_decision_status(value: str) -> DecisionStatus:
    return _require_choice(value, DECISION_STATUSES, label="decision status")  # type: ignore[return-value]


def validate_next_step_status(value: str) -> NextStepStatus:
    return _require_choice(value, NEXT_STEP_STATUSES, label="next-step status")  # type: ignore[return-value]
