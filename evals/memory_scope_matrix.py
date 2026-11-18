from __future__ import annotations

import json

from sora.memory.scope import AccessContext, AccessEngine, MemoryScope

SCENES = ("private", "group", "live", "public")
SENSITIVITIES = ("normal", "sensitive", "taboo", "never_share")
AUDIENCES = (("private",), ("group:1",), ("public",))


def build_matrix() -> list[dict[str, str]]:
    engine = AccessEngine()
    rows: list[dict[str, str]] = []
    for scene in SCENES:
        for sensitivity in SENSITIVITIES:
            for audience in AUDIENCES:
                scope = MemoryScope(audience=audience, sensitivity=sensitivity)
                decision = engine.decide(scope, AccessContext(scene=scene))
                rows.append(
                    {
                        "scene": scene,
                        "sensitivity": sensitivity,
                        "audience": audience[0],
                        "decision": decision.decision,
                        "projection": decision.projection,
                    }
                )
    return rows


def main() -> int:
    print(json.dumps(build_matrix(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
