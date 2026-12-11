from __future__ import annotations

from sora.cognition.interpretation import strip_function_words


def chinese_bigrams(value: str) -> set[str]:
    characters = [ch for ch in value if "\u4e00" <= ch <= "\u9fff"]
    return {
        characters[index] + characters[index + 1]
        for index in range(len(characters) - 1)
    }


def bigram_overlap(query: str, haystack: str, *, minimum: int = 2, ratio: float = 0.5) -> bool:
    # 口语短查询里的「我/你/什么/吗」会把真正的内容二元组稀释掉：「我喜欢什么」
    # 与「user喜欢咖啡」只共享「喜欢」，原来的 minimum=2 判成不命中。
    # 先去掉封闭虚词表，再按剩下的内容二元组判定。内容二元组不超过两个时放宽到
    # minimum=1；为避免「食物0」这类带编号的查询靠单个「食物」命中 50 条事实，
    # 放宽只在剩余内容就是这个二元组本身时生效。没有内容二元组一律不命中，
    # 「在吗」「哦」「嗯嗯」「你好」因此保持零召回。
    content = strip_function_words(query)
    query_bigrams = chinese_bigrams(content)
    if not query_bigrams:
        # 「我爱喝啥」去掉虚词后只剩单字「喝」。剥完只剩一个实字时退回原查询
        # 的二元组，但只认包含这个实字的那一组：「爱喝」能命中「user爱喝咖啡」，
        # 「你叫什么」的「什么」和「我来了」的「发来/来的」却不算——后者会靠
        # 旧批次头里的「发来的消息」误命中。「在吗」「哦」「嗯嗯」「你好」剥完
        # 没有可命中的实字二元组，保持零召回。
        if not content or len(content) != 1 or not "一" <= content <= "鿿":
            return False
        shared = chinese_bigrams(query) & chinese_bigrams(haystack)
        return any(content in bigram for bigram in shared)
    shared = query_bigrams & chinese_bigrams(haystack)
    single_content = len(query_bigrams) <= 2 and content in query_bigrams
    if single_content:
        return bool(shared)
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
