"""Static catalog for repeatable performance and integration measurements.

The catalog is an in-process assembly seam. It does not discover scripts from
user-writable paths or execute arbitrary commands. ``perf_all.py`` owns process
execution; this module owns the validated metadata and selection profiles.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

SQL_ATTRIBUTION_OTHER = "OTHER"

# Every catalog member must carry a hard deadline. perf_all.py used to run children with
# no timeout at all, so one hanging check turned "the gate failed" into "the gate is
# still running" - indistinguishable from success from the outside.
DEFAULT_SPEC_TIMEOUT_S = 1800


@dataclass(frozen=True, slots=True)
class PerformanceSpec:
    """One runnable performance check or measurement."""

    id: str
    script: str
    description: str
    component: str
    gates: bool
    long_running: bool
    timeout_s: int = DEFAULT_SPEC_TIMEOUT_S
    #: P-307: this member is EXPECTED to fail, for a stated reason, and the gate must
    #: not go red on it -- but it must also never go quiet. Without this, the only
    #: options were "leave the proof unrun" (privacy_restore_drill.py, red and nobody
    #: looking) or "turn the proof green" (which would be lying about the defect).
    #: A known failure is reported on every run, counted separately, and echoed on the
    #: summary line; it is a debt with an owner, not a pass.
    known_failure: str | None = None
    #: P-332: and it EXPIRES. A suppression without a date is a suppression
    #: forever: a member that regressed after being fixed would stay green, and
    #: nobody would ever be asked about the reason again. Past this date the
    #: member is judged normally -- a still-failing one goes red, so the debt is
    #: re-examined (fixed) or explicitly renewed with a new date.
    known_failure_until: date | None = None

    def __post_init__(self) -> None:
        if self.timeout_s <= 0:
            raise ValueError("performance spec timeouts must be positive seconds")
        if not self.id.strip():
            raise ValueError("performance spec ids must be non-empty")
        normalized_script = self.script.replace("\\", "/")
        # 任何盘符前缀（含 `C:evil` 这类盘符相对路径）整体拒绝：盘符相对路径
        # 在 Windows 上按该盘的当前目录解析，可以落到 scripts 目录之外。归一化
        # 之后 `C:evil` 与 `C:/evil` 都以 `X:` 开头，二者分不开，所以判据就是
        # 「有盘符前缀即拒绝」；下面那条 `..` 段检查管的是另一件事——不带盘符
        # 的相对路径往上跳出 scripts 目录。
        has_drive_prefix = len(normalized_script) >= 2 and normalized_script[1] == ":"
        if (
            not self.script.strip()
            or normalized_script.startswith("/")
            or has_drive_prefix
        ):
            raise ValueError("performance spec scripts must be relative paths")
        if ".." in normalized_script.split("/"):
            raise ValueError("performance spec scripts cannot escape the scripts directory")
        if not self.description.strip():
            raise ValueError("performance spec descriptions must be non-empty")
        if not self.component.strip():
            raise ValueError("performance spec components must be non-empty")
        if not isinstance(self.gates, bool) or not isinstance(self.long_running, bool):
            raise ValueError("performance spec flags must be booleans")
        if self.known_failure is not None:
            if not self.known_failure.strip():
                raise ValueError("a known failure needs a stated reason")
            if not self.gates:
                # A non-gating measurement cannot "fail the gate" anyway; marking it
                # as a known failure would only blur the two categories together.
                raise ValueError("known failures must be gating members")
            # P-332: no expiry, no suppression. The date is what makes this a debt
            # with a deadline rather than a permanent green.
            if self.known_failure_until is None:
                raise ValueError(
                    "a known failure needs known_failure_until: a suppression without"
                    " an expiry never gets re-examined"
                )
        elif self.known_failure_until is not None:
            raise ValueError("known_failure_until is only meaningful with known_failure")


    def known_failure_is_active(self, today: date) -> bool:
        """Whether the known-failure contract still covers a run on ``today``.

        One answer, two consumers (`perf_all.py` decides the exit code, the report
        builder decides the machine-readable row). Pure and date-injected so a test can
        pin both sides of the boundary without waiting for a calendar.
        """

        if self.known_failure is None or self.known_failure_until is None:
            return False
        return today <= self.known_failure_until

def validate_performance_specs(
    specs: Iterable[PerformanceSpec],
) -> tuple[PerformanceSpec, ...]:
    normalized = tuple(specs)
    ids = [spec.id for spec in normalized]
    if len(ids) != len(set(ids)):
        raise ValueError("performance spec ids must be unique")
    return normalized


@dataclass(frozen=True, slots=True)
class PerformanceRegistry:
    """Immutable, named performance profile registry."""

    specs: tuple[PerformanceSpec, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "specs", validate_performance_specs(self.specs))

    @classmethod
    def from_specs(cls, specs: Iterable[PerformanceSpec]) -> PerformanceRegistry:
        return cls(tuple(specs))

    def register(self, spec: PerformanceSpec) -> PerformanceRegistry:
        """Return a new profile without mutating the assembled registry."""

        return type(self)(self.specs + (spec,))

    def select(
        self,
        ids: Sequence[str] | None = None,
        *,
        component: str | Sequence[str] | None = None,
    ) -> tuple[PerformanceSpec, ...]:
        """Select an allow-listed profile while preserving catalog order.

        ``component`` accepts one name or several. It used to take only one, and
        ``perf_all.py --component a --component b`` silently kept the last,
        which reads as "both groups ran" while one group never even got
        selected -- the same false-green shape as a run that executes nothing.
        """

        requested = None if ids is None else tuple(ids)
        if requested is not None and len(requested) != len(set(requested)):
            raise ValueError("performance spec ids must be unique")
        by_id = {spec.id: spec for spec in self.specs}
        if requested is None:
            selected = self.specs
        else:
            unknown = [spec_id for spec_id in requested if spec_id not in by_id]
            if unknown:
                raise ValueError(f"unknown performance spec: {unknown[0]}")
            # 按目录顺序取，顺序与请求无关：调用方（perf_all 的门）按目录
            # 顺序执行并对账，报告行的顺序不能随 CLI 参数顺序漂。
            requested_set = set(requested)
            selected = tuple(spec for spec in self.specs if spec.id in requested_set)
        if component is None:
            return selected
        wanted = (component,) if isinstance(component, str) else tuple(component)
        if not wanted:
            return selected
        cleaned = []
        for name in wanted:
            if not str(name).strip():
                raise ValueError("performance component must be non-empty")
            cleaned.append(str(name))
        if len(cleaned) != len(set(cleaned)):
            raise ValueError("performance components must be unique")
        wanted_set = set(cleaned)
        return tuple(spec for spec in selected if spec.component in wanted_set)

    @property
    def components(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(spec.component for spec in self.specs))


PerformanceRunStatus = Literal["PASS", "FAIL", "SKIP", "MISSING"]


@dataclass(frozen=True, slots=True)
class PerformanceRunResult:
    """One catalog item result emitted by ``perf_all.py``."""

    id: str
    status: PerformanceRunStatus
    return_code: int | None = None
    skip_reason: str | None = None
    #: P-354: the member passed, but against an artifact older than the source
    #: it packages. perf_all said so on stdout (and on its marker since P-342) yet
    #: the JSON report showed a clean PASS -- the same gap P-308 closed for known
    #: failures, in the same file.
    stale: bool = False

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("performance result ids must be non-empty")
        if self.status not in {"PASS", "FAIL", "SKIP", "MISSING"}:
            raise ValueError(f"unknown performance result status: {self.status}")
        # 严格 int：bool 是 int 子类，True 会冒充返回码 1；0.0 会冒充成功。
        if self.status == "PASS" and (
            type(self.return_code) is not int or self.return_code != 0
        ):
            raise ValueError("passing performance results must have return code 0")
        if self.status == "FAIL" and (
            type(self.return_code) is not int or self.return_code == 0
        ):
            raise ValueError("failed performance results must have a non-zero return code")
        if self.status in {"SKIP", "MISSING"} and self.return_code is not None:
            raise ValueError("skipped/missing performance results have no return code")
        if self.status == "SKIP" and not self.skip_reason:
            raise ValueError("skipped performance results require a reason")
        if self.stale and self.status != "PASS":
            raise ValueError("only a passing result can be stale")
        if self.status != "SKIP" and self.skip_reason is not None:
            raise ValueError("only skipped performance results may have a reason")


def build_performance_run_report(
    specs: Sequence[PerformanceSpec],
    results: Iterable[PerformanceRunResult],
    *,
    quick: bool,
    today: date | None = None,
) -> dict[str, object]:
    """Build a machine-readable suite report from catalog results.

    ``today`` is injected so a known-failure contract can be tested on both sides of
    its expiry date without waiting for a calendar (P-332).
    """

    today = today or date.today()

    # 入参 specs 的 id 唯一性先验：by_id 会静默折叠重复项，而明细行按
    # selected 原样重复输出，统计与明细就会对不上。
    selected = validate_performance_specs(tuple(specs))
    normalized_results = tuple(results)
    by_id = {spec.id: spec for spec in selected}
    result_ids = [result.id for result in normalized_results]
    if len(result_ids) != len(set(result_ids)):
        raise ValueError("performance result ids must be unique")
    unknown = [result_id for result_id in result_ids if result_id not in by_id]
    if unknown:
        raise ValueError(f"performance result is not in selected catalog: {unknown[0]}")
    if set(result_ids) != set(by_id):
        raise ValueError("performance results must cover the selected catalog")

    result_by_id = {result.id: result for result in normalized_results}
    result_rows = [
        {
            "id": spec.id,
            "script": spec.script,
            "description": spec.description,
            "component": spec.component,
            "gates": spec.gates,
            "long_running": spec.long_running,
            "status": result_by_id[spec.id].status,
            "return_code": result_by_id[spec.id].return_code,
            "skip_reason": result_by_id[spec.id].skip_reason,
            "stale": bool(result_by_id[spec.id].stale),
            # P-308: a known failure is a FAIL row, and a machine reader that only
            # counts "failed" would report a broken suite. The row therefore carries
            # the stated reason, so the distinction survives leaving stdout.
            "known_failure": spec.known_failure,
            # P-332: the contract expires. `known_failure_active` used to mean "the
            # reason is written down", so a member fixed and then regressed stayed
            # green for as long as the sentence was there. Now it also has to be
            # within its date, and an EXPIRED contract is a plain failure -- with its
            # own field so a reader can tell "this debt has been going on too long"
            # from "this is a new break".
            "known_failure_until": (
                spec.known_failure_until.isoformat()
                if spec.known_failure_until is not None
                else None
            ),
            "known_failure_active": (
                result_by_id[spec.id].status == "FAIL"
                and spec.known_failure_is_active(today)
            ),
            "known_failure_expired": (
                result_by_id[spec.id].status == "FAIL"
                and spec.known_failure is not None
                and not spec.known_failure_is_active(today)
            ),
        }
        for spec in selected
    ]
    gating_failures = [
        row["id"]
        for row in result_rows
        if row["status"] == "MISSING"
        or (
            row["status"] == "FAIL"
            and row["gates"]
            and not row["known_failure_active"]
        )
    ]
    known_failures = [
        {"id": row["id"], "reason": row["known_failure"]}
        for row in result_rows
        if row["known_failure_active"]
    ]
    return {
        # P-333: 1 -> 2. The 1.x reports gained `known_failure`, then
        # `known_failure_until` / `known_failure_expired` / `expired_known_failures`,
        # and P-307 changed what `gating_failures` MEANS (known failures are
        # excluded) without a bump -- which is how `reporting.py` drifted into
        # rejecting every report that carried one. (`performance-metric` below keeps
        # its own 1: it is a different report type with a different contract.)
        # P-354: 2 -> 3. A report now states whether each verdict was measured on the
        # CURRENT source; a reader must be able to REQUIRE that answer rather than
        # infer it from a field that may be absent. (P-333 bumped 1 -> 2 for the same
        # reason: 1.x changed what the report meant without saying so.)
        "schema_version": 3,
        "report_type": "performance-suite",
        "profile": {
            "quick": quick,
            "selected_ids": [spec.id for spec in selected],
        },
        "summary": {
            "selected": len(selected),
            "passed": sum(row["status"] == "PASS" for row in result_rows),
            "failed": sum(row["status"] == "FAIL" for row in result_rows),
            "skipped": sum(row["status"] == "SKIP" for row in result_rows),
            "missing": sum(row["status"] == "MISSING" for row in result_rows),
            "gating_failures": len(gating_failures),
            # Counted separately from "failed": the row IS red, but the suite is not
            # broken. Collapsing the two would either hide the debt or fail the gate.
            "known_failures": len(known_failures),
            "stale_artifacts": sum(row["stale"] for row in result_rows),
        },
        "gating_failures": gating_failures,
        "known_failures": known_failures,
        "stale_artifacts": [
            row["id"] for row in result_rows if row["stale"]
],
        "expired_known_failures": [
            {"id": row["id"], "reason": row["known_failure"], "until": row["known_failure_until"]}
            for row in result_rows
            if row["known_failure_expired"]
        ],
        "results": result_rows,
    }


@dataclass(frozen=True, slots=True)
class SqlAttributionComponentSpec:
    """One allow-listed module family used by the SQL attribution probe."""

    id: str
    module_prefixes: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("SQL attribution component ids must be non-empty")
        if not self.module_prefixes or any(not prefix.strip() for prefix in self.module_prefixes):
            raise ValueError("SQL attribution component prefixes must be non-empty")


def validate_sql_attribution_components(
    components: Iterable[SqlAttributionComponentSpec],
) -> tuple[SqlAttributionComponentSpec, ...]:
    normalized = tuple(components)
    ids = [component.id for component in normalized]
    if len(ids) != len(set(ids)):
        raise ValueError("SQL attribution component ids must be unique")
    prefixes = [
        prefix
        for component in normalized
        for prefix in component.module_prefixes
    ]
    if len(prefixes) != len(set(prefixes)):
        raise ValueError("SQL attribution module prefixes must be unique")
    return normalized


@dataclass(frozen=True, slots=True)
class SqlAttributionRegistry:
    """Immutable module-to-component profile for count-based SQL attribution."""

    components: tuple[SqlAttributionComponentSpec, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "components",
            validate_sql_attribution_components(self.components),
        )

    @classmethod
    def from_components(
        cls,
        components: Iterable[SqlAttributionComponentSpec],
    ) -> SqlAttributionRegistry:
        return cls(tuple(components))

    def register(self, component: SqlAttributionComponentSpec) -> SqlAttributionRegistry:
        """Return a new profile without mutating the existing mapping."""

        return type(self)(self.components + (component,))

    def component_for(self, module: str) -> str:
        """Resolve the most specific registered prefix, or return ``OTHER``."""

        matches = [
            (len(prefix), component.id)
            for component in self.components
            for prefix in component.module_prefixes
            if module == prefix or module.startswith(prefix + ".")
        ]
        if not matches:
            return SQL_ATTRIBUTION_OTHER
        max_length = max(length for length, _component in matches)
        best = {
            component
            for length, component in matches
            if length == max_length
        }
        if len(best) != 1:
            raise ValueError("ambiguous SQL attribution module prefixes")
        return next(iter(best))


DEFAULT_SQL_ATTRIBUTION_REGISTRY = SqlAttributionRegistry.from_components(
    (
        SqlAttributionComponentSpec(
            "M1",
            (
                "sora.application.conversation",
                "sora.runtime.runs",
                "sora.capability.tools",
            ),
        ),
        SqlAttributionComponentSpec(
            "C1",
            (
                "sora.cognition.store",
                "sora.cognition.retrieval",
                "sora.cognition.indexing",
                "sora.cognition.world",
                "sora.cognition.sources",
            ),
        ),
        SqlAttributionComponentSpec(
            "C2",
            (
                "sora.cognition.commit",
                "sora.cognition.emotion",
                "sora.cognition.relationship",
            ),
        ),
        SqlAttributionComponentSpec(
            "C3",
            (
                "sora.application.activity",
                "sora.cognition.episode",
                "sora.cognition.prospective",
            ),
        ),
        SqlAttributionComponentSpec(
            "C4",
            (
                "sora.inner.inner_life",
                "sora.inner.culture",
                "sora.cognition.world_learning",
            ),
        ),
        SqlAttributionComponentSpec(
            "C5",
            (
                "sora.cognition.care_identity",
                "sora.cognition.reflection",
            ),
        ),
    )
)


DEFAULT_PERFORMANCE_REGISTRY = PerformanceRegistry.from_specs(
    (
        PerformanceSpec(
            "lint-scripts",
            "lint_scripts.py",
            "repository scripts pass the same ruff config as src",
            "tooling",
            True,
            False,
        ),
        PerformanceSpec(
            "doc-claims",
            "doc_claims.py",
            "handoff document matches the code",
            "tooling",
            True,
            False,
        ),
        PerformanceSpec(
            "watchdog",
            "watchdog_check.py",
            "the test watchdog fires and names the hung test",
            "tooling",
            True,
            False,
        ),
        PerformanceSpec(
            "protocol-drift",
            "protocol_drift.py",
            "checked-in protocol matches its source",
            "protocol",
            True,
            False,
        ),
        # Long-running like every other shell member: they all need node_modules
        # (and most of them a real Core), so the quick profile is not a shell gate
        # at all -- `--quick --component shell` must keep executing zero steps, or
        # the "a run that executes nothing" guard in test_performance_catalog
        # loses its subject.
        PerformanceSpec(
            "shell-lint",
            "shell_lint.py",
            "the shell sources pass the project ESLint contract",
            "shell",
            True,
            True,
        ),
        PerformanceSpec(
            "shell-build",
            "shell_build.py",
            "the shell still compiles",
            "shell",
            True,
            True,
        ),
        PerformanceSpec(
            "shell-e2e",
            "e2e_memory.py",
            "the shell drives a real Core end to end",
            "shell",
            True,
            True,
        ),
        # The float window (桌面陪伴) is a separate entry (float.html) rendering the same
        # chat column in a 380x600 box. Measured 2026-07-20: its send button sat
        # 19px BELOW the viewport -- unreachable. The journey now measures the box
        # against the viewport instead of asking "is it in the DOM".
        # Busy park (P-131) could not be proven by any other journey: they all
        # run with SORA_PACING=off, where nothing is ever parked. This journey
        # turns the deterministic park profile on and drives the real composer.
        PerformanceSpec(
            "shell-busy-e2e",
            "e2e_busy.py",
            "a message sent while she is busy is explained, then answered",
            "shell",
            True,
            True,
        ),
        PerformanceSpec(
            "shell-float-e2e",
            "e2e_float.py",
            "the float window: toolbar, a reachable composer in 380x600, and a turn",
            "shell",
            True,
            True,
        ),
        PerformanceSpec(
            "shell-ui-e2e",
            "e2e_ui.py",
            "the settings journey: diag, backup verify, lineage, memory search",
            "shell",
            True,
            True,
        ),
        # B1: the Provider settings form is GENERATED from
        # core/src/sora/provider_env.py. Build and lint prove the types line up;
        # neither proves a field round-trips, and the pre-B1 failure mode was
        # silent (a field missing from fill()/save() simply was not there).
        # This journey types into a text field, picks a select option and
        # toggles a switch on and back off, asserting each lands in the
        # provider_config_set payload as the merge layer expects.
        PerformanceSpec(
            "shell-settings-form-e2e",
            "e2e_settings_form.py",
            "the generated settings form round-trips its fields",
            "shell",
            True,
            True,
        ),

        # 分离之后管理端是单独的一页（Core 托管 /admin），主窗只留聊天。这条旅程
        # 覆盖那一页的真实读取：会话与八个分区、渠道/模型/记忆/自主的读数，以及
        # 「保存配置 → Core 重启 → 页面自行重连」。Core 由 scripts/e2e_admin.py 监督，
        # 因为它中途会被重启；浏览器与已构建的管理端包都是它的前置条件。
        PerformanceSpec(
            "shell-admin-e2e",
            "e2e_admin.py",
            "the admin page reads every section and reconnects after a config restart",
            "shell",
            True,
            True,
            timeout_s=900,
        ),

        # P-167: the same journey, driven against the PACKAGED Core. P-166 gave every
        # journey one switch; nothing in the regular gate ever set it, so the binary a
        # person installs was exercised only by hand. Honest in both directions: with
        # no artifact it prints PERF_MEMBER_SKIPPED (recorded as SKIP, never a pass),
        # and with a stale one it warns and marks PACKAGED_JOURNEY_STALE.
        PerformanceSpec(
            "shell-packaged-journey",
            "e2e_ui_packaged.py",
            # P-348: "every browser journey" was FALSE when P-346 wrote it -- goal, float,
            # copresence and vault_privacy are not here. Enumerating is longer but it is
            # the only form that cannot quietly become a lie; adding a journey now shows
            # up as a one-line diff in the description.
            # P-351: "every" is only honest when something enforces it -- and now
            # `tests/test_packaged_journey_member.py` does: every journey that imports
            # `coreTarget.mjs` (i.e. launches Core) must be in JOURNEYS. The enumeration
            # this replaces was already wrong at 8 of 12 and would have drifted again.
            "every journey that launches Core runs against the packaged Core",
            "shell",
            True,
            True,
            timeout_s=900,
        ),
        PerformanceSpec(
            "shell-qq-pairing-e2e",
            "e2e_qq_pairing.py",
            "adopting a QQ openid restarts Core so the new allowlist is read",
            "shell",
            True,
            True,
        ),
        PerformanceSpec(
            "shell-skills-e2e",
            "e2e_skills.py",
            "the skills panel: two Core gates as two words, and why she can't claim one",
            "shell",
            True,
            True,
        ),
        PerformanceSpec(
            "shell-cargo-test",
            "shell_cargo_test.py",
            "the Rust shell: env allowlist, DPAPI secrets, Core supervision",
            "shell",
            True,
            True,
        ),
        PerformanceSpec(
            "shell-appearance-e2e",
            "e2e_appearance.py",
            "the appearance and theme journey, including the 390px layout claim",
            "shell",
            True,
            True,
        ),
        PerformanceSpec(
            "shell-life-project-e2e",
            "e2e_life_project.py",
            "turn -> evidence -> next step -> interrupt -> restart recovery",
            "shell",
            True,
            True,
        ),
        PerformanceSpec(
            "shell-inner-space-e2e",
            "e2e_inner_space.py",
            "her step preempted by the person speaking -> her private space",
            "shell",
            True,
            True,
        ),
        PerformanceSpec(
            "shell-model-failure-e2e",
            "e2e_model_failure.py",
            "the model failure and recovery surface",
            "shell",
            True,
            True,
        ),
        PerformanceSpec(
            "shell-copresence-shared-e2e",
            "e2e_copresence_shared.py",
            "joint attention highlight and shared activity progress (E9)",
            "shell",
            True,
            True,
        ),
        # 11.6 sealed boot became the DEFAULT product path in S4, but it was guarded
        # only by on-demand probes: "nobody runs it" meant "nobody verifies it". These
        # two real-Core checks are cheap enough to be members (5.6s / 87s measured
        # 2026-10-19) and each exits non-zero on its own reading, so the default boot
        # shape now has a machine gate instead of a memory of one.
        PerformanceSpec(
            "sealed-boot",
            "verify_sealed_boot.py",
            "a key-less boot WAITS, then the unlock lands the conversion on the same socket",
            "vault",
            True,
            False,
            timeout_s=300,
        ),
        PerformanceSpec(
            "vault-boot-matrix",
            "verify_vault_boot_matrix.py",
            "seven vault x database x staged-marker shapes boot in the expected state",
            "vault",
            True,
            True,
            timeout_s=600,
        ),
        PerformanceSpec(
            "conversion-crash-windows",
            "verify_vault_conversion_crash_windows.py",
            "staged conversion crash windows (before/after swap, after adoption) recover",
            "vault",
            True,
            False,
            timeout_s=300,
        ),
        # P-307: this drill reports PRIVACY_RESTORE_DRILL_FAIL today, and the failure is
        # REAL (privacy-vault-does-not-encrypt-20261017.md): a privacy vault does not
        # encrypt state.db, and a staged restore is consumed while the vault is sealed.
        # Until now the only options were "leave it unrun" (nobody looked) or "make it
        # green" (a lie). It runs as a KNOWN FAILURE instead: reported on every run,
        # never red, never quiet. When the conversion lands at set_vault time, this
        # member turns green by itself.
        PerformanceSpec(
            "privacy-restore-drill",
            "privacy_restore_drill.py",
            "set password -> backup -> restore under a privacy vault",
            "vault",
            True,
            False,
            timeout_s=600,
            known_failure=(
                "privacy mode does not encrypt state.db, and a staged restore is"
                " consumed while the vault is sealed"
            ),
            # P-332: the debt carries a deadline. Past it this member goes red like any
            # other -- the whole reason it is allowed to be green today is that somebody
            # is expected to come back to it.
            known_failure_until=date(2027, 1, 31),
        ),
        # P-319: the two avatars must draw the same feeling. This is not a
        # performance measurement -- it is here because `perf_all` is the only gate
        # that knows about the shell toolchain (node + TypeScript, the same pair
        # `shell_build` needs), and the rule it protects spans two renderers.
        PerformanceSpec(
            "shell-core-skills-e2e",
            "e2e_core_skills.py",
            "core's skills contract over the real websocket, no browser",
            "shell",
            True,
            False,
        ),
        PerformanceSpec(
            "shell-face-shape",
            "verify_face_shape.py",
            "both avatar renderers map her mood to the same face",
            "shell",
            True,
            False,
            timeout_s=180,
        ),
        # P-306: acceptance_smoke.py appeared in the roadmap repeatedly as EVIDENCE
        # ("ACCEPT_SMOKE_OK") but was never a member -- every reading of it in the plan
        # came from somebody remembering to run it. It boots a real Core, exercises the
        # stdio-isolation rule (Core must not write to stdout before READY) and the auth
        # rejection path, and exits non-zero on its own verdict. 4.0s measured 2026-10-28,
        # so it belongs in the default (quick) profile rather than a memory of a run.
        PerformanceSpec(
            "acceptance-smoke",
            "acceptance_smoke.py",
            "a real Core answers, stdio stays isolated before READY, and bad auth is refused",
            "startup",
            True,
            False,
            timeout_s=300,
        ),
        # P-305: two browser journeys existed and were never registered, so an agent could
        # change the goal card or the vault/privacy panel and no machine gate would notice.
        # e2e_vault_privacy is the ONLY end-to-end proof of the privacy-plaintext story:
        # the warning renders, the user stages a conversion, and the block disappears once
        # the database is encrypted (measured 10.7s / 24s on 2026-10-28).
        PerformanceSpec(
            "shell-goal-e2e",
            "e2e_goal.py",
            "the goal card: accept a proposal, set one, finish it, and put one aside",
            "shell",
            True,
            True,
        ),
        PerformanceSpec(
            "shell-vault-privacy-e2e",
            "e2e_vault_privacy.py",
            "the plaintext-database warning, the staged conversion, and the block going away",
            "vault",
            True,
            True,
            timeout_s=900,
        ),
        # P-298: the design promised a FOURTH boot in verify_staged_conversion_boot.py
        # (privacy vault + password) and it was never written -- the script had no
        # `privacy` line at all. That gap mattered: the boot matrix only showed
        # "privacy / conversion staged -> waits for unlock", and NOTHING showed whether
        # the staged conversion actually lands AFTER the user unlocks. Measured
        # 2026-10-27 through the real WS contract: a plaintext db + privacy vault +
        # staged marker, then unlock -> db becomes CIPHERTEXT, marker consumed,
        # privacy_chain_landed=True. Negative-controlled by skipping the unlock, which
        # leaves the db PLAINTEXT and the marker in place.
        PerformanceSpec(
            "staged-conversion-boot",
            "verify_staged_conversion_boot.py",
            "a staged conversion survives a wrong password and lands on the correct one",
            "vault",
            True,
            False,
            timeout_s=1200,
        ),
        # P-297: U9 had TWO key sources (the vault resolver and SORA_DB_KEY) and a
        # script that measured what happened when both were present. That script was
        # evidence only: it printed its findings and ALWAYS exited 0, so it could
        # never fail and never gated anything. The rules it measured are decisions
        # this repository made, and each can regress silently, so they are asserted
        # now: vault beats env, a wrong key must not reach READY, and the refusal
        # must be a readable sentence rather than a traceback. 5.9s measured
        # 2026-10-27; the assertions were negative-controlled by inverting the
        # precedence in _db_key (the script named the regression and exited 1).
        PerformanceSpec(
            "key-source-conflict",
            "probe_key_source_conflict.py",
            "vault key beats SORA_DB_KEY, a wrong key cannot boot, and the refusal is readable",
            "startup",
            True,
            False,
            timeout_s=300,
        ),
        # P-296: Core refuses to start for several ordinary reasons (a key with a
        # plaintext db, an encrypted db with no key, a db from a future schema, a
        # port already taken). The shell never reads the log -- it renders only the
        # last CORE_TAIL_LINES lines as core_status.error -- so a refusal whose
        # explanation is buried under a traceback shows the operator stack frames
        # instead of a sentence. Measured 2026-10-18: 10/12 lines were stack frames
        # for the plaintext case and the schema case lost its sentence entirely.
        # That evidence lived in deleted one-off probes TWICE, and the script that
        # kept it runnable was itself never registered -- nobody ran it, so it
        # guarded nothing. 36.7s measured 2026-10-27; it exits non-zero on its own
        # reading, so it belongs in the default gate rather than a memory of one.
        PerformanceSpec(
            "refusals-reach-the-operator",
            "verify_refusals_reach_the_operator.py",
            "every startup refusal puts a readable sentence inside the shell error window",
            "startup",
            True,
            False,
            timeout_s=300,
        ),
        PerformanceSpec(
            "shell-visibility",
            "verify_shell_visibility.py",
            "a real launch shows the main window and no failure dialog",
            "shell",
            True,
            True,
            timeout_s=300,
        ),
        PerformanceSpec(
            "converted-db-serves",
            "verify_converted_db_serves.py",
            "a converted database serves an offline turn under env-key and vault-derived key",
            "vault",
            True,
            False,
            timeout_s=300,
        ),
        # The QQ official-bot channel is OUTBOUND (QQ pushes events onto our WS, we
        # answer over REST) and every test until now drove the ADAPTER in-process.
        # The wiring between that adapter and a real Core process was therefore
        # never measured end to end. This drill does that against a local
        # stand-in for QQ: it needs no real credentials and never touches QQ, and
        # it exits non-zero on its own reading (measured 2026-07-20: connected,
        # one C2C message answered, one REST reply to the right target).
        PerformanceSpec(
            "qq-channel",
            "verify_qq_channel.py",
            "a C2C message from an allowed sender is answered over the QQ channel end to end",
            "gateway",
            True,
            False,
            timeout_s=300,
        ),
        PerformanceSpec(
            "frozen-smoke",
            "frozen_smoke.py",
            "the frozen Core starts and serves",
            "distribution",
            True,
            True,
        ),
        # The cheap half of the frozen check, and the only part that runs before
        # a push. `frozen-smoke` starts the packaged Core, so it is long_running
        # and `--quick` skips it -- which is how a freeze 14 rounds old went
        # unnoticed (frozen_smoke.py's own docstring records it). This one only
        # compares modification times and always exits 0, printing
        # FROZEN_CURRENT / FROZEN_STALE for a reader or a wrapper to act on.
        # `gates=True` because making a stale artifact visible is the point;
        # the exit code stays 0 so it cannot redden developers who have not
        # re-frozen.
        PerformanceSpec(
            "frozen-staleness",
            "frozen_staleness.py",
            "the packaged Core contains the current source (or says it does not)",
            "distribution",
            True,
            False,
        ),
        PerformanceSpec(
            "hotpath-plans",
            "explain_hotpaths.py",
            "query plans use the hot-path indexes",
            "cognition",
            True,
            False,
        ),
        PerformanceSpec(
            "hotpath-ab",
            "perf_hotpath_ab.py",
            "before/after A/B for the polish points",
            "cognition",
            False,
            False,
        ),
        PerformanceSpec(
            "sql-attribution",
            "stmt_attribution.py",
            "offline SQL statements per component and caller",
            "cognition",
            False,
            False,
        ),
        PerformanceSpec(
            "prompt-assembly",
            "prompt_assembly.py",
            "prompt assembly stays serial",
            "ai-runtime",
            False,
            False,
        ),
        PerformanceSpec(
            "turn-baseline",
            "perf_baseline.py",
            "per-turn statement counts",
            "ai-runtime",
            False,
            True,
        ),
        PerformanceSpec(
            "first-token",
            "first_token.py",
            "first-token latency breakdown",
            "ai-runtime",
            False,
            True,
        ),
        # R0 of the live-presence plan (docs/compose/spec/live-baseline-*.md):
        # the number every later latency change is judged against. It measures
        # STRUCTURE -- how long the shell waits for a COMPLETE bubble before a
        # synthesis request can even start -- with the synthesis latency injected
        # from the recorded MiMo readings, so no Provider is contacted. Gate is
        # True on the script's own premises (every case produced a delta, a
        # bubble and an audio segment), never on milliseconds.
        PerformanceSpec(
            "first-audio",
            "first_audio.py",
            "first-audio latency breakdown (text delta -> bubble -> audio)",
            "ai-runtime",
            True,
            False,
        ),
        PerformanceSpec(
            "cancel-latency",
            "cancel_latency.py",
            "cancel latency and post-cancel silence",
            "ai-runtime",
            True,
            True,
        ),
        PerformanceSpec(
            "turn-cost",
            "turn_cost.py",
            "local work vs provider wait",
            "ai-runtime",
            False,
            True,
        ),
        PerformanceSpec(
            "db-growth",
            "db_growth.py",
            "rows and bytes added per turn",
            "storage",
            False,
            True,
        ),
        PerformanceSpec(
            # The scenario that exposed the bulk-write temp-directory class: 20k
            # rows plus 64 MiB of objects. It was only ever lint-checked, so nothing
            # ran it for dozens of rounds. Gate is True on the script's own premises
            # (samples taken, both migration calls actually prepared) -- never on
            # milliseconds, which are noise on a shared desktop.
            "loop-lag",
            "loop_lag.py",
            "event-loop lag and liveness while a bulk migration runs",
            "storage",
            True,
            True,
        ),
        PerformanceSpec(
            "startup",
            "startup_time.py",
            "process launch to SORA_CORE_READY",
            "ai-runtime",
            False,
            True,
        ),
        PerformanceSpec(
            "session-stability",
            "session_stability.py",
            "400-turn memory and state stability",
            "ai-runtime",
            True,
            True,
        ),
    )
)

PERFORMANCE_SPECS = DEFAULT_PERFORMANCE_REGISTRY.specs


def build_performance_metric_report(
    measurement_id: str,
    metrics: Mapping[str, object],
    *,
    provider: str = "disabled",
    basis: str = "offline-stand-in",
) -> dict[str, object]:
    """Build a typed metric artifact for one registered performance probe."""

    spec = DEFAULT_PERFORMANCE_REGISTRY.select((measurement_id,))[0]
    if not provider.strip() or not basis.strip():
        raise ValueError("performance metric provider and basis must be non-empty")
    return {
        "schema_version": 1,
        "report_type": "performance-metric",
        "measurement": {
            "id": spec.id,
            "performance_component": spec.component,
            "provider": provider,
            "basis": basis,
        },
        "metrics": dict(metrics),
    }
