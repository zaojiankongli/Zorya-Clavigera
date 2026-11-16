# 自然度多轮观察管道（P0-3）：把「改前/改后读数」变成可重复的仓库资产。
# 运行: uv run python scripts/reading_humanlike.py [--provider] [--out DIR]
# 离线臂用替身模型验证管道形状（零 Provider）；--provider 臂用已配置 chat 网关
# 跑真实多轮对话。产物：transcript.json（每轮回复+提示词事实行+检索痕迹+计数）、
# counts.json（汇总）、blind_review.md（人工自然度盲评，不带计数与判定）。
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from sora.scratch import pin_scratch_root_or_force

CORE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = CORE_ROOT.parent
if str(CORE_ROOT) not in sys.path:
    sys.path.insert(0, str(CORE_ROOT))

from sqlalchemy import text  # noqa: E402

from sora.application.conversation import ConversationStore  # noqa: E402
from sora.cognition.care_identity import CareStore  # noqa: E402
from sora.cognition.commit import CognitiveCommitter  # noqa: E402
from sora.cognition.emotion import AppraisalEmotionStore  # noqa: E402
from sora.cognition.reflection import ReflectionStore  # noqa: E402
from sora.cognition.relationship import SelfRelationshipStore  # noqa: E402
from sora.cognition.store import CognitionStore  # noqa: E402
from sora.ports.clock import SystemClock  # noqa: E402
from sora.ports.model import ModelChunk  # noqa: E402
from sora.runtime.runs import RunController  # noqa: E402
from sora.store import apply_migrations, create_engine, dispose_engine  # noqa: E402


class _StandInModel:
    offline_profile = 'offline-v1'
    supports_tools = False

    def __init__(self) -> None:
        self.profile_id = 'offline-v1'

    async def stream(self, **kwargs):
        yield ModelChunk(text='收到，我记着了。', done=True)


class _Capture:
    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.last_system = ''

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def stream(self, **kwargs):
        self.last_system = str(kwargs.get('system') or '')
        async for chunk in self._inner.stream(**kwargs):
            yield chunk


# 每个场景一段真实多轮对话；expect 是该轮应在回复或事实里出现的内容（召回命中判据）。
SCENARIOS: list[dict[str, Any]] = [
    {
        'id': 'memory_closed_loop',
        'turns': [
            {'text': '我叫阿策，我很喜欢咖啡'},
            {'text': '我喜欢咖啡吗', 'expect': '咖啡'},
            {'text': '其实我现在更喜欢茶'},
            {'text': '我喜欢茶吗', 'expect': '茶'},
        ],
    },
    {
        'id': 'topic_coherence',
        'turns': [
            {'text': '我最近在写一个关于海边小镇的故事'},
            {'text': '主角是个灯塔看守人'},
            {'text': '对了，明天会下雨吗'},
            {'text': '回到那个故事，你觉得结尾该怎么写', 'expect': '故事'},
        ],
    },
    {
        'id': 'emotion_continuity',
        'turns': [
            {'text': '面试又没过，这都第三次了'},
            {'text': '算了不说这个，你今天怎么样'},
            {'text': '还是有点难受'},
        ],
    },
]


def _fact_lines(system: str) -> list[dict]:
    out = []
    for line in system.splitlines():
        if line.startswith('{"s"'):
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


async def _latest_trace(engine: Any) -> dict:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text('SELECT id, query, selected_json FROM memory_retrieval_traces '
                     'ORDER BY rowid DESC LIMIT 1')
            )
        ).first()
    if row is None:
        return {'selected_count': 0}
    try:
        selected = json.loads(str(row[2] or '[]'))
    except ValueError:
        selected = []
    return {'trace_id': str(row[0]), 'query': str(row[1]), 'selected_count': len(selected)}


async def _run_turn(controller, pieces, mark, user_text) -> str:
    started = await controller.send(conversation_id=None, text=user_text)
    active = controller._active.get(started['run_id'])
    if active is not None:
        await asyncio.wait_for(active.task, timeout=180)
    bubbles: dict[str, list[str]] = {}
    for message_id, txt in pieces[mark:]:
        bubbles.setdefault(message_id, []).append(txt)
    return '\n\n'.join(''.join(p).strip() for p in bubbles.values() if ''.join(p).strip())


async def run_arm(arm: str, out_dir: Path) -> dict:
    import tempfile

    if arm == 'provider':
        from sora.ports.model import OpenAICompatibleModel
        from sora.ports.model_profiles import openai_settings
        settings = openai_settings()
        if settings is None:
            return {'arm': arm, 'skipped': True, 'reason': 'chat provider unconfigured'}
        inner = OpenAICompatibleModel(settings)
    else:
        inner = _StandInModel()
    capture = _Capture(inner)
    pin_scratch_root_or_force()
    transcript: list[dict] = []
    with tempfile.TemporaryDirectory(prefix='sora-humanlike-', ignore_cleanup_errors=True) as tmp:
        engine = await create_engine(Path(tmp) / 'humanlike.db')
        await apply_migrations(engine)
        store = ConversationStore(engine)
        cog = CognitionStore(engine)
        committer = CognitiveCommitter(engine)
        emotion = AppraisalEmotionStore(engine)
        relationship = SelfRelationshipStore(engine)
        care = CareStore(engine)
        reflection = ReflectionStore(engine)
        clock = SystemClock()
        for scenario in SCENARIOS:
            pieces: list[tuple[str, str]] = []
            async def emit(kind: str, payload: dict, _p=pieces) -> None:
                if kind == 'conversation.delta':
                    _p.append(
                        (str(payload.get('message_id') or ''), str(payload.get('text') or ''))
                    )
            controller = RunController(
                store, capture, emit, cognition=cog, emotion=emotion,
                relationship=relationship, care=care, reflection=reflection,
                committer=committer, clock=clock,
            )
            for i, turn in enumerate(scenario['turns']):
                mark = len(pieces)
                try:
                    reply = await _run_turn(controller, pieces, mark, turn['text'])
                except Exception as exc:
                    reply = ''
                    print(f"WARN {scenario['id']} turn{i} failed: {type(exc).__name__}")
                facts = _fact_lines(capture.last_system)
                trace = await _latest_trace(engine)
                expect = turn.get('expect')
                counts = {
                    'reply_nonempty': bool(reply),
                    'fact_lines': len(facts),
                    'quote_present': any('q' in f for f in facts),
                    'chinese_label_present': any('pl' in f for f in facts),
                    'relative_time_present': any('rt' in f for f in facts),
                    'selected_count': trace.get('selected_count', 0),
                }
                if expect:
                    counts['expect_in_reply'] = expect in reply
                    counts['expect_in_facts'] = any(
                        expect == f.get('o') or expect in str(f.get('q', ''))
                        for f in facts
                    )
                transcript.append({
                    'arm': arm, 'scenario': scenario['id'], 'turn': i,
                    'user': turn['text'], 'reply': reply,
                    'fact_lines': facts, 'trace': trace, 'counts': counts,
                })
                if arm == 'provider':
                    await asyncio.sleep(2.0)
            for rid in list(controller._active):
                await controller.cancel(rid)
        close = getattr(inner, 'aclose', None)
        if callable(close):
            await close()
        await dispose_engine(engine)
    return {'arm': arm, 'skipped': False, 'transcript': transcript}


def _summarize(transcript: list[dict]) -> dict:
    turns = len(transcript)
    def rate(key):
        vals = [t['counts'].get(key) for t in transcript if key in t['counts']]
        return round(sum(1 for v in vals if v) / len(vals), 4) if vals else None
    return {
        'turns': turns,
        'reply_nonempty_rate': rate('reply_nonempty'),
        'quote_present_rate': rate('quote_present'),
        'chinese_label_present_rate': rate('chinese_label_present'),
        'relative_time_present_rate': rate('relative_time_present'),
        'expect_in_reply_rate': rate('expect_in_reply'),
        'expect_in_facts_rate': rate('expect_in_facts'),
    }


def _blind_review(transcript: list[dict]) -> str:
    lines = ['# 自然度盲评（人工填写，勿看 counts）', '']
    for t in transcript:
        lines.append(f"## {t['scenario']} · 第 {t['turn']+1} 轮")
        lines.append(f"用户：{t['user']}")
        lines.append(f"早空：{t['reply'] or '（空）'}")
        lines.append('自然度(1-5)：__  情绪承接(1-5)：__  边界诚实(1-5)：__')
        lines.append('')
    return '\n'.join(lines)


def _scores_template(transcript: list[dict]) -> list[dict]:
    return [
        {
            'scenario': t['scenario'], 'turn': t['turn'],
            'naturalness': None, 'emotion_fit': None, 'boundary_honesty': None,
        }
        for t in transcript
    ]


def _collect_scores(path: Path, out_dir: Path) -> int:
    data = json.loads(path.read_text(encoding='utf-8'))
    summary: dict = {}
    for dim in ('naturalness', 'emotion_fit', 'boundary_honesty'):
        vals = [row[dim] for row in data if isinstance(row.get(dim), (int, float))]
        summary[dim] = {
            'scored': len(vals),
            'mean': round(sum(vals) / len(vals), 3) if vals else None,
        }
    (out_dir / 'scores_summary.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8'
    )
    print('SCORES_SUMMARY ' + json.dumps(summary, ensure_ascii=False))
    return 0


async def _amain(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description='Humanlike multi-turn observation')
    parser.add_argument('--provider', action='store_true', help='also run the real chat arm')
    parser.add_argument('--out', default=str(REPO_ROOT / 'dist' / 'humanlike'))
    parser.add_argument('--collect-scores', default=None, help='summarize a filled scores JSON')
    args = parser.parse_args(argv)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.collect_scores:
        return _collect_scores(Path(args.collect_scores), out_dir)
    arms = ['offline'] + (['provider'] if args.provider else [])
    all_transcript: list[dict] = []
    summary: dict = {}
    for arm in arms:
        result = await run_arm(arm, out_dir)
        if result.get('skipped'):
            print(f"SKIP {arm}: {result.get('reason')}")
            summary[arm] = {'skipped': True}
            continue
        all_transcript.extend(result['transcript'])
        summary[arm] = _summarize(result['transcript'])
        print(f"ARM {arm}: {json.dumps(summary[arm], ensure_ascii=False)}")
    (out_dir / 'transcript.json').write_text(
        json.dumps(all_transcript, ensure_ascii=False, indent=2), encoding='utf-8'
    )
    (out_dir / 'counts.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8'
    )
    (out_dir / 'blind_review.md').write_text(_blind_review(all_transcript), encoding='utf-8')
    (out_dir / 'scores_template.json').write_text(
        json.dumps(_scores_template(all_transcript), ensure_ascii=False, indent=2),
        encoding='utf-8',
    )
    print(f'HUMANLIKE_READING_OK out={out_dir}')
    return 0


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_amain(sys.argv[1:] if argv is None else argv))


if __name__ == '__main__':
    raise SystemExit(main())
