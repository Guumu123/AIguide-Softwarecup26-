from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCRIPT_PATH = Path(__file__).resolve()
BACKEND_ROOT = SCRIPT_PATH.parents[1]
PROJECT_ROOT = SCRIPT_PATH.parents[3]
DEFAULT_SOURCE = PROJECT_ROOT / "scenic-guide" / "var" / "guide.db"
DEMO_ROOT = PROJECT_ROOT / "scenic-guide" / "var" / "demo"
SCENIC_AREA = "灵山胜境"
DEMO_QUESTION = "灵山大佛有多高？"
DEMO_ANSWER = (
    "灵山大佛通高88米，其中佛体79米、莲花瓣9米；含台基总高101.5米。"
)
DEMO_CITATIONS = [
    {
        "content": "灵山大佛通高88米，其中佛体79米、莲花瓣9米。",
        "score": 0.99,
        "source": "演示知识资料",
    }
]


def _configure_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="在临时副本上演示 SQLite 建表、写入、约束和完整性检查。"
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=DEFAULT_SOURCE,
        help="只读源数据库，默认 scenic-guide/var/guide.db",
    )
    parser.add_argument(
        "--fast",
        action="store_true",
        help="五分钟演示模式，输出精简摘要",
    )
    parser.add_argument(
        "--keep",
        action="store_true",
        help="成功后保留临时数据库和知识目录",
    )
    return parser


def _backup_database(source_path: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    source_uri = f"{source_path.as_uri()}?mode=ro"
    with closing(
        sqlite3.connect(source_uri, uri=True, timeout=15)
    ) as source_connection:
        with closing(sqlite3.connect(destination, timeout=15)) as destination_connection:
            source_connection.backup(destination_connection)


def _table_names(database_path: Path) -> list[str]:
    with closing(sqlite3.connect(database_path, timeout=10)) as connection:
        rows = connection.execute(
            """
            SELECT name FROM sqlite_master
            WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
            ORDER BY name
            """
        ).fetchall()
    return [str(row[0]) for row in rows]


def _quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _primary_keys(database_path: Path) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    with closing(sqlite3.connect(database_path, timeout=10)) as connection:
        for table in _table_names(database_path):
            rows = connection.execute(
                f"PRAGMA table_info({_quote_identifier(table)})"
            ).fetchall()
            ordered = sorted(
                ((int(row[5]), str(row[1])) for row in rows if int(row[5]) > 0)
            )
            result[table] = [name for _, name in ordered]
    return result


def _foreign_keys(database_path: Path) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    with closing(sqlite3.connect(database_path, timeout=10)) as connection:
        for table in _table_names(database_path):
            rows = connection.execute(
                f"PRAGMA foreign_key_list({_quote_identifier(table)})"
            ).fetchall()
            for row in rows:
                result.append(
                    {
                        "table": table,
                        "from": str(row[3]),
                        "to_table": str(row[2]),
                        "to_column": str(row[4]),
                        "on_delete": str(row[6]),
                    }
                )
    return result


def _unique_constraints(database_path: Path) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    with closing(sqlite3.connect(database_path, timeout=10)) as connection:
        for table in _table_names(database_path):
            indexes = connection.execute(
                f"PRAGMA index_list({_quote_identifier(table)})"
            ).fetchall()
            for index in indexes:
                if not int(index[2]) or str(index[3]) == "pk":
                    continue
                index_name = str(index[1])
                columns = connection.execute(
                    f"PRAGMA index_info({_quote_identifier(index_name)})"
                ).fetchall()
                result.append(
                    {
                        "table": table,
                        "columns": [str(row[2]) for row in columns],
                        "origin": str(index[3]),
                    }
                )
    return result


def _format_primary_keys(primary_keys: dict[str, list[str]]) -> str:
    parts: list[str] = []
    for table, columns in primary_keys.items():
        if columns:
            parts.append(f"{table}({', '.join(columns)})")
    return "；".join(parts)


def _format_foreign_keys(foreign_keys: list[dict[str, str]]) -> str:
    if not foreign_keys:
        return "无"
    return "；".join(
        f"{item['table']}.{item['from']} -> "
        f"{item['to_table']}.{item['to_column']} "
        f"(ON DELETE {item['on_delete']})"
        for item in foreign_keys
    )


def _format_unique_constraints(constraints: list[dict[str, Any]]) -> str:
    if not constraints:
        return "无"
    parts: list[str] = []
    for item in constraints:
        columns = item["columns"]
        if not columns:
            continue
        # 单列唯一键和复合唯一键不是一回事，输出里直接标出来，避免口径混用。
        suffix = "（单列）" if len(columns) == 1 else ""
        parts.append(f"{item['table']}({', '.join(columns)}){suffix}")
    return "；".join(parts) if parts else "无"


LOGICAL_RELATIONS = (
    ("conversation_turn", "session_id", "conversation_session", "session_id"),
    ("route_recommendation", "session_id", "conversation_session", "session_id"),
    ("admin_session", "admin_id", "admin_user", "id"),
    ("admin_audit_log", "admin_id", "admin_user", "id"),
)


def _split_tables(tables: list[str]) -> tuple[list[str], list[str]]:
    """管理端表统一以 admin_ 前缀命名，其余按业务表统计。"""
    admin = [name for name in tables if name.startswith("admin_")]
    business = [name for name in tables if not name.startswith("admin_")]
    return business, admin


def _format_table_split(tables: list[str]) -> str:
    business, admin = _split_tables(tables)
    return (
        f"{len(tables)} 张表"
        f"（{len(business)} 张业务表 + {len(admin)} 张管理端表）"
    )


def _table_columns(database_path: Path, table: str) -> set[str]:
    with closing(sqlite3.connect(database_path, timeout=10)) as connection:
        rows = connection.execute(
            f"PRAGMA table_info({_quote_identifier(table)})"
        ).fetchall()
    return {str(row[1]) for row in rows}


def _logical_relations(database_path: Path) -> list[str]:
    """列出字段存在但没有物理外键、只靠应用层保证的关联。"""
    declared = {
        (item["table"], item["from"]) for item in _foreign_keys(database_path)
    }
    relations: list[str] = []
    for table, column, parent_table, parent_column in LOGICAL_RELATIONS:
        if column not in _table_columns(database_path, table):
            continue
        if parent_column not in _table_columns(database_path, parent_table):
            continue
        if (table, column) in declared:
            continue
        relations.append(f"{table}.{column} -> {parent_table}.{parent_column}")
    return relations


def _format_logical_relations(relations: list[str]) -> str:
    return "；".join(relations) if relations else "无"


def _scalar_count(
    database_path: Path,
    sql: str,
    parameters: tuple[Any, ...] = (),
) -> int:
    with closing(sqlite3.connect(database_path, timeout=10)) as connection:
        row = connection.execute(sql, parameters).fetchone()
    return int(row[0]) if row else 0


def _find_turn(store: Any, session_id: str, turn_id: str) -> dict[str, Any]:
    for item in store.recent_turns(limit=50):
        if item["session_id"] == session_id and item["turn_id"] == turn_id:
            return item
    raise RuntimeError("演示轮次未写入临时库")


def _insert_turn(
    store: Any,
    session_id: str,
    turn_id: str,
    answer: str,
) -> None:
    store.record_turn(
        session_id=session_id,
        turn_id=turn_id,
        input_mode="text",
        question=DEMO_QUESTION,
        answer=answer,
        citations=DEMO_CITATIONS,
        retrieval_source="demo",
        model="demo-script",
        total_ms=42,
    )


def _assert_duplicate_rejected(
    database_path: Path,
    session_id: str,
    turn_id: str,
) -> None:
    connection = sqlite3.connect(database_path, timeout=10)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO conversation_turn (
                session_id, turn_id, input_mode, user_text, answer_text, created_at
            ) VALUES (?, ?, 'text', 'duplicate', 'duplicate', ?)
            """,
            (
                session_id,
                turn_id,
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
            ),
        )
        connection.commit()
    except sqlite3.IntegrityError:
        connection.rollback()
        remaining = _scalar_count(
            database_path,
            """
            SELECT COUNT(*) FROM conversation_turn
            WHERE session_id = ? AND turn_id = ?
            """,
            (session_id, turn_id),
        )
        if remaining != 1:
            raise RuntimeError("唯一约束回滚后演示轮次数量异常")
        return
    else:
        raise RuntimeError("预期唯一约束失败，但重复 INSERT 成功了")
    finally:
        connection.close()


def _database_facts(database_path: Path) -> dict[str, Any]:
    with closing(sqlite3.connect(database_path, timeout=10)) as connection:
        journal_mode = str(
            connection.execute("PRAGMA journal_mode").fetchone()[0]
        )
        connection.execute("PRAGMA foreign_keys = ON")
        foreign_keys = int(
            connection.execute("PRAGMA foreign_keys").fetchone()[0]
        )
        integrity = str(
            connection.execute("PRAGMA integrity_check").fetchone()[0]
        )
        knowledge_foreign_keys = len(
            connection.execute("PRAGMA foreign_key_list(knowledge_chunk)").fetchall()
        )
    return {
        "journal_mode": journal_mode,
        "foreign_keys": foreign_keys,
        "knowledge_foreign_keys": knowledge_foreign_keys,
        "integrity": integrity,
    }


def _assert_cascade_delete(store: Any, database_path: Path) -> None:
    document = store.add_document(
        filename="demo-knowledge.md",
        doc_type="演示资料",
        mime_type="text/markdown",
        content=(
            "灵山大佛通高88米，其中佛体79米、莲花瓣9米；"
            "含台基总高101.5米。"
        ).encode("utf-8"),
    )
    document_id = str(document["id"])
    chunks_before = _scalar_count(
        database_path,
        "SELECT COUNT(*) FROM knowledge_chunk WHERE document_id = ?",
        (document_id,),
    )
    store.delete_document(document_id)
    chunks_after = _scalar_count(
        database_path,
        "SELECT COUNT(*) FROM knowledge_chunk WHERE document_id = ?",
        (document_id,),
    )
    if chunks_before < 1 or chunks_after != 0:
        raise RuntimeError("知识分块级联删除验证失败")


def _run_fast(
    store: Any,
    source_path: Path,
    database_path: Path,
    session_id: str,
    turn_id: str,
    run_token: str,
) -> None:
    tables = _table_names(database_path)
    primary_keys = _primary_keys(database_path)
    foreign_keys = _foreign_keys(database_path)
    unique_constraints = _unique_constraints(database_path)
    turns_before = _scalar_count(
        database_path,
        "SELECT COUNT(*) FROM conversation_turn",
    )
    print(
        f"[1/9] 临时副本创建完成：{database_path.name}"
        f"（源库只读：{source_path.name}）"
    )
    print(f"[2/9] 运行时表结构就绪：{_format_table_split(tables)}")
    print(f"[3/9] 主键：{_format_primary_keys(primary_keys)}")
    print(f"[4/9] 物理外键：{_format_foreign_keys(foreign_keys)}")
    print(
        "[5/9] 逻辑关联："
        f"{_format_logical_relations(_logical_relations(database_path))}；"
        f"唯一键：{_format_unique_constraints(unique_constraints)}"
    )

    _insert_turn(store, session_id, turn_id, DEMO_ANSWER)
    store.save_faq(
        faq_id=None,
        scenic_area=SCENIC_AREA,
        question=f"演示 FAQ：灵山大佛有多高？（{run_token}）",
        answer=DEMO_ANSWER,
        category="演示",
        priority=100,
        enabled=True,
    )
    turns_after = _scalar_count(
        database_path,
        "SELECT COUNT(*) FROM conversation_turn",
    )
    print(
        "[6/9] 写入会话、轮次和 FAQ 成功，"
        f"conversation_turn {turns_before} -> {turns_after}"
    )

    _assert_duplicate_rejected(database_path, session_id, turn_id)
    print("[7/9] 重复轮次被唯一约束拒绝，事务已回滚")

    _assert_cascade_delete(store, database_path)
    print("[8/9] 分块级联删除通过，外键行为已实际验证")

    facts = _database_facts(database_path)
    print(
        f"[9/9] integrity_check={facts['integrity']}，"
        f"journal_mode={facts['journal_mode']}，"
        f"foreign_keys={facts['foreign_keys']}"
    )


def _run_full(
    store: Any,
    source_path: Path,
    database_path: Path,
    session_id: str,
    turn_id: str,
    run_token: str,
) -> None:
    tables = _table_names(database_path)
    primary_keys = _primary_keys(database_path)
    foreign_keys = _foreign_keys(database_path)
    unique_constraints = _unique_constraints(database_path)
    turns_before = _scalar_count(
        database_path,
        "SELECT COUNT(*) FROM conversation_turn",
    )
    print(f"[1/12] 源库以只读模式打开：{source_path}")
    print(f"[2/12] 临时副本：{database_path}")
    print(f"[3/12] 表结构：{_format_table_split(tables)}")
    print(f"[4/12] 主键：{_format_primary_keys(primary_keys)}")
    print(f"[5/12] 物理外键：{_format_foreign_keys(foreign_keys)}")
    print(
        "[6/12] 逻辑关联："
        f"{_format_logical_relations(_logical_relations(database_path))}"
    )
    print(f"[7/12] 唯一键：{_format_unique_constraints(unique_constraints)}")

    _insert_turn(store, session_id, turn_id, DEMO_ANSWER)
    store.save_faq(
        faq_id=None,
        scenic_area=SCENIC_AREA,
        question=f"演示 FAQ：灵山大佛有多高？（{run_token}）",
        answer=DEMO_ANSWER,
        category="演示",
        priority=100,
        enabled=True,
    )
    route_id = store.record_route(
        session_id=session_id,
        interests=["历史文化", "亲子"],
        companions="家庭",
        available_minutes=240,
        total_minutes=210,
        route=[
            {"name": "九龙灌浴", "minutes": 40},
            {"name": "灵山大佛", "minutes": 90},
            {"name": "灵山梵宫", "minutes": 80},
        ],
    )
    store.adopt_route(route_id)
    turns_after = _scalar_count(
        database_path,
        "SELECT COUNT(*) FROM conversation_turn",
    )
    print(
        "[8/12] 写入会话、轮次、FAQ 和路线成功，"
        f"conversation_turn {turns_before} -> {turns_after}，"
        f"route_id={route_id}"
    )

    turn = _find_turn(store, session_id, turn_id)
    print(
        f"[9/12] 查询命中：{turn['question']} -> "
        f"{str(turn['answer'])[:60]}...；source={turn['retrieval_source']}"
    )

    _insert_turn(store, session_id, turn_id, f"{DEMO_ANSWER}（幂等更新）")
    same_turn_count = _scalar_count(
        database_path,
        """
        SELECT COUNT(*) FROM conversation_turn
        WHERE session_id = ? AND turn_id = ?
        """,
        (session_id, turn_id),
    )
    if same_turn_count != 1:
        raise RuntimeError("同轮次幂等更新后数量不为 1")
    print("[10/12] 同轮次重复调用保持 1 行，ON CONFLICT 更新生效")

    _assert_duplicate_rejected(database_path, session_id, turn_id)
    print("[11/12] 唯一约束拒绝重复 INSERT 并回滚；继续验证级联删除")

    _assert_cascade_delete(store, database_path)

    facts = _database_facts(database_path)
    if facts["knowledge_foreign_keys"] < 1:
        raise RuntimeError("knowledge_chunk 缺少外键")
    print(
        "[12/12] 分块级联删除通过；"
        f"integrity_check={facts['integrity']}，"
        f"journal_mode={facts['journal_mode']}，"
        f"foreign_keys={facts['foreign_keys']}"
    )


def _remove_workdir(workdir: Path) -> None:
    demo_root = DEMO_ROOT.resolve()
    resolved = workdir.resolve()
    if resolved == demo_root or demo_root not in resolved.parents:
        raise RuntimeError(f"拒绝删除演示目录之外的路径：{resolved}")
    shutil.rmtree(resolved)


def main() -> int:
    _configure_output()
    args = _build_parser().parse_args()
    source_path = args.source.expanduser().resolve()
    if not source_path.is_file():
        print(f"[FAIL] 源数据库不存在：{source_path}", file=sys.stderr)
        return 1

    DEMO_ROOT.mkdir(parents=True, exist_ok=True)
    run_token = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
    workdir = DEMO_ROOT / f"guide-demo-{run_token}"
    workdir.mkdir(parents=True, exist_ok=False)
    database_path = workdir / "guide-demo.db"
    knowledge_dir = workdir / "knowledge"
    session_id = f"demo-session-{run_token}"
    turn_id = f"demo-turn-{run_token}"
    demo_store: Any = None
    succeeded = False

    try:
        _backup_database(source_path, database_path)
        os.environ["GUIDE_DB_PATH"] = str(database_path)
        os.environ["LOCAL_KNOWLEDGE_DIR"] = str(knowledge_dir)
        if str(BACKEND_ROOT) not in sys.path:
            sys.path.insert(0, str(BACKEND_ROOT))

        from app.services.store import store as imported_store

        demo_store = imported_store
        actual_store_path = Path(str(demo_store.path)).resolve()
        if actual_store_path != database_path.resolve():
            raise RuntimeError(
                f"Store 未指向临时库：{actual_store_path} != {database_path}"
            )

        if args.fast:
            _run_fast(
                demo_store,
                source_path,
                database_path,
                session_id,
                turn_id,
                run_token,
            )
        else:
            _run_full(
                demo_store,
                source_path,
                database_path,
                session_id,
                turn_id,
                run_token,
            )
        succeeded = True
        return 0
    except Exception as exc:
        print(f"[FAIL] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        if demo_store is not None:
            demo_store.close()
        if succeeded and not args.keep:
            _remove_workdir(workdir)
        else:
            print(f"[keep] 临时演示目录：{workdir}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
