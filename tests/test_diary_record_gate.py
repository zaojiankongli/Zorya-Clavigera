"""P-264: when the day is a record rather than her prose.

P-263 measured that every page in the inner-space journey is `written`, because
that journey pins SORA_MODEL_PROFILE to openai-compatible-default with a local
fixture gateway. This turns the question into an executable one:

- no model -> record;
- profile offline-v1 -> record (even with an injected object);
- any other profile -> prose.
"""

from __future__ import annotations

from sora.application.diary import DiaryWriter


class _Model:
    def __init__(self, profile_id: str) -> None:
        self.profile_id = profile_id


def test_no_model_means_no_prose() -> None:
    assert DiaryWriter(None, None).available() is False


def test_the_offline_profile_means_no_prose() -> None:
    """A model object alone is not enough: offline-v1 cannot write prose either."""

    assert DiaryWriter(None, _Model('offline-v1')).available() is False


def test_a_real_profile_may_write_prose() -> None:
    assert DiaryWriter(None, _Model('openai-compatible-default')).available() is True
