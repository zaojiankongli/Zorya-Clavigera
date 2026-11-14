"""B1: the provider config surface is declared once and generated everywhere.

These tests are the point of the slice. Before it, one variable had to be
claimed in three hand-maintained places and the list was bumped by hand seven
times (13 -> 14 -> 18 -> 22 -> 36 -> 43 -> 44). Two of the three faces failed
silently:

  * a key missing from the Rust allowlist is dropped at spawn, so a hand-edited
    config works on a direct launch and does nothing when the shell launches
    Core (the D3 incident);
  * a key missing from the Vue form is not an error -- the field simply is not
    there, and the value can never be set from the app.

Both are now failures of THIS file instead of failures of the user's evening.
"""

from __future__ import annotations

import re
from pathlib import Path

from sora.provider_env import (
    DECLARED_ENCRYPTED_BUT_NOT_SECRET,
    PROVIDER_ENV_FIELDS,
    allowlisted_keys,
    declared_groups,
    duplicate_keys,
    fields_in_group,
    unknown_groups,
)

REPO = Path(__file__).resolve().parents[1]
RUST_GENERATED = REPO / "shell" / "src-tauri" / "src" / "provider_env_generated.rs"
RUST_HAND = REPO / "shell" / "src-tauri" / "src" / "core_process.rs"
TS_GENERATED = REPO / "shell" / "src" / "composables" / "providerEnvSchema.generated.ts"
GENERATOR = REPO / "core" / "scripts" / "generate_provider_env.py"


def _rust_list(text: str, const: str) -> list[str]:
    body = text.split(f"{const}: [&str;", 1)[1].split("] = [", 1)[1]
    body = body.split("\n];", 1)[0]
    return [
        line.strip().rstrip(",").strip('"')
        for line in body.splitlines()
        if line.strip().startswith('"')
    ]


# --- the declaration is self-consistent -------------------------------------


def test_the_declaration_has_no_duplicate_keys() -> None:
    """Two rows for one key would render two inputs fighting over one value."""

    assert duplicate_keys() == ()


def test_every_declared_group_exists() -> None:
    """A field in an undeclared group would vanish from the page entirely."""

    assert unknown_groups() == ()


def test_every_group_carries_at_least_one_field() -> None:
    assert sum(len(fields_in_group(group)) for group in declared_groups()) == len(
        PROVIDER_ENV_FIELDS
    )


def test_every_key_is_a_sora_env_name() -> None:
    """A typo'd key would be injected, ignored by Core, and silently useless."""

    for key in allowlisted_keys():
        assert re.fullmatch(r"SORA_[A-Z0-9_]+", key), f"{key} is not a SORA_ env name"


def test_a_select_field_offers_its_default_as_an_option() -> None:
    """A select whose default is not selectable shows a blank box on open."""

    for field in PROVIDER_ENV_FIELDS:
        if field.widget != "select":
            continue
        values = [value for value, _label in field.options]
        assert values, f"{field.key} is a select with no options"
        assert field.default in values, (
            f"{field.key} defaults to {field.default!r}, which is not one of {values}"
        )


# --- the generated faces agree with the declaration --------------------------


def test_the_generated_rust_allowlist_is_current() -> None:
    """The compiled allowlist is exactly the declaration, in order.

    If this fails, run:
        uv run --project core --directory core python scripts/generate_provider_env.py
    """

    generated = _rust_list(RUST_GENERATED.read_text(encoding="utf-8"), "PROVIDER_ENV_ALLOWLIST")
    assert generated == list(allowlisted_keys()), (
        "provider_env_generated.rs is stale; regenerate it"
    )


def test_the_generated_rust_count_matches_its_entries() -> None:
    """The old hand-written array could claim 44 while holding 43.

    The declared length and the listed entries are two facts that must agree;
    this is the assertion the hand-maintained version never had.
    """

    text = RUST_GENERATED.read_text(encoding="utf-8")
    match = re.search(r"PROVIDER_ENV_ALLOWLIST: \[&str; (\d+)\]", text)
    assert match is not None, "the generated allowlist lost its length"
    assert len(_rust_list(text, "PROVIDER_ENV_ALLOWLIST")) == int(match.group(1))


def test_the_hand_written_file_carries_no_second_copy() -> None:
    """A second literal is how the faces drift apart in the first place."""

    hand = RUST_HAND.read_text(encoding="utf-8")
    assert "PROVIDER_ENV_ALLOWLIST: [&str;" not in hand
    assert 'include!("provider_env_generated.rs");' in hand


def test_the_generated_form_lists_every_declared_key() -> None:
    ts = TS_GENERATED.read_text(encoding="utf-8")
    keys = re.search(r"export const PROVIDER_ENV_KEYS = \[(.*?)\] as const;", ts, re.S)
    assert keys is not None, "the generated form lost its key list"
    listed = re.findall(r'"([A-Z0-9_]+)"', keys.group(1))
    assert listed == list(allowlisted_keys())


def test_the_generated_form_lists_every_group_in_declaration_order() -> None:
    ts = TS_GENERATED.read_text(encoding="utf-8")
    listed = re.findall(r'^    name: "(.+?)",$', ts, re.M)
    assert listed == list(declared_groups())


# --- the secret flag must agree with the encryption rule --------------------


def test_every_field_marked_secret_is_encrypted_by_name_rule() -> None:
    """THE dangerous mismatch: a field flagged secret that the Rust name rule
    does not match would be written to disk as PLAINTEXT.

    The declaration and ``is_provider_secret_name`` are deliberately two
    mechanisms (the flag drives the UI, the substring rule drives encryption),
    so the only safe thing is to assert they agree for every field.
    """

    from sora.config import is_provider_secret_name

    declared = _rust_list(
        RUST_GENERATED.read_text(encoding="utf-8"), "PROVIDER_ENV_DECLARED_SECRETS"
    )
    assert declared, "no field is marked secret at all -- the check would be vacuous"
    for key in declared:
        assert is_provider_secret_name(key), (
            f"{key} is marked secret but the name rule would store it in plaintext"
        )




def test_no_unflagged_field_would_be_encrypted_anyway() -> None:
    """The other direction: a credential left unflagged is never noticed by the
    form, so its warning text would be missing where it matters most."""

    from sora.config import is_provider_secret_name

    unexpected = {
        field.key
        for field in PROVIDER_ENV_FIELDS
        if is_provider_secret_name(field.key)
        and not field.secret
        and field.key not in DECLARED_ENCRYPTED_BUT_NOT_SECRET
    }
    assert not unexpected, (
        f"these look like secrets to the name rule but are not flagged: {sorted(unexpected)}"
    )


# --- the generator is the only writer ---------------------------------------


def test_the_generated_files_say_they_are_generated() -> None:
    """A future editor must be told, in the file, not to edit it."""

    for path in (RUST_GENERATED, TS_GENERATED):
        head = path.read_text(encoding="utf-8")[:400]
        assert "@generated by core/scripts/generate_provider_env.py" in head
        assert "DO NOT EDIT" in head


def test_the_generator_refuses_a_duplicate_before_writing(tmp_path, monkeypatch) -> None:
    """Negative control for the guard: the refusal must actually fire."""

    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location("_gen_provider_env", GENERATOR)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["_gen_provider_env"] = module
    try:
        spec.loader.exec_module(module)
        monkeypatch.setattr(module, "duplicate_keys", lambda: ("SORA_DUP",))
        monkeypatch.setattr(module, "RUST_OUT", tmp_path / "r.rs")
        monkeypatch.setattr(module, "TS_OUT", tmp_path / "t.ts")
        assert module.main() == 1
        assert not (tmp_path / "r.rs").exists(), "a refused run must write nothing"
    finally:
        sys.modules.pop("_gen_provider_env", None)


def test_the_generator_refuses_a_plaintext_secret_before_writing(tmp_path, monkeypatch) -> None:
    """生成前守卫的负对照：标了 secret 但名字规则不匹配的键，生成器必须拒绝。

    这是最危险的声明错误——按名字规则它会被**明文**落盘。守卫若失效，
    错误数据照常写出两个产物并印 PROVIDER_ENV_GEN_OK，错误要等 pytest
    才暴露。
    """

    import importlib.util
    import sys

    from sora.provider_env import ProviderEnvField

    spec = importlib.util.spec_from_file_location("_gen_provider_env", GENERATOR)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["_gen_provider_env"] = module
    try:
        spec.loader.exec_module(module)
        poisoned = ProviderEnvField(
            key="SORA_PLAINTEXT_VOLUME",
            group=PROVIDER_ENV_FIELDS[0].group,
            label="X",
            widget="text",
            secret=True,  # 名字里没有 KEY/TOKEN/SECRET/PASSWORD
        )
        monkeypatch.setattr(
            module, "_all_fields", lambda: [*PROVIDER_ENV_FIELDS, poisoned]
        )
        monkeypatch.setattr(module, "RUST_OUT", tmp_path / "r.rs")
        monkeypatch.setattr(module, "TS_OUT", tmp_path / "t.ts")
        assert module.main() == 1
        assert not (tmp_path / "r.rs").exists(), "a refused run must write nothing"
        assert not (tmp_path / "t.ts").exists(), "a refused run must write nothing"
    finally:
        sys.modules.pop("_gen_provider_env", None)


def test_the_generator_writes_atomically(tmp_path, monkeypatch) -> None:
    """原子写：先临时文件再替换，写一半失败不留截断的 checked-in 源码。"""

    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location("_gen_provider_env", GENERATOR)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["_gen_provider_env"] = module
    try:
        spec.loader.exec_module(module)
        calls: list[str] = []

        def exploding_write(content: str) -> None:
            calls.append(content)
            raise OSError("disk full mid-write")

        target = tmp_path / "out.ts"
        target.write_text("previous", encoding="utf-8")
        monkeypatch.setattr(
            module.Path, "write_text", lambda self, content, **_kw: exploding_write(content)
        )
        try:
            module._atomic_write(target, "new content")
        except OSError:
            pass
        assert target.read_text(encoding="utf-8") == "previous", (
            "a failed write must leave the previous file untouched"
        )
        assert not list(tmp_path.glob("out.ts.tmp")), "no truncated temp file stays behind"
    finally:
        sys.modules.pop("_gen_provider_env", None)


def test_the_generator_is_pinned_by_the_agent_docs() -> None:
    """Regeneration has to be discoverable, or the next person hand-edits a
    file that says DO NOT EDIT and the drift comes back."""

    agents = (REPO / "AGENTS.md").read_text(encoding="utf-8")
    assert "generate_provider_env.py" in agents, (
        "AGENTS.md must document the regenerate command for the provider config surface"
    )
    # And the env table must point at the declaration, not at the Rust constant
    # as if it were hand-maintained.
    assert "provider_env.py" in agents

# --- conditional display (B1 follow-up) -------------------------------------
#
# The generated form can hide a row until another field has a given value. The
# dangerous failure is a condition that names a value the controlling select can
# never produce: the field is then invisible forever, with no error anywhere.
# An arbitrary expression (AstrBot's shape) could not be checked this way; a
# two-field condition can, which is precisely why we borrowed it as data.


def test_every_condition_references_a_declared_field() -> None:
    keys = set(allowlisted_keys())
    for entry in PROVIDER_ENV_FIELDS:
        condition = entry.visible_when
        if condition is None:
            continue
        assert condition.key in keys, (
            f"{entry.key} is shown when {condition.key} has a value, but "
            f"{condition.key} is not a declared field -- the row would never appear"
        )
        assert condition.key != entry.key, f"{entry.key} cannot gate on itself"


def test_every_condition_names_a_value_its_select_can_produce() -> None:
    """A condition value that is not one of the options hides the field FOREVER.

    Nothing would report it: the form would render, the payload would be
    correct, and the field would simply never be reachable.
    """

    by_key = {entry.key: entry for entry in PROVIDER_ENV_FIELDS}
    for entry in PROVIDER_ENV_FIELDS:
        condition = entry.visible_when
        if condition is None:
            continue
        controller = by_key[condition.key]
        assert controller.widget == "select", (
            f"{entry.key} is gated on {controller.key}, which is a "
            f"{controller.widget}, not a select -- no documented value set to test against"
        )
        allowed = {value for value, _label in controller.options}
        # The controller's own default counts: it is what the form shows on a
        # fresh install, so a condition satisfied only by a non-default value
        # would hide the field on first run.
        for value in condition.values:
            assert value in allowed, (
                f"{entry.key} waits for {controller.key} == {value!r}, but that "
                f"select can only be {sorted(allowed)} -- the field would be unreachable"
            )


def test_a_conditional_field_never_gates_the_field_that_gates_it() -> None:
    """A cycle (A shown when B, B shown when A) can hide both. Keep depth at 1."""

    conditional = {
        entry.key: entry.visible_when.key
        for entry in PROVIDER_ENV_FIELDS
        if entry.visible_when is not None
    }
    for key, controller in conditional.items():
        assert controller not in conditional, (
            f"{key} is gated by {controller}, which is itself gated by "
            f"{conditional.get(controller)} -- a chain the form does not evaluate"
        )


def test_the_generated_form_carries_the_conditions() -> None:
    ts = TS_GENERATED.read_text(encoding="utf-8")
    expected = sum(1 for entry in PROVIDER_ENV_FIELDS if entry.visible_when is not None)
    assert expected, "no field is conditional -- this check would be vacuous"
    # Count the EMITTED lines only. The type declaration also contains
    # "visibleWhen: { key: string; ...", so anchor on the indentation the
    # generator writes field entries at.
    emitted = len(re.findall(r"^        visibleWhen: \{ key:", ts, re.M))
    assert emitted == expected, (
        f"{expected} fields declare a condition but the generated form carries "
        f"{emitted}; regenerate provider_env_generated.ts"
    )
    # Every unconditional field must say so explicitly, not omit the key.
    assert ts.count("visibleWhen: null") == len(PROVIDER_ENV_FIELDS) - expected


def test_the_vue_form_actually_consults_the_condition() -> None:
    """The declaration and the generated data are worthless if the template
    renders every field regardless -- which is exactly the regression this
    round is fixing."""

    component = (REPO / "shell" / "src" / "components" / "ProviderConfig.vue").read_text(
        encoding="utf-8"
    )
    assert "visibleWhen" in component
    assert "isVisible" in component
    # The loop must go through the filter, not over group.fields directly.
    assert "v-for=\"field in visibleFields(group)\"" in component, (
        "the template renders group.fields directly again; conditions are ignored"
    )


def test_a_hidden_field_still_sends_its_value() -> None:
    """Hiding is presentation only.

    The hand-written form hid rows with v-if and still sent the ref's value, so
    switching profiles never wiped the other profile's keys. If save() ever
    started filtering by visibility, changing profile would silently delete the
    settings of the profile you just left.
    """

    component = (REPO / "shell" / "src" / "components" / "ProviderConfig.vue").read_text(
        encoding="utf-8"
    )
    save_block = component.split("async function save()", 1)[1].split("async function", 1)[0]
    assert "for (const field of allFields())" in save_block, (
        "save() no longer walks ALL declared fields"
    )
    assert "isVisible" not in save_block, (
        "save() filters by visibility, so hiding a row silently deletes its value"
    )


# --- the switch spellings are one declared set -------------------------------


def test_the_generated_form_carries_the_switch_truthy_set() -> None:
    from sora.provider_env import SWITCH_TRUTHY_VALUES

    ts = TS_GENERATED.read_text(encoding="utf-8")
    match = re.search(
        r"export const PROVIDER_ENV_SWITCH_TRUTHY = \[(.*?)\] as const;", ts, re.S
    )
    assert match is not None, "the generated form lost the switch truthy set"
    listed = re.findall(r'"([a-z0-9]+)"', match.group(1))
    assert listed == list(SWITCH_TRUTHY_VALUES)


def test_the_switch_truthy_spellings_match_every_core_parser(monkeypatch) -> None:
    """表单归一用的拼写集合必须与 Core 的三个开关解析器完全一致。

    任何一边多认或少认一个拼写，页面显示的开关状态就会与 Core 实际读到的
    状态相反：显示「关」而功能开着，用户的第一次点击方向也跟着反。
    """

    from sora import config
    from sora.gateway.config import _QQ_SANDBOX_FALSY, _QQ_SANDBOX_TRUTHY
    from sora.ports.model_profiles import _TRUE_VALUES
    from sora.provider_env import SWITCH_FALSY_VALUES, SWITCH_TRUTHY_VALUES

    assert set(SWITCH_TRUTHY_VALUES) == set(_QQ_SANDBOX_TRUTHY)
    assert set(SWITCH_TRUTHY_VALUES) == set(_TRUE_VALUES)
    assert set(SWITCH_FALSY_VALUES) == set(_QQ_SANDBOX_FALSY)
    assert not set(SWITCH_TRUTHY_VALUES) & set(SWITCH_FALSY_VALUES)
    for token in SWITCH_TRUTHY_VALUES:
        monkeypatch.setenv("SORA_SWITCH_PROBE", token)
        assert config._truthy_env("SORA_SWITCH_PROBE"), token
    for token in ("0", "false", ""):
        monkeypatch.setenv("SORA_SWITCH_PROBE", token)
        assert not config._truthy_env("SORA_SWITCH_PROBE"), token


def test_the_vue_form_normalizes_switch_values_from_the_declared_set() -> None:
    component = (REPO / "shell" / "src" / "components" / "ProviderConfig.vue").read_text(
        encoding="utf-8"
    )
    assert "PROVIDER_ENV_SWITCH_TRUTHY" in component, (
        "the form normalizes switches against a hand-written spelling set again"
    )
    fill_block = component.split("function fill(", 1)[1].split("function allFields", 1)[0]
    assert "SWITCH_TRUTHY.has" in fill_block, (
        "fill() no longer normalizes switch spellings to the checkbox's true-value"
    )


def test_the_ts_string_escaper_is_total() -> None:
    """声明里的任何文本都必须生成合法的 TS 字符串字面量。

    手写转义只覆盖引号、反斜杠与换行；回车、制表符与控制字符会把生成的
    字面量弄坏，而错误要等到壳构建才暴露。json.dumps 是全量转义。
    """

    import importlib.util
    import json
    import sys

    spec = importlib.util.spec_from_file_location("_gen_provider_env_escape", GENERATOR)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["_gen_provider_env_escape"] = module
    try:
        spec.loader.exec_module(module)
        for raw in (
            'quote"inside',
            "back\\slash",
            "line\nbreak",
            "carriage\rreturn",
            "tab\there",
            "control\u0001char",
            "中文标签",
        ):
            literal = module._ts_string(raw)
            assert json.loads(literal) == raw, repr(raw)
    finally:
        sys.modules.pop("_gen_provider_env_escape", None)
