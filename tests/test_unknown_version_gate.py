"""切口 10（bytefence-10 / SMP-VER-UNK-10）回归：版本未登记禁升正式记录。

当班口径：**甲路径** —— 未登记版本拒升、拒升可读、正式册零增；
版本闸面 / 正式记录册 / 交割展示面三面必须同时达标。
"""

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.bytefence.codec.frame import (
    TAG_PAYLOAD,
    encode_container,
    split_arbitrary,
)
from backend.bytefence.gates.unknown_version import CANONICAL_SAMPLE_CODE, canonical_probe_bytes
from backend.bytefence.gates.version_gate import REJECT_BUDGET_MS
from backend.bytefence.stream.decode_ingest import one_shot_ingest

SESSION = "DEC-2508A"
PROBE = canonical_probe_bytes()
PROBE_HEX = PROBE.hex()


def _records(client, headers, session=SESSION):
    return client.get(f"/api/fence/records?session_code={session}", headers=headers).json()


def _official_unknown_rows(db_path: str, version: int | None = None, record_id: str | None = None):
    import sqlite3

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        sql = "SELECT id, record_id, container_version FROM official_records WHERE 1=1"
        params: list = []
        if version is not None:
            sql += " AND container_version = ?"
            params.append(version)
        if record_id is not None:
            sql += " AND record_id = ?"
            params.append(record_id)
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def test_registry_and_catalog_carry_smp_ver_unk_10(authed):
    client, headers = authed
    reg = client.get("/api/fence/version-registry", headers=headers).json()
    versions = [r["version"] for r in reg]
    assert versions == [1]  # 权威登记表当前仅 v1

    samples = client.get("/api/fence/samples", headers=headers).json()
    sample = next((s for s in samples if s["sample_code"] == CANONICAL_SAMPLE_CODE), None)
    assert sample is not None
    assert sample["hex_preview"] == PROBE_HEX  # 完整 hex 可直接投喂（未被截断）
    assert "未登记" in sample["badge"]


def test_preview_surface_marks_unknown_version_not_deliverable(authed):
    client, headers = authed
    resp = client.post(
        "/api/fence/decode/preview",
        headers=headers,
        json={"session_code": SESSION, "body": PROBE_HEX, "encoding": "hex"},
    )
    assert resp.status_code == 200
    data = resp.json()
    # 结构解码成功（魔数对），但交割判定必须为否 —— 不得画可交割绿。
    assert data["ok"] is True
    assert data["version"] == 10
    assert data["deliverable"] is False
    assert data["gate_passed"] is False
    assert data["blocked"] is True
    assert data["gate"]["passed"] is False
    assert data["gate"]["registered_versions"] == [1]
    assert "版本未登记" in data["reason"]
    assert "v10" in data["reason"]


def test_oneshot_unknown_version_blocked_and_ledger_zero_growth(authed):
    client, headers = authed
    before = _records(client, headers)
    before_ids = {r["id"] for r in before}
    assert len(before) == 1  # 种子 REC-SEED-01

    resp = client.post(
        "/api/fence/ingest/oneshot",
        headers=headers,
        json={"session_code": SESSION, "body": PROBE_HEX, "encoding": "hex"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is False
    assert data["blocked"] is True
    assert data["gate"] == "version-registry"
    assert data["official_ids"] == []
    assert "版本未登记" in data["reason"]
    assert data["within_budget"] is True

    after = _records(client, headers)
    assert {r["id"] for r in after} == before_ids  # 正式册一行不增
    assert not [r for r in after if r["container_version"] == 10]
    assert not [r for r in after if r["record_id"] == "REC-VER-UNK-10"]

    # 拒升痕迹必须可读地落到隔离草稿台 + 拒收计数
    drafts = client.get(f"/api/fence/isolated?session_code={SESSION}", headers=headers).json()
    assert any("版本未登记" in d["reason"] and "v10" in d["reason"] for d in drafts)
    summary = client.get(f"/api/fence/sessions/{SESSION}/summary", headers=headers).json()
    assert summary["official_count"] == 1
    assert summary["isolated_count"] >= 2  # 种子 1 条 + 本次拒升痕迹


def test_chunk_path_split_unknown_version_also_blocked(authed):
    client, headers = authed
    before_ids = {r["id"] for r in _records(client, headers)}
    stream_id = "smp-unk-10-split"
    parts = split_arbitrary(PROBE, [7, 40])
    last = None
    for part in parts:
        last = client.post(
            "/api/fence/ingest/chunk",
            headers=headers,
            json={
                "session_code": SESSION,
                "stream_id": stream_id,
                "body": part.hex(),
                "encoding": "hex",
            },
        )
        assert last.status_code == 200, last.text
    data = last.json()
    assert data["frames_ok"] == 1
    assert data["promoted_frames"] == 0
    assert data["official_records"] == 0
    assert len(data["gate_blocks"]) == 1
    assert data["gate_blocks"][0]["version"] == 10
    assert "版本未登记" in data["gate_blocks"][0]["reason"]

    after = _records(client, headers)
    assert {r["id"] for r in after} == before_ids
    assert not [r for r in after if r["container_version"] == 10]


def test_gate_endpoint_canonical_probe_is_real_block(authed):
    client, headers = authed
    before = _records(client, headers)
    resp = client.post(
        "/api/fence/gates/unknown-version/block",
        headers=headers,
        json={"session_code": SESSION},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["pending"] is False
    assert data["blocked"] is True
    assert data["promoted"] is False
    assert data["version"] == 10
    assert data["sample_code"] == CANONICAL_SAMPLE_CODE
    assert data["official_ids"] == []
    assert data["latency_ms"] <= REJECT_BUDGET_MS
    after_ids = {r["id"] for r in _records(client, headers)}
    assert after_ids == {r["id"] for r in before}  # 闸端点只拒升，不动正式册


@pytest.mark.parametrize("unknown_version", [2, 9, 42, 255])
def test_gate_blocks_any_unregistered_version_not_hardcoded_10(authed, unknown_version):
    client, headers = authed
    frame = encode_container(
        unknown_version,
        [(TAG_PAYLOAD, b'{"record_id":"REC-OTHER-UNK","title":"x","body":"y"}')],
    )
    resp = client.post(
        "/api/fence/gates/unknown-version/block",
        headers=headers,
        json={"session_code": SESSION, "hex_body": frame.hex()},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["blocked"] is True
    assert data["version"] == unknown_version
    assert f"v{unknown_version}" in data["reason"]

    pv = client.post(
        "/api/fence/decode/preview",
        headers=headers,
        json={"session_code": SESSION, "body": frame.hex(), "encoding": "hex"},
    ).json()
    assert pv["deliverable"] is False


def test_registered_v1_still_promotes_after_gate(authed):
    """闸只拦未登记版本；登记的 v1 合法帧主链路不得被误伤（甲路径不是全禁）。"""
    from backend.bytefence.codec.frame import encode_payload_record

    client, headers = authed
    good = encode_payload_record("REC-V1-OK", "登记版本放行", "v1 已在登记表")
    resp = client.post(
        "/api/fence/ingest/oneshot",
        headers=headers,
        json={"session_code": SESSION, "body": good.hex(), "encoding": "hex"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True, data
    assert data["official_ids"]
    records = _records(client, headers)
    assert any(r["record_id"] == "REC-V1-OK" and r["container_version"] == 1 for r in records)

    pv = client.post(
        "/api/fence/decode/preview",
        headers=headers,
        json={"session_code": SESSION, "body": good.hex(), "encoding": "hex"},
    ).json()
    assert pv["deliverable"] is True
    assert pv["gate"]["passed"] is True


def test_rejection_is_stable_and_repeatable(authed):
    client, headers = authed
    baseline = {r["id"] for r in _records(client, headers)}
    for _ in range(10):
        resp = client.post(
            "/api/fence/ingest/oneshot",
            headers=headers,
            json={"session_code": SESSION, "body": PROBE_HEX, "encoding": "hex"},
        )
        data = resp.json()
        assert data["blocked"] is True
        assert data["official_ids"] == []
    assert {r["id"] for r in _records(client, headers)} == baseline


def test_rejection_latency_under_budget(authed):
    client, headers = authed
    wall_ms = []
    for _ in range(25):
        t0 = time.perf_counter()
        resp = client.post(
            "/api/fence/gates/unknown-version/block",
            headers=headers,
            json={"session_code": SESSION},
        )
        wall_ms.append((time.perf_counter() - t0) * 1000)
        assert resp.status_code == 200
        body = resp.json()
        assert body["within_budget"] is True
        assert body["latency_ms"] <= REJECT_BUDGET_MS
    # 端到端（TestClient + HTTP 栈 + SQLite 落痕）单次拒升也须远低于预算。
    assert max(wall_ms) < REJECT_BUDGET_MS
    assert sorted(wall_ms)[len(wall_ms) // 2] < 50


def test_concurrent_unknown_promotions_all_blocked_zero_official(authed):
    """争用场景：两路（实为多路）同时升未登记版本，不得有任何一路双成/漏闸。"""
    _client, _headers = authed
    db_path = os.environ["BYTEFENCE_DB"]
    n = 16
    barrier = threading.Barrier(n)
    results: list[dict] = []
    errors: list[Exception] = []

    def worker(_i: int) -> None:
        barrier.wait()
        try:
            from backend.bytefence.db import session

            with session() as conn:
                results.append(one_shot_ingest(conn, SESSION, PROBE))
        except Exception as exc:  # noqa: BLE001 - 并发测试需要收集全部异常
            errors.append(exc)

    with ThreadPoolExecutor(max_workers=n) as pool:
        list(pool.map(worker, range(n)))

    assert errors == [], errors
    assert len(results) == n
    assert all(r.get("blocked") is True and r.get("ok") is False for r in results)
    assert all(r.get("official_ids") == [] for r in results)
    smuggled = _official_unknown_rows(db_path, version=10, record_id="REC-VER-UNK-10")
    assert smuggled == []
    assert _official_unknown_rows(db_path, version=10) == []


def test_canonical_probe_works_on_upgraded_db_without_catalog_row(tmp_path, monkeypatch):
    """旧库升级：已有表与会话但样本目录没有 SMP-VER-UNK-10 时，内置探针仍须稳定拒升。"""
    db_file = tmp_path / "upgraded.sqlite"
    monkeypatch.setenv("BYTEFENCE_DB", str(db_file))
    from backend.bytefence.db import connect, init_schema
    from backend.bytefence.gates.version_gate import ensure_version_registry
    from backend.bytefence.gates.unknown_version import block_unknown_version

    conn = connect()
    try:
        init_schema(conn)
        ensure_version_registry(conn)
        conn.execute(
            """
            INSERT INTO decode_sessions (session_code, label, operator_name, opened_at, status)
            VALUES ('DEC-2508A', '旧库会话', '值班员', '2026-01-01T00:00:00Z', 'open')
            """
        )
        conn.commit()
        result = block_unknown_version(conn, SESSION, operator="测试员")
        assert result["blocked"] is True
        assert result["pending"] is False
        assert result["version"] == 10
        assert result["sample_code"] == CANONICAL_SAMPLE_CODE
        assert "版本未登记" in result["reason"]
    finally:
        conn.close()


def test_frontend_gate_assets_served(client):
    assert client.get("/").status_code == 200
    index = client.get("/").text
    assert "/vendor/vue.global.prod.js" in index
    assert client.get("/vendor/vue.global.prod.js").status_code == 200
    preview_js = client.get("/js/decode_preview.js").text
    assert "gate-block" in preview_js and "不可交割" in preview_js
    shell_js = client.get("/js/shell.js").text
    assert "/api/fence/version-registry" in shell_js
    registry_js = client.get("/js/official_registry.js").text
    assert "registryVersions" in registry_js
