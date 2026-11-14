# _split_statements 的语句边界判定（db.py 切分器的单测）。
#
# 分号只在语句边界切分：字符串字面量（含 '' 转义）、注释、CREATE TRIGGER
# 的 BEGIN...END 体内的分号不是边界。既有调用方（静态迁移脚本、0020 的
# 多语句 DDL）在这些脚本上的切分结果必须与旧的 str.split(";") 完全一致。

from __future__ import annotations

import pytest

from sora.store.db import _memory_revision_trigger_script, _split_statements


def test_plain_statements_split_as_before() -> None:
    out = _split_statements("CREATE TABLE a (id TEXT);\nCREATE INDEX i ON a (id);")
    assert out == ["CREATE TABLE a (id TEXT)", "CREATE INDEX i ON a (id)"]


def test_empty_fragments_are_dropped() -> None:
    assert _split_statements(";;\n  ;\n") == []


def test_default_literal_with_semicolon_stays_one_statement() -> None:
    out = _split_statements("CREATE TABLE t (a TEXT DEFAULT ';');")
    assert out == ["CREATE TABLE t (a TEXT DEFAULT ';')"]


def test_escaped_quote_inside_string_keeps_literal_together() -> None:
    out = _split_statements("INSERT INTO t VALUES ('it''s; fine');")
    assert out == ["INSERT INTO t VALUES ('it''s; fine')"]


def test_double_quoted_string_with_semicolon_stays_together() -> None:
    out = _split_statements('CREATE TABLE t (a TEXT DEFAULT "x;y");')
    assert out == ['CREATE TABLE t (a TEXT DEFAULT "x;y")']


def test_line_comment_semicolon_does_not_split() -> None:
    out = _split_statements("-- a; comment\nCREATE TABLE t (id TEXT);")
    assert out == ["-- a; comment\nCREATE TABLE t (id TEXT)"]


def test_block_comment_semicolon_does_not_split() -> None:
    out = _split_statements("/* x ; y */ CREATE TABLE t (id TEXT);")
    assert out == ["/* x ; y */ CREATE TABLE t (id TEXT)"]


def test_trigger_body_semicolons_stay_inside_the_trigger() -> None:
    sql = (
        "CREATE TRIGGER t_memory_revision AFTER INSERT ON messages\n"
        "BEGIN\n"
        "    UPDATE messages SET memory_revision =\n"
        "        (SELECT revision FROM memory_context_state WHERE id = 1)\n"
        "    WHERE id = NEW.id;\n"
        "END;"
    )
    out = _split_statements(sql)
    assert len(out) == 1
    assert out[0].startswith("CREATE TRIGGER")
    assert out[0].endswith("END")


def test_statements_after_a_trigger_continue_splitting() -> None:
    sql = (
        "CREATE TRIGGER trg AFTER INSERT ON t\n"
        "BEGIN\n"
        "    UPDATE t SET x = 1 WHERE id = NEW.id;\n"
        "END;\n"
        "CREATE TABLE next (id TEXT);"
    )
    out = _split_statements(sql)
    assert len(out) == 2
    assert out[0].startswith("CREATE TRIGGER")
    assert out[1] == "CREATE TABLE next (id TEXT)"


def test_temp_trigger_is_recognized() -> None:
    sql = (
        "CREATE TEMPORARY TRIGGER trg BEFORE INSERT ON t\n"
        "BEGIN\n"
        "    SELECT 1;\n"
        "END;"
    )
    assert len(_split_statements(sql)) == 1

def test_comment_between_create_and_trigger_keeps_trigger_word_order() -> None:
    """CREATE 与 TRIGGER 之间的标点/注释不清空词序：触发器体不被切坏。"""

    sql = (
        "CREATE /* look */ TRIGGER t AFTER INSERT ON x BEGIN "
        "UPDATE y SET v = 1; UPDATE z SET w = 2; END;"
    )
    out = _split_statements(sql)
    assert len(out) == 1, "触发器体内的分号仍是体的一部分"
    assert out[0].count(";") == 2


def test_an_unterminated_block_comment_is_a_broken_script() -> None:
    """未闭合的块注释是损坏的脚本：当场报错，不静默吞掉后续语句。"""

    with pytest.raises(ValueError, match="unterminated block comment"):
        _split_statements("CREATE TABLE a (id TEXT); /* never closed")


def test_case_end_inside_a_trigger_is_not_the_body_end() -> None:
    """触发器体里的 CASE...END：CASE 的 END 只闭表达式，体内分号仍属于体。"""
    sql = (
        "CREATE TRIGGER trg AFTER INSERT ON t\n"
        "BEGIN\n"
        "    UPDATE t SET x = CASE WHEN NEW.v > 0 THEN 1 ELSE 0 END;\n"
        "    UPDATE t SET y = 2;\n"
        "END;"
    )
    out = _split_statements(sql)
    assert len(out) == 1, "含 CASE 的触发器必须整条成一句，不许被 CASE 的 END 切断"
    assert out[0].startswith("CREATE TRIGGER")
    assert out[0].endswith("END")
    assert out[0].count(";") == 2, "两处体内分号都保留在触发器里"


def test_nested_case_ends_inside_a_trigger_stay_balanced() -> None:
    """嵌套 CASE 用层数配平：两个 END 都先闭 CASE，体 END 才是最后一个。"""
    sql = (
        "CREATE TRIGGER trg AFTER INSERT ON t\n"
        "BEGIN\n"
        "    UPDATE t SET x = CASE WHEN NEW.v > 0 "
        "THEN CASE WHEN NEW.v > 9 THEN 2 ELSE 1 END ELSE 0 END;\n"
        "END;"
    )
    out = _split_statements(sql)
    assert len(out) == 1
    assert out[0].endswith("END")
    assert out[0].count("END") == 3, "两个 CASE 的 END 加一个体 END"


def test_when_clause_case_does_not_disturb_the_body() -> None:
    """BEGIN 之前的 WHEN 子句里的 CASE...END 不参与体的判定。"""
    sql = (
        "CREATE TRIGGER trg AFTER INSERT ON t\n"
        "WHEN (CASE WHEN NEW.v > 0 THEN 1 ELSE 0 END) = 1\n"
        "BEGIN\n"
        "    UPDATE t SET y = 2;\n"
        "END;"
    )
    out = _split_statements(sql)
    assert len(out) == 1
    assert out[0].endswith("END")


def test_statements_after_a_trigger_with_case_still_split() -> None:
    """含 CASE 的触发器结束后，后续语句照常按分号切分。"""
    sql = (
        "CREATE TRIGGER trg AFTER INSERT ON t\n"
        "BEGIN\n"
        "    UPDATE t SET x = CASE WHEN NEW.v > 0 THEN 1 ELSE 0 END;\n"
        "END;\n"
        "CREATE TABLE next (id TEXT);"
    )
    out = _split_statements(sql)
    assert len(out) == 2
    assert out[0].startswith("CREATE TRIGGER") and out[0].endswith("END")
    assert out[1] == "CREATE TABLE next (id TEXT)"


def test_case_in_a_plain_statement_splits_on_its_semicolon() -> None:
    """非触发器语句里的 CASE...END：分号仍是边界，回归保护。"""
    sql = (
        "SELECT CASE WHEN a > 0 THEN 1 ELSE 0 END AS v FROM t;\n"
        "CREATE INDEX i ON t (a);"
    )
    out = _split_statements(sql)
    assert len(out) == 2
    assert out[0].startswith("SELECT CASE")
    assert out[1] == "CREATE INDEX i ON t (a)"


def test_case_words_inside_a_literal_or_comment_do_not_change_depth() -> None:
    """字符串与注释里的 CASE/END 字样由词法层整体吞掉，不参与层数配平。"""
    sql = (
        "CREATE TRIGGER trg AFTER INSERT ON t\n"
        "BEGIN\n"
        "    UPDATE t SET note = 'CASE END CASE';\n"
        "    /* CASE END */ UPDATE t SET x = 1;\n"
        "END;"
    )
    out = _split_statements(sql)
    assert len(out) == 1, "字面量与注释里的词不该把体判定弄乱"
    assert out[0].endswith("END")
    assert out[0].count(";") == 2

def test_0020_trigger_script_splits_into_four_executable_ddl() -> None:
    """0020 的四条 CREATE TRIGGER 走统一切分器：切出四条，体内分号保留。"""
    out = _split_statements(_memory_revision_trigger_script())
    assert len(out) == 4
    for statement, table in zip(
        out,
        (
            "messages",
            "interaction_evidence",
            "care_preferences",
            "relationship_agreements",
        ),
        strict=True,
    ):
        assert statement.startswith(f"CREATE TRIGGER {table}_memory_revision")
        assert statement.endswith("END")
        assert statement.count(";") == 1, "只有体内 UPDATE 的分号留在语句里"
        assert "END" in statement and "BEGIN" in statement



