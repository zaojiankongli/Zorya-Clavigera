# P0-2 记忆呈现人话化：中文谓词标签 + 相对时间距离；默认形状保持不变。离线，零 Provider。
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from sora.runtime.context import relative_time_phrase, render_memory_fact

NOW = datetime(2026, 10, 23, 14, 0, tzinfo=UTC)


def _iso(**kw) -> str:
    return (NOW - timedelta(**kw)).isoformat()


def test_relative_time_speaks_human_buckets() -> None:
    assert relative_time_phrase(_iso(minutes=10), NOW) == '刚才'
    assert relative_time_phrase(_iso(hours=3), NOW) == '今天'
    assert relative_time_phrase(_iso(days=1), NOW) == '昨天'
    assert relative_time_phrase(_iso(days=2), NOW) == '前天'
    assert relative_time_phrase(_iso(days=4), NOW) == '前几天'
    assert relative_time_phrase(_iso(days=9), NOW) == '上周左右'
    assert relative_time_phrase(_iso(days=20), NOW) == '前阵子'
    assert relative_time_phrase(_iso(days=50), NOW) == '个把月前'
    assert relative_time_phrase(_iso(days=200), NOW) == '很久以前'


def test_relative_time_never_invents_a_distance() -> None:
    assert relative_time_phrase(None, NOW) is None
    assert relative_time_phrase('not-a-date', NOW) is None


def test_natural_fields_replace_the_iso_moment() -> None:
    rendered = render_memory_fact(
        subject='user', predicate='likes', object_value='咖啡', confidence=1.0,
        source_evidence_id='ev', recorded_at='2026-01-01T00:00:00+00:00',
        predicate_label='喜欢的东西', relative_time='前阵子',
    )
    payload = json.loads(rendered)
    assert payload['pl'] == '喜欢的东西'
    assert payload['rt'] == '前阵子'
    assert 't' not in payload
    assert payload['p'] == 'likes'


def test_default_shape_is_unchanged() -> None:
    rendered = render_memory_fact(
        subject='user', predicate='likes', object_value='咖啡', confidence=0.95,
        source_evidence_id='ev', recorded_at='2026-01-01T00:00:00+00:00',
    )
    payload = json.loads(rendered)
    assert 'pl' not in payload and 'rt' not in payload
    assert payload['t'] == '2026-01-01T00:00:00+00:00'
