"""切口 10 核心：BF02 版本登记表与「版本未登记禁升正式记录」闸。

口径（当班选定，不许改口）：**甲路径 —— 未登记版本一律拒升正式记录**。

- 魔数 ``BF02`` 正确只证明容器格式可解析，不等于版本获准升册；
- 版本号必须在 ``version_registry`` 登记表内；
- 未登记版本：不写 ``official_records``，写 ``ingest_rejects`` 与
  ``isolated_drafts`` 拒升痕迹，回包携带可读拒因与闸判定；
- 拒升判定本身有延迟预算（``REJECT_BUDGET_MS``），每次判定回带实测耗时。

乙路径（未登记意图先进隔离草稿、登记后一次补升）不在本刀口径内，不得混用。
"""

from __future__ import annotations

import time
from typing import Any

from backend.bytefence.clock import now_text

#: 拒升判定延迟预算（毫秒）。本地 HTTP + SQLite 闸判定通常为个位数毫秒。
REJECT_BUDGET_MS = 200.0

#: 稳定拒因键（用于词汇表与隔离台分组）。
UNREGISTERED_REASON_KEY = "版本未登记"

#: 冷灌登记表的权威种子：当前仅 BF02 v1 完成登记（全部合法夹具/种子正式记录均为 v1）。
REGISTERED_VERSION_SEED: tuple[tuple[int, str, str], ...] = (
    (1, "BF02 v1", "现行登记版本：BF02 单字节版本号 1，TLV 树与 JSON 载荷"),
)


def ensure_version_registry(conn) -> list[int]:
    """幂等确保版本登记表存在并含权威登记版本，返回已登记版本号列表。"""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS version_registry (
          version INTEGER PRIMARY KEY,
          label TEXT NOT NULL,
          note TEXT NOT NULL DEFAULT '',
          registered_at TEXT NOT NULL
        );
        """
    )
    for version, label, note in REGISTERED_VERSION_SEED:
        conn.execute(
            """
            INSERT OR IGNORE INTO version_registry (version, label, note, registered_at)
            VALUES (?, ?, ?, ?)
            """,
            (version, label, note, now_text()),
        )
    rows = conn.execute("SELECT version FROM version_registry ORDER BY version").fetchall()
    return [int(r["version"]) for r in rows]


def list_version_registry(conn) -> list[dict[str, Any]]:
    ensure_version_registry(conn)
    rows = conn.execute(
        "SELECT version, label, note, registered_at FROM version_registry ORDER BY version"
    ).fetchall()
    return [dict(r) for r in rows]


def registered_versions(conn) -> list[int]:
    return [int(r["version"]) for r in conn.execute("SELECT version FROM version_registry ORDER BY version").fetchall()]


def readable_reject_reason(version: int, registered: list[int]) -> str:
    registered_text = "、".join(f"v{v}" for v in registered) if registered else "（登记表为空）"
    return (
        f"版本未登记：BF02 v{version} 魔数正确但不在版本登记表"
        f"（已登记：{registered_text}），拒绝升入正式记录"
    )


def evaluate_version_gate(conn, version: int) -> dict[str, Any]:
    """对单个容器版本做登记闸判定。纯读，不写任何业务表。"""
    started = time.perf_counter()
    registered = registered_versions(conn)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    passed = int(version) in registered
    decision: dict[str, Any] = {
        "passed": passed,
        "gate": "version-registry",
        "version": int(version),
        "registered_versions": registered,
        "reason": None if passed else readable_reject_reason(int(version), registered),
        "latency_ms": round(elapsed_ms, 3),
        "budget_ms": REJECT_BUDGET_MS,
        "within_budget": elapsed_ms <= REJECT_BUDGET_MS,
    }
    return decision


def _log_reject(conn, session_code: str, stream_id: str, reason: str, byte_len: int) -> None:
    conn.execute(
        """
        INSERT INTO ingest_rejects (session_code, stream_id, reason, rejected_at, byte_len)
        VALUES (?, ?, ?, ?, ?)
        """,
        (session_code, stream_id, reason, now_text(), int(byte_len)),
    )


def _isolate_trace(conn, session_code: str, reason: str, raw: bytes, byte_len: int) -> int:
    preview = bytes(raw[:120]).hex()
    conn.execute(
        """
        INSERT INTO isolated_drafts (session_code, reason, hex_preview, isolated_at, byte_len)
        VALUES (?, ?, ?, ?, ?)
        """,
        (session_code, reason, preview, now_text(), int(byte_len)),
    )
    return int(conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"])


def enforce_version_gate(
    conn,
    session_code: str,
    stream_id: str,
    *,
    version: int,
    raw: bytes,
    byte_len: int | None = None,
) -> dict[str, Any] | None:
    """升册前强制过闸。

    已登记返回 ``None``（调用方照常写正式册）；未登记则落拒升痕迹并返回阻断描述，
    调用方必须据此跳过 ``official_records`` 写入。
    """
    decision = evaluate_version_gate(conn, version)
    if decision["passed"]:
        return None
    reason = decision["reason"] or readable_reject_reason(int(version), decision["registered_versions"])
    length = int(byte_len if byte_len is not None else len(raw))
    _log_reject(conn, session_code, stream_id or "default", reason, length)
    isolated_id = _isolate_trace(conn, session_code, reason, raw, length)
    return {
        "blocked": True,
        "gate": "version-registry",
        "code": UNREGISTERED_REASON_KEY,
        "version": int(version),
        "reason": reason,
        "registered_versions": decision["registered_versions"],
        "isolated_id": isolated_id,
        "reject_logged": True,
        "latency_ms": decision["latency_ms"],
        "budget_ms": decision["budget_ms"],
        "within_budget": decision["within_budget"],
    }
