from backend.bytefence.cut_registry import MODULES, all_cuts


def test_fifteen_cuts_registered():
    book = all_cuts()
    assert len(book) == 15
    assert [item["cut"] for item in book] == list(range(1, 16))


def test_each_cut_pending(authed):
    client, headers = authed
    for mod in MODULES:
        if mod.CUT_NO == 15:
            response = client.post(mod.PATH, headers=headers, json={})
        elif mod.CUT_NO == 10:
            # 切口 10 已实装（甲路径）：无样本参数时用内置 SMP-VER-UNK-10 探针，
            # 必须返回真实拒升裁决，而不是空桩 pending。
            response = client.post(mod.PATH, headers=headers, json={"session_code": "DEC-2508A"})
            assert response.status_code == 200, mod.PATH
            data = response.json()
            assert data.get("pending") is False
            assert data.get("blocked") is True
            assert data.get("promoted") is False
            assert data.get("wrote") is False
            assert data.get("version") == 10
            assert data.get("sample_code") == "SMP-VER-UNK-10"
            assert "版本未登记" in data.get("reason", "")
            assert data.get("official_ids") == []
            assert data.get("within_budget") is True
            continue
        elif mod.CUT_NO == 14:
            response = client.post(
                mod.PATH,
                headers=headers,
                json={"session_code": "DEC-2508A", "last_block": 2},
            )
        elif mod.CUT_NO in (12, 13):
            response = client.post(
                mod.PATH,
                headers=headers,
                json={"session_code": "DEC-2508A", "stream_id": "cut-test"},
            )
        elif mod.CUT_NO == 2:
            response = client.post(
                mod.PATH,
                headers=headers,
                json={"session_code": "DEC-2508A", "hex_body": "42414430"},
            )
        else:
            response = client.post(
                mod.PATH,
                headers=headers,
                json={"session_code": "DEC-2508A", "hex_body": "424630320100"},
            )
        assert response.status_code == 200, mod.PATH
        data = response.json()
        assert data.get("pending") is True
        assert data.get("wrote") is False