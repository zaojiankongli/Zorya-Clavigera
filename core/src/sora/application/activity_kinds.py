"""Which artifact kind an activity produces (goals-life §17 criterion 1).

``ActivityStepService._commit_success`` used to hardcode ``kind="note"``, so a
``reading`` step and a ``story`` step left byte-identical rows behind: the
``kind`` column was written faithfully, but the value was always the same
constant. The ledger therefore could not tell "she worked through some
material" from "she wrote a passage", which is exactly the ambiguity §17
forbids -- progress that cannot be told apart from a different kind of
progress is progress nobody can audit.

So the mapping is declared here, once, and looked up by name:

- it is an **explicit allow-list**, not a prefix guess or a ``getattr`` default,
  so adding an activity kind without registering it here is a loud failure at
  commit time rather than another silent ``note``;
- ``reading -> note`` is deliberate. A material understanding genuinely IS a
  note. The point is not to relabel it -- it is that ``reading`` and ``story``
  stop being indistinguishable.

``memory_curation`` keeps ``note``: the local curator reorganizes what the
project already holds and produces no new artifact kind of its own.
"""

from __future__ import annotations

# activity_kind -> artifact kind id, both from their own closed sets.
# Extend this whenever a new executor is registered; the fail-closed lookup
# below is what makes forgetting to do so visible instead of quiet.
ARTIFACT_KIND_FOR_ACTIVITY: dict[str, str] = {
    "reading": "note",
    "story": "story",
    "memory_curation": "note",
}


class UnknownActivityKindError(ValueError):
    """An activity kind with no declared artifact kind.

    Raised rather than defaulted on purpose: a default is how the original
    bug looked. Refusing to commit is the only outcome that cannot turn into
    a plausible-looking wrong row.
    """


def artifact_kind_for(activity_kind: str) -> str:
    """The declared artifact kind for ``activity_kind``.

    Raises :class:`UnknownActivityKindError` when the kind was never
    registered. Callers translate that into a step refusal.
    """
    try:
        return ARTIFACT_KIND_FOR_ACTIVITY[activity_kind]
    except KeyError:
        raise UnknownActivityKindError(
            f"no artifact kind declared for activity kind: {activity_kind}"
        ) from None