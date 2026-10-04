"""A finished step becomes a *candidate* observation, not a personality claim (C3.2).

The step service only reports a success it can prove: the artifact is written in
the same transaction as the project revision, so "succeeded" cannot exist without
something viewable behind it. That is the strongest "she actually did something"
the system has, and it is exactly what reflection is supposed to be built on.

It is still one observation of one step, not evidence of a trait. So what lands
here is a *provisional* reflection: readable by the person for confirmation, kept
out of the authoritative prompt feed until someone confirms it. The marker is the
point of the module, not a decoration -- see the C3.3 reasoning in
`cognition/reflection.py:list_active`.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.reflection import ReflectionStore
from sora.cognition.sources import SourceValidationError

logger = logging.getLogger(__name__)

CANDIDATE_KIND = "step_outcome"

# The artifact row is the one thing a succeeded step is guaranteed to have
# produced (INV-05: it is written in the same transaction as the project
# revision). Its declared source ref is *not* guaranteed to be a real row --
# the step boundary only checks that a source id is present, not that it exists
# (see the F-4 finding in docs/compose/spec/c3-reflection-audit-20261004.md) --
# so it cannot be an observation's ground. The project title is what makes the
# sentence refer to something instead of floating free.
_LINEAGE_SQL = text(
    """
SELECT sp.title
FROM project_artifacts pa
JOIN shared_projects sp ON sp.project_id = pa.project_id
WHERE pa.artifact_id = :artifact_id
"""
)


def make_step_success_observer(
    engine: AsyncEngine, reflection: ReflectionStore
) -> Any:
    """Build the post-commit observer the step service calls for succeeded steps.

    One candidate per artifact, ever: a retry after a lost response reports the
    same success again, and `record_candidate_once` keys on the artifact id so a
    replay is not observed twice.
    """

    async def observe(snapshot: Any) -> None:
        artifact_id = str(snapshot.completed_artifact_id)
        async with engine.connect() as conn:
            title = (await conn.execute(_LINEAGE_SQL, {"artifact_id": artifact_id})).scalar()
        if title is None:
            # The project or its artifact is no longer in this database. There is
            # nothing to be an observation *of*, and inventing one from a step id
            # alone would be the kind of claim C3 exists to stop.
            logger.info("step outcome skipped: artifact %s has no lineage", artifact_id)
            return

        refs = [f"project_artifact:{artifact_id}"]
        text_content = f"她把「{title}」的一步做完了，留下了可以看的产物。"


        try:
            created = await reflection.record_candidate_once(
                kind=CANDIDATE_KIND,
                text_content=text_content,
                evidence=refs,
                dedupe_key=artifact_id,
            )
        except SourceValidationError as exc:
            # Fail-closed by design: the cited sources went away while we were
            # reacting to them. The step's truth is already committed; only the
            # observation of it needs live sources.
            logger.info("step outcome candidate refused: %s", exc)
            return
        if created is None:
            return
        logger.debug(
            "step outcome candidate recorded",
            extra={"step_id": snapshot.step_id, "reflection_id": created["reflection_id"]},
        )

    return observe
