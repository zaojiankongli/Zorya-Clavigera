from __future__ import annotations


def chinese_bigrams(value: str) -> set[str]:
    characters = [ch for ch in value if "\u4e00" <= ch <= "\u9fff"]
    return {
        characters[index] + characters[index + 1]
        for index in range(len(characters) - 1)
    }


def bigram_overlap(query: str, haystack: str, *, minimum: int = 2, ratio: float = 0.5) -> bool:
    query_bigrams = chinese_bigrams(query)
    if not query_bigrams:
        return False
    shared = query_bigrams & chinese_bigrams(haystack)
    return len(shared) >= minimum and len(shared) / len(query_bigrams) >= ratio


def token_set(value: str) -> set[str]:
    lowered = value.lower()
    tokens: set[str] = set()
    for word in lowered.replace("\n", " ").split():
        if word:
            tokens.add(word)
    tokens.update(chinese_bigrams(lowered))
    tokens.update(ch for ch in lowered if "\u4e00" <= ch <= "\u9fff")
    return tokens
