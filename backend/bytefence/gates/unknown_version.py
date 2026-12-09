"""切口 10：版本未登记禁升正式记录（甲路径，当班选定）。

闸面端点 ``POST /api/fence/gates/unknown-version/block``：

- 只给 ``session_code`` 时，使用内置标准复现样本 ``SMP-VER-UNK-10``
  （魔数 ``BF02`` 正确、版本字节 10 不在版本登记表、TLV 结构合法）；
- 也可经 ``hex_body``/``body`` + ``encoding`` 或 ``sample_code`` 指定样本；
- 过 :mod:`backend.bytefence.gates.version_gate` 登记闸：未登记即拒升，
  不写 ``official_records``，落拒升/隔离痕迹，回包 ``blocked=true`` 与可读拒因。

本模块同时是主链路（投喂/整包/预览）共用的闸政策入口，三处口径一致，
不允许出现「闸面拒、册里升、预览绿」的混用假绿。
"""

from __future__ import annotations

import json
import time

from backend.bytefence.codec.frame import TAG_PAYLOAD, DecodeReject, decode_container, encode_container
from backend.bytefence.gates.version_gate import (
    REJECT_BUDGET_MS,
    _isolate_trace,
    _log_reject,
    enforce_version_gate,
    evaluate_version_gate,
    list_version_registry,
)
from backend.bytefence.lookup import require_sample, require_session

CUT_NO = 10
TITLE = "版本未登记禁升正式记录"
PATH = "/api/fence/gates/unknown-version/block"

CANONICAL_SAMPLE_CODE = "SMP-VER-UNK-10"
CANONICAL_UNREGISTERED_VERSION = 10


def canonical_probe_bytes() -> bytes:
    """SMP-VER-UNK-10：BF02 + 版本 10（未登记）+ 合法 JSON 载荷。"""
    payload = {
        "record_id": "REC-VER-UNK-10",
        "title": "未登记版本探针",
        "body": "SMP-VER-UNK-10 魔数正确但版本号未登记",
    }
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return encode_container(CANONICAL_UNREGISTERED_VERSION, [(TAG_PAYLOAD, text)])


def _resolve_bytes(conn, *, hex_body: str, body: str, encoding: str, sample_code: str) -> tuple[bytes, str]:
    """按 显式字节 > 样本目录 > 内置标准探针 的顺序解析待闸样本。"""
    raw_text = (hex_body or body or "").strip()
    if raw_text:
        from backend.bytefence.codec.frame import body_from_text

        return body_from_text(raw_text, encoding or "hex"), sample_code or CANONICAL_SAMPLE_CODE
    code = (sample_code or CANONICAL_SAMPLE_CODE).strip()
    if code == CANONICAL_SAMPLE_CODE:
        # 内置权威复现探针：不依赖样本目录是否已灌该行（旧库升级后闸面仍可稳定复现）。
        return canonical_probe_bytes(), code
    sample = require_sample(conn, code)
    preview = (sample.get("hex_preview") or "").replace(" ", "").replace("\n", "")
    if preview:
        return bytes.fromhex(preview), code
    raise ValueError(f"样本 {code} 没有可用字节")


def block_unknown_version(
    conn,
    session_code: str,
    *,
    operator: str,
    hex_body: str = "",
    body: str = "",
    encoding: str = "hex",
    sample_code: str = "",
    stream_id: str = "unknown-version-gate",
) -> dict:
    """执行切口 10 闸面判定并返回统一可读回包。"""
    require_session(conn, session_code)

    started = time.perf_counter()
    raw, resolved_code = _resolve_bytes(
        conn,
        hex_body=hex_body,
        body=body,
        encoding=encoding,
        sample_code=sample_code,
    )
    registry = list_version_registry(conn)
    registered = [int(r["version"]) for r in registry]

    parsed = decode_container(raw)
    if isinstance(parsed, DecodeReject):
        # 结构本身不合法：走既有畸形拒写口径，同样不得升册。
        _log_reject(conn, session_code, stream_id, parsed.reason, parsed.byte_len)
        isolated_id = _isolate_trace(conn, session_code, parsed.reason, raw, len(raw))
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        return {
            "pending": False,
            "cut": CUT_NO,
            "title": TITLE,
            "detail": f"结构拒解：{parsed.reason}，不得升正式记录",
            "wrote": False,
            "blocked": True,
            "promoted": False,
            "sample_code": resolved_code,
            "version": None,
            "reason": parsed.reason,
            "registered_versions": registered,
            "official_ids": [],
            "isolated_id": isolated_id,
            "latency_ms": round(elapsed_ms, 3),
            "budget_ms": REJECT_BUDGET_MS,
            "within_budget": elapsed_ms <= REJECT_BUDGET_MS,
            "observation": {"session_code": session_code, "operator": operator, "sample_code": resolved_code},
        }

    block = enforce_version_gate(
        conn,
        session_code,
        stream_id,
        version=parsed.version,
        raw=raw,
        byte_len=parsed.raw_len,
    )
    elapsed_ms = (time.perf_counter() - started) * 1000.0

    if block is None:
        # 版本已登记：闸面放行（本端点只做判定，不代主链路写册；写册仍由投喂/整包链路负责）。
        decision = evaluate_version_gate(conn, parsed.version)
        return {
            "pending": False,
            "cut": CUT_NO,
            "title": TITLE,
            "detail": f"版本 v{parsed.version} 已登记，闸面放行，可经投喂/整包链路升册",
            "wrote": False,
            "blocked": False,
            "promoted": False,
            "sample_code": resolved_code,
            "version": parsed.version,
            "reason": None,
            "registered_versions": registered,
            "gate": decision,
            "official_ids": [],
            "isolated_id": None,
            "latency_ms": round(elapsed_ms, 3),
            "budget_ms": REJECT_BUDGET_MS,
            "within_budget": elapsed_ms <= REJECT_BUDGET_MS,
            "observation": {"session_code": session_code, "operator": operator, "sample_code": resolved_code},
        }

    return {
        "pending": False,
        "cut": CUT_NO,
        "title": TITLE,
        "detail": block["reason"],
        "wrote": False,
        "blocked": True,
        "promoted": False,
        "sample_code": resolved_code,
        "version": parsed.version,
        "reason": block["reason"],
        "code": block["code"],
        "registered_versions": registered,
        "gate": {
            "passed": False,
            "latency_ms": block["latency_ms"],
            "budget_ms": block["budget_ms"],
            "within_budget": block["within_budget"],
        },
        "official_ids": [],
        "isolated_id": block["isolated_id"],
        "latency_ms": round(elapsed_ms, 3),
        "budget_ms": REJECT_BUDGET_MS,
        "within_budget": elapsed_ms <= REJECT_BUDGET_MS,
        "observation": {"session_code": session_code, "operator": operator, "sample_code": resolved_code},
    }
