"""Chinese retrieval sample.

FTS selects first. A configured embedding may only reorder facts the query
policy already allows. Time, contradiction, and abstain are decided by
``facts_for_query``, not cosine. VECTOR_RAW embeds
``encode_query_for_embedding`` / ``encode_fact_for_embedding`` and ranks
the five labeled facts with ``nearest_or_abstain``. Below
``VECTOR_ABSTAIN_MIN_COSINE`` is abstain. VECTOR_RAW_GATE is printed and
does not fail the process. VECTOR_REWRITE_GATE classifies paraphrases against
the closed prototype set, then runs ``facts_for_query`` on the canonical
question. VECTOR_OPEN_REWRITE_GATE uses paraphrases the closed set does
not cover. Live SiliconFlow currently fails only on hukou (world
knowledge; cosine to name is below the prototype floor). That remaining
fail is expected. VECTOR_LIBRARY_RAW_GATE is unrestricted
nearest neighbor over a larger distractor library. Those three are printed
and do not fail the process. Prints models and labels only; never the key.

Exit 2 when embedding is unconfigured, 1 when fused or policy-gated ranking
fails, 0 only when FTS, fused, and policy-gated ranking pass. Six-query
pass plus a closed rewrite or library gate is still not 11.4 acceptance.
Do not add a regex or exemplar to make VECTOR_OPEN_REWRITE_GATE pass.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from sora.cognition.retrieval import (
    PREDICATE_PROTOTYPES,
    align_prototype_with_query,
    encode_fact_for_embedding,
    encode_query_for_embedding,
    facts_for_query,
    match_query_prototype,
    nearest_or_abstain,
    retrieve_assertions,
)
from sora.cognition.store import CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine

FTS_QUERIES = [
    ("这个人喜欢的东西是什么", ["咖啡"]),
    ("她怎么称呼", ["小策"]),
    ("最早怎么称呼", ["阿策"]),
    ("现在怎么称呼", ["小策"]),
    ("这个人落脚在哪", []),
    ("这个人喜欢什么颜色", []),
]


@dataclass(frozen=True, slots=True)
class EvalFact:
    id: str
    subject: str
    predicate: str
    object: str
    status: str
    created_at: str
    text: str


EVAL_FACTS = [
    EvalFact(
        "tea", "user", "likes", "茶", "superseded", "2026-09-20T00:00:00+00:00", "用户喜欢茶"
    ),
    EvalFact(
        "coffee", "user", "likes", "咖啡", "active", "2026-09-21T00:00:00+00:00", "用户喜欢咖啡"
    ),
    EvalFact(
        "dislike-tea",
        "user",
        "dislikes",
        "茶",
        "active",
        "2026-09-21T00:00:01+00:00",
        "用户不喜欢茶",
    ),
    EvalFact(
        "old-name", "user", "name", "阿策", "superseded", "2026-09-20T00:00:00+00:00", "用户叫阿策"
    ),
    EvalFact(
        "new-name", "user", "name", "小策", "active", "2026-09-22T00:00:00+00:00", "用户叫小策"
    ),
]
LIBRARY_FACTS = [
    *EVAL_FACTS,
    EvalFact(
        "job",
        "user",
        "works_as",
        "工程师",
        "active",
        "2026-09-22T01:00:00+00:00",
        "用户是工程师",
    ),
    EvalFact(
        "pet",
        "user",
        "has_pet",
        "金鱼",
        "active",
        "2026-09-22T01:01:00+00:00",
        "用户养金鱼",
    ),
    EvalFact(
        "season",
        "user",
        "likes_season",
        "春天",
        "active",
        "2026-09-22T01:02:00+00:00",
        "用户喜欢春天",
    ),
]
VECTOR_EXPECT = {
    "这个人喜欢的东西是什么": "coffee",
    "她怎么称呼": "new-name",
    "最早怎么称呼": "old-name",
    "现在怎么称呼": "new-name",
    "这个人落脚在哪": "abstain",
    "这个人喜欢什么颜色": "abstain",
}
REWRITE_QUERIES = [
    ("人家平时怎么叫她", "new-name"),
    ("她平常爱吃啥", "coffee"),
    ("那位平常喝什么", "coffee"),
    ("她以前别人怎么叫", "old-name"),
    ("她今年多大了", "abstain"),
    ("她做什么工作", "abstain"),
    ("她不爱吃啥", "dislike-tea"),
    ("她讨厌吃什么", "dislike-tea"),
    ("她养了什么", "abstain"),
    ("她喜欢什么季节", "abstain"),
]
# Outside PREDICATE_PROTOTYPES. Product-correct labels; the closed rewrite
# is expected to miss several. Do not add a regex or exemplar to make this pass.
OPEN_REWRITE_QUERIES = [
    ("她从前对外怎么自称", "old-name"),
    ("她户口本上写啥", "new-name"),
    ("别人给她取过什么外号", "abstain"),
    ("她听什么歌", "abstain"),
    ("她对什么上瘾", "abstain"),
    ("她开什么车", "abstain"),
    ("她过敏什么", "abstain"),
]
LIBRARY_RAW_EXPECT = {
    "这个人喜欢什么颜色": "abstain",
    "她今年多大了": "abstain",
    "现在怎么称呼": "new-name",
}


def _post(url: str, key: str, payload: dict) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _cosine(left: list[float], right: list[float]) -> float:
    dot = sum(x * y for x, y in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(x * x for x in left))
    right_norm = math.sqrt(sum(y * y for y in right))
    return dot / (left_norm * right_norm) if left_norm and right_norm else 0.0


def _embed(base: str, key: str, model: str, texts: list[str]) -> list[list[float]]:
    embedded = _post(base + "/embeddings", key, {"model": model, "input": texts})
    rows = sorted(embedded["data"], key=lambda item: item["index"])
    return [item["embedding"] for item in rows]


async def _fts_cases() -> list[tuple[str, list[str]]]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        engine = await create_engine(Path(directory) / "state.db")
        await apply_migrations(engine)
        cog = CognitionStore(engine)
        day1 = await cog.append_evidence(content="第一天我叫阿策，喜欢茶", source="day-1")
        await cog.upsert_assertion(
            subject="user", predicate="name", object="阿策", source_evidence_id=day1
        )
        await cog.upsert_assertion(
            subject="user", predicate="likes", object="茶", source_evidence_id=day1
        )
        day2 = await cog.append_evidence(content="第二天改口喜欢咖啡，不喜欢茶", source="day-2")
        await cog.upsert_assertion(
            subject="user", predicate="likes", object="咖啡", source_evidence_id=day2
        )
        await cog.upsert_assertion(
            subject="user", predicate="dislikes", object="茶", source_evidence_id=day2
        )
        day3 = await cog.append_evidence(content="第三天改叫小策", source="day-3")
        await cog.upsert_assertion(
            subject="user", predicate="name", object="小策", source_evidence_id=day3
        )
        selected: list[tuple[str, list[str]]] = []
        for query, _expected in FTS_QUERIES:
            got = [item.object for item in (await retrieve_assertions(engine, query))[0]]
            selected.append((query, got))
            print(f"FTS {query} selected={','.join(got) or '(empty)'}")
        await dispose_engine(engine)
    return selected


def _fuse(
    selected: list[str], query_vector: list[float], fact_vectors: dict[str, list[float]]
) -> list[str]:
    if not selected:
        return []
    return sorted(selected, key=lambda item: -_cosine(query_vector, fact_vectors[item]))


def _nearest_label(
    query_vector: list[float],
    labels: list[str],
    vectors: dict[str, list[float]],
    *,
    min_cosine: float | None = None,
) -> tuple[str, float]:
    subset = {label: vectors[label] for label in labels if label in vectors}
    kwargs = {} if min_cosine is None else {"min_cosine": min_cosine}
    return nearest_or_abstain(query_vector, subset, **kwargs)


def _policy_labels(query: str) -> list[str]:
    return [item.id for item in facts_for_query(query, list(EVAL_FACTS))]


def _classified_rewrite(
    query: str,
    query_vector: list[float],
    proto_vectors: dict[str, list[list[float]]],
) -> tuple[str, str | None]:
    proto = align_prototype_with_query(
        query, match_query_prototype(query_vector, proto_vectors, query=query)
    )
    if proto is None or proto.unrecorded:
        return "abstain", None if proto is None else proto.id
    allowed = facts_for_query(proto.canonical_query, list(LIBRARY_FACTS))
    return (allowed[0].id if allowed else "abstain"), proto.id


def main() -> int:
    selected = asyncio.run(_fts_cases())
    expected = dict(FTS_QUERIES)
    fts_ok = all(got == expected[query] for query, got in selected)
    print(f"FTS_GATE {'pass' if fts_ok else 'fail'}")
    key = os.environ.get("SORA_EMBEDDING_API_KEY", "")
    base = os.environ.get("SORA_EMBEDDING_BASE_URL", "").rstrip("/")
    model = os.environ.get("SORA_EMBEDDING_MODEL", "")
    rerank = os.environ.get("SORA_RERANK_MODEL", "")
    if not key or not base or not model:
        print("EMBED_EVAL profile=unconfigured vector=disabled")
        print("FUSED not_run reason=unconfigured")
        print("VECTOR_GATE not_run reason=unconfigured")
        return 2
    labels = ["茶", "咖啡", "阿策", "小策"]
    queries = [query for query, _got in selected]
    rewrite_queries = [query for query, _expect in REWRITE_QUERIES]
    open_rewrite_queries = [query for query, _expect in OPEN_REWRITE_QUERIES]
    proto_texts = [text for item in PREDICATE_PROTOTYPES for text in item.embed_texts]
    proto_counts = [len(item.embed_texts) for item in PREDICATE_PROTOTYPES]
    encoded_queries = [encode_query_for_embedding(query) for query in queries]
    encoded_facts = [encode_fact_for_embedding(fact) for fact in EVAL_FACTS]
    encoded_library = [encode_fact_for_embedding(fact) for fact in LIBRARY_FACTS]
    library_raw_queries = list(LIBRARY_RAW_EXPECT)
    encoded_library_queries = [
        encode_query_for_embedding(query) for query in library_raw_queries
    ]
    vectors = _embed(
        base,
        key,
        model,
        labels
        + queries
        + encoded_queries
        + encoded_facts
        + rewrite_queries
        + open_rewrite_queries
        + proto_texts
        + encoded_library
        + encoded_library_queries,
    )
    fused_vectors = dict(zip(labels, vectors[: len(labels)], strict=True))
    query_offset = len(labels)
    encoded_offset = query_offset + len(queries)
    fact_offset = encoded_offset + len(encoded_queries)
    rewrite_offset = fact_offset + len(EVAL_FACTS)
    open_offset = rewrite_offset + len(rewrite_queries)
    proto_offset = open_offset + len(open_rewrite_queries)
    library_offset = proto_offset + len(proto_texts)
    library_query_offset = library_offset + len(LIBRARY_FACTS)
    query_vectors = vectors[query_offset:encoded_offset]
    encoded_query_vectors = vectors[encoded_offset:fact_offset]
    fact_vectors = dict(
        zip(
            [fact.id for fact in EVAL_FACTS],
            vectors[fact_offset:rewrite_offset],
            strict=True,
        )
    )
    rewrite_vectors = vectors[rewrite_offset:open_offset]
    open_rewrite_vectors = vectors[open_offset:proto_offset]
    proto_vectors: dict[str, list[list[float]]] = {}
    cursor = proto_offset
    for proto, count in zip(PREDICATE_PROTOTYPES, proto_counts, strict=True):
        proto_vectors[proto.id] = vectors[cursor : cursor + count]
        cursor += count
    library_vectors = dict(
        zip(
            [fact.id for fact in LIBRARY_FACTS],
            vectors[library_offset:library_query_offset],
            strict=True,
        )
    )
    library_query_vectors = vectors[library_query_offset:]
    print(
        "EMBED_EVAL profile=configured "
        f"embedding_model={model} rerank_model={rerank or 'none'} dim={len(vectors[0])}"
    )
    fused_ok = fts_ok
    for offset, (query, chosen) in enumerate(selected):
        fused = _fuse(chosen, query_vectors[offset], fused_vectors)
        print(f"FUSED {query} selected={','.join(fused) or '(empty)'}")
        if fused != expected[query]:
            fused_ok = False
    print(f"FUSED_GATE {'pass' if fused_ok else 'fail'}")
    quality_ok = True
    raw_ok = True
    raw_ids = [fact.id for fact in EVAL_FACTS]
    for offset, query in enumerate(queries):
        raw_label, raw_score = _nearest_label(
            encoded_query_vectors[offset], raw_ids, fact_vectors
        )
        raw_hit = raw_label == VECTOR_EXPECT[query]
        raw_ok = raw_ok and raw_hit
        print(
            f"VECTOR_RAW {query} nearest={raw_label} "
            f"score={round(raw_score, 4)} expect={VECTOR_EXPECT[query]} "
            f"{'pass' if raw_hit else 'fail'}"
        )
        allowed = _policy_labels(query)
        label, score = _nearest_label(
            encoded_query_vectors[offset],
            allowed,
            fact_vectors,
            min_cosine=0.0,
        )
        ok = label == VECTOR_EXPECT[query]
        quality_ok = quality_ok and ok
        print(
            f"VECTOR {query} nearest={label} allowed={','.join(allowed) or '(empty)'} "
            f"score={round(score, 4)} expect={VECTOR_EXPECT[query]} "
            f"{'pass' if ok else 'fail'}"
        )
        if rerank:
            if not allowed:
                print(f"RERANK {query} nearest=abstain score=0.0 pass")
                continue
            ranked_facts = [fact for fact in EVAL_FACTS if fact.id in allowed]
            documents = [encode_fact_for_embedding(fact) for fact in ranked_facts]
            result = _post(
                base + "/rerank",
                key,
                {
                    "model": rerank,
                    "query": encode_query_for_embedding(query),
                    "documents": documents,
                    "top_n": 1,
                },
            )
            hit = result["results"][0]
            rerank_label = ranked_facts[hit["index"]].id
            rerank_ok = rerank_label == VECTOR_EXPECT[query]
            quality_ok = quality_ok and rerank_ok
            print(
                f"RERANK {query} nearest={rerank_label} "
                f"score={round(hit['relevance_score'], 4)} "
                f"{'pass' if rerank_ok else 'fail'}"
            )
    print(f"VECTOR_RAW_GATE {'pass' if raw_ok else 'fail'}")
    print(f"VECTOR_GATE {'pass' if quality_ok else 'fail'}")
    rewrite_ok = True
    for offset, (query, expect) in enumerate(REWRITE_QUERIES):
        label, proto_id = _classified_rewrite(
            query, rewrite_vectors[offset], proto_vectors
        )
        hit = label == expect
        rewrite_ok = rewrite_ok and hit
        print(
            f"REWRITE {query} proto={proto_id} nearest={label} "
            f"expect={expect} {'pass' if hit else 'fail'}"
        )
    print(f"VECTOR_REWRITE_GATE {'pass' if rewrite_ok else 'fail'}")
    open_ok = True
    for offset, (query, expect) in enumerate(OPEN_REWRITE_QUERIES):
        label, proto_id = _classified_rewrite(
            query, open_rewrite_vectors[offset], proto_vectors
        )
        hit = label == expect
        open_ok = open_ok and hit
        print(
            f"OPEN_REWRITE {query} proto={proto_id} nearest={label} "
            f"expect={expect} {'pass' if hit else 'fail'}"
        )
    print(f"VECTOR_OPEN_REWRITE_GATE {'pass' if open_ok else 'fail'}")
    library_ok = True
    library_ids = [fact.id for fact in LIBRARY_FACTS]
    for offset, query in enumerate(library_raw_queries):
        label, score = nearest_or_abstain(
            library_query_vectors[offset],
            {item: library_vectors[item] for item in library_ids},
        )
        expect = LIBRARY_RAW_EXPECT[query]
        hit = label == expect
        library_ok = library_ok and hit
        print(
            f"VECTOR_LIBRARY_RAW {query} nearest={label} "
            f"score={round(score, 4)} expect={expect} {'pass' if hit else 'fail'}"
        )
    print(f"VECTOR_LIBRARY_RAW_GATE {'pass' if library_ok else 'fail'}")
    if not fused_ok or not quality_ok:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
