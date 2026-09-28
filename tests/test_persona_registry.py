from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from sora.persona.registry import (
    DEFAULT_PERSONA_PROFILE_REGISTRY,
    PersonaBlockSpec,
    PersonaProfile,
    PersonaProfileRegistry,
)


def _block(block_id: str = "persona.identity", order: int = 10) -> PersonaBlockSpec:
    return PersonaBlockSpec(
        id=block_id,
        version="1",
        order=order,
        section="persona",
        text="身份文本",
    )


def test_block_spec_is_immutable() -> None:
    block = _block()
    with pytest.raises(FrozenInstanceError):
        block.text = "改写"  # type: ignore[misc]


def test_empty_id_is_rejected() -> None:
    with pytest.raises(ValueError, match="id"):
        _block(block_id="  ")


def test_registry_register_returns_new_registry_and_keeps_old() -> None:
    registry = PersonaProfileRegistry()
    profile = PersonaProfile(
        id="conversation-v1",
        version="1",
        blocks=(_block(),),
    )
    extended = registry.register(profile)

    assert registry.select("conversation-v1") is None
    assert extended.select("conversation-v1") is profile
    assert extended is not registry


def test_select_unknown_profile_fails_closed() -> None:
    registry = PersonaProfileRegistry().register(
        PersonaProfile(id="conversation-v1", version="1", blocks=(_block(),))
    )
    assert registry.select("no-such-profile") is None
    assert registry.select("") is None


def test_duplicate_profile_id_is_rejected() -> None:
    registry = PersonaProfileRegistry().register(
        PersonaProfile(id="conversation-v1", version="1", blocks=(_block(),))
    )
    with pytest.raises(ValueError, match="conversation-v1"):
        registry.register(
            PersonaProfile(id="conversation-v1", version="2", blocks=(_block(order=20),))
        )


def test_duplicate_block_ids_or_orders_are_rejected() -> None:
    with pytest.raises(ValueError, match="id"):
        PersonaProfile(
            id="conversation-v1",
            version="1",
            blocks=(_block(), _block()),
        )
    with pytest.raises(ValueError, match="order"):
        PersonaProfile(
            id="conversation-v1",
            version="1",
            blocks=(
                _block(order=10),
                _block(block_id="persona.style", order=10),
            ),
        )


def test_default_registry_exposes_allow_listed_conversation_profile() -> None:
    profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select("conversation-v1")
    assert profile is not None
    assert profile.id == "conversation-v1"
    ordered = sorted(profile.blocks, key=lambda block: block.order)
    assert [block.id for block in profile.blocks] == [block.id for block in ordered]
    assert len({block.id for block in profile.blocks}) == len(profile.blocks)
    joined = "\n".join(block.text for block in profile.blocks)
    # Hard persona constraints stay in the static profile.
    assert "共同经历" in joined
    assert "离线" in joined or "没有" in joined


def test_registry_never_imports_user_modules_or_calls_callables() -> None:
    # The registry only holds frozen dataclasses; any callable-shaped payload is
    # rejected at construction, so nothing user-supplied can execute later.
    with pytest.raises(ValueError, match="text"):
        PersonaBlockSpec(
            id="persona.bad",
            version="1",
            order=10,
            section="persona",
            text=lambda: "boom",  # type: ignore[arg-type,misc]
        )
    assert not hasattr(PersonaProfileRegistry, "load_directory")
    assert not hasattr(PersonaProfileRegistry, "import_module")
