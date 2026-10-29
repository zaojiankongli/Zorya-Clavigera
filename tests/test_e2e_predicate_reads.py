"""A predicate passed to waitUntil must not hang on one read (P-356).

P-355 found the shape in `busy.e2e.mjs`: a poll loop whose predicate read
`innerText()` with no options. Playwright's default for that call is 30 s, so when the
element was detached between the `count()` check and the read, ONE iteration hung for
30 s -- the poll's own 15 s budget never got a second look, and the failure surfaced as
"locator.innerText: Timeout 30000ms exceeded", which reads like a product defect.

The fix is not a bigger budget. A predicate is polled; each read must fail fast so the
next iteration can observe the new state. This gate enforces that: inside a
`waitUntil(` / `waitForFunction(` call, every `innerText()` / `textContent()` must
pass a timeout.

WHY A LINE SCAN AND NOT A TOKENIZER: the first version of this gate masked strings and
comments so it could balance parentheses, and it reported "clean" with the P-355 bug
restored -- a quote inside a regex literal put the rest of the file into string state, so
8 of 9 `waitUntil(` calls vanished from the masked text. Measured, then replaced. These
calls all close on a line that is just `);`, which is checkable by eye and does not
depend on understanding JavaScript. If a future call does not follow that shape the
scan sees a block that never closes and reports nothing -- the failure direction is
"missed check", not "false red".

WHY ONLY THESE TWO METHODS (P-357): `.innerText()` and `.textContent()` with empty
parentheses can only be Playwright locator calls -- the browser-context forms are
properties, written without parens. That is what makes a text scan safe here.
`.getAttribute(` does NOT have that property: it is spelled identically inside
`page.waitForFunction(() => document.querySelector(...)?.getAttribute("data-emotion"))`
and for a locator. Measured 2026-10-29: 7 `getAttribute` calls sit inside predicates and
**all of them are browser-context DOM reads** -- synchronous, no 30 s default, no hazard.
Adding `.getAttribute(` to this tuple would therefore report 7 false positives and teach
everyone to ignore the gate. A type-aware check is what that would need, and this gate is
deliberately not that.
"""

from __future__ import annotations

from pathlib import Path

E2E = Path(__file__).resolve().parent.parent / "shell" / "e2e"

PREDICATE_CALLS = ("waitUntil(", "waitForFunction(")
BARE_READS = (".innerText()", ".textContent()")
CLOSER = ");"


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _predicate_blocks(text: str) -> list[tuple[int, str]]:
    """(1-based start line, block text) for every poll-predicate call.

    The block ends at the first line that closes the call AND is not indented deeper
    than the call itself. Without the indentation test a one-line call (`await
    waitUntil(fn, 5000, "x");`) swallowed every following statement until the next
    `);`, and the first run of this gate flagged 21 reads that were not in a predicate at
    all -- measured. Too wide is a false red, but a gate nobody trusts is worthless.
    """

    lines = text.splitlines()
    blocks: list[tuple[int, str]] = []
    for index, line in enumerate(lines):
        if not any(call in line for call in PREDICATE_CALLS):
            continue
        if line.strip().startswith("//") or line.strip().startswith("*"):
            continue
        base = _indent(line)
        end_line = lines[index]
        if end_line.strip().endswith(CLOSER):
            blocks.append((index + 1, end_line))
            continue
        end = None
        for probe in range(index + 1, len(lines)):
            if lines[probe].strip().endswith(CLOSER) and _indent(lines[probe]) <= base:
                end = probe
                break
        if end is None:
            continue
        blocks.append((index + 1, chr(10).join(lines[index : end + 1])))
    return blocks


def test_no_predicate_reads_without_a_timeout() -> None:
    """A poll loop must observe the new state; one hung read stops it from polling."""

    offenders: list[str] = []
    checked = 0
    for path in sorted(E2E.glob("*.e2e.mjs")):
        text = path.read_text(encoding="utf-8")
        for start_line, block in _predicate_blocks(text):
            checked += 1
            for offset, line in enumerate(block.splitlines()):
                for needle in BARE_READS:
                    if needle in line:
                        offenders.append(
                            f"{path.name}:{start_line + offset} {needle} without a timeout"
                        )

    assert checked > 0, "no poll predicates found -- the scan is looking in the wrong place"
    offenders = sorted(set(offenders))
    assert not offenders, (
        "these predicate reads have no timeout, so one detached element can hang the poll"
        f" for Playwright's 30 s default: {offenders}. Pass a small timeout (1000 ms) --"
        " the predicate retries, so this cannot make the journey stricter or slower."
    )
