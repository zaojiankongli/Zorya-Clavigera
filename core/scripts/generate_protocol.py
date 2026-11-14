from __future__ import annotations

import json
import sys
from pathlib import Path

from pydantic import TypeAdapter

from sora.protocol import Envelope
from sora.protocol.messages import CommandType, EventType

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "packages" / "protocol"


def ts_type(name: str, schema: dict) -> str:
    """Very small JSON Schema -> TypeScript helper for our envelope types."""
    props = schema.get("properties", {})
    required = set(schema.get("required", []))
    lines = [f"export interface {name} {{"]
    for key, prop in props.items():
        opt = "" if key in required else "?"
        if key == "type" and name == "Envelope":
            # type 字段是 CommandType | EventType 的并集（枚举成员 264 个，
            # 即 CommandType 182 + EventType 82，
            # 内联展开会把接口行撑到不可读）：引用下方导出的同名别名。
            lines.append("  type: CommandType | EventType;")
            continue
        lines.append(f"  {key}{opt}: {ts_value(prop)};")
    lines.append("}")
    return "\n".join(lines)


def ts_value(prop: dict) -> str:
    if "anyOf" in prop:
        parts = []
        for item in prop["anyOf"]:
            if item.get("type") == "null":
                parts.append("null")
            else:
                parts.append(ts_value(item))
        return " | ".join(parts)
    t = prop.get("type")
    if t == "string":
        if prop.get("format") == "uuid":
            return "string"
        return "string"
    if t == "integer" or t == "number":
        return "number"
    if t == "boolean":
        return "boolean"
    if t == "object" or "properties" in prop:
        return "Record<string, unknown>"
    if t == "array":
        return f"Array<{ts_value(prop.get('items', {}))}>"
    return "unknown"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    schema = Envelope.model_json_schema()
    schema_path = OUT / "schemas" / "envelope.schema.json"
    schema_path.parent.mkdir(parents=True, exist_ok=True)
    schema_path.write_text(
        json.dumps(schema, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )

    cmd_union = " | ".join(f"'{c.value}'" for c in CommandType)
    evt_union = " | ".join(f"'{e.value}'" for e in EventType)
    ts = [
        "/* Generated from sora.protocol.Envelope. Do not edit by hand. */",
        "",
        ts_type("Envelope", schema),
        "",
        "export const PROTOCOL_V = 1 as const;",
        "export const PROTOCOL_REVISION = 0 as const;",
        f"export type CommandType = {cmd_union};",
        f"export type EventType = {evt_union};",
        "",
    ]
    ts_path = OUT / "src" / "envelope.ts"
    ts_path.parent.mkdir(parents=True, exist_ok=True)
    ts_path.write_text("\n".join(ts), encoding="utf-8", newline="\n")

    # Normalize fixtures
    fixtures_dir = OUT / "fixtures"
    fixtures_dir.mkdir(parents=True, exist_ok=True)
    from sora.protocol import (
        make_error,
        make_health_get_command,
        make_health_state,
        make_hello_ack,
        make_hello_command,
    )

    fixed_id = "00000000-0000-4000-8000-000000000001"
    samples = {
        "hello.command.json": make_hello_command(),
        "health.get.command.json": make_health_get_command(),
        "hello.ack.json": make_hello_ack(
            core_version="0.1.0", data_dir="C:/Users/demo/AppData/Local/Sora/data"
        ),
        "health.state.json": make_health_state(
            core_version="0.1.0",
            db_ok=True,
            providers={
                "chat": "disabled",
                "asr": "disabled",
                "tts": "disabled",
                "embedding": "disabled",
                "vision": "disabled",
                "omni": "disabled",
            },
            uptime_ms=12,
        ),
        "error.json": make_error("unauthorized", "invalid or missing token"),
    }
    for name, env in samples.items():
        data = env.model_dump(mode="json")
        data["id"] = fixed_id
        (fixtures_dir / name).write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
        )

    # Validate fixtures round-trip
    adapter = TypeAdapter(Envelope)
    for path in fixtures_dir.glob("*.json"):
        adapter.validate_json(path.read_text(encoding="utf-8"))

    print(f"wrote schema -> {schema_path}")
    print(f"wrote ts -> {ts_path}")
    print(f"wrote fixtures -> {fixtures_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
