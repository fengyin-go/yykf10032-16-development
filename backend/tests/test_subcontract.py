"""委外清单、交回报告与验收付费的场景测试。"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.seed import SEED_ROWS as _ORIGINAL_SEED
from app.store import store
from app.services import subcontract


def _reset_store():
    store._tables = {
        name: [dict(row) for row in rows] for name, rows in _ORIGINAL_SEED.items()
    }


def _confirm_fault(fault_id: int) -> None:
    """把示例故障置为已确认（设备主管确认故障）。"""
    fault = store.find("fault_report", fault_id)
    assert fault is not None
    fault["status"] = "已确认"
    fault["pending"] = False


@pytest.fixture(autouse=True)
def fresh_store():
    _reset_store()
    yield


def test_authorize_only_confirmed_faults_and_export_only_approved():
    """两台设备一张同意委外、一张待确认：清单和下载文件只含前者。"""
    _confirm_fault(3)
    # 故障 2 保持「待确认」
    entry, message = subcontract.authorize(vendor="甲厂", fault_ids=[3, 2])
    assert entry is not None, message
    assert entry["关联故障ids"] == [3]
    assert "待确认" in message

    rows, message = subcontract.export_rows(entry["清单号"], "甲厂")
    assert rows is not None, message
    assert len(rows) == 1
    assert rows[0]["设备编号"] == "EQUI-0003"
    assert all(row["设备编号"] != "EQUI-0002" for row in rows)


def test_pending_fault_is_not_exported_even_after_authorization_status_change():
    """授权后设备又退回待确认，任何厂商下载文件都不应包含它。"""
    _confirm_fault(3)
    entry, _ = subcontract.authorize(vendor="甲厂", fault_ids=[3])
    fault = store.find("fault_report", 3)
    fault["status"] = "待确认"

    rows, message = subcontract.export_rows(entry["清单号"], "甲厂")
    assert rows is not None, message
    assert rows == []


def test_wrong_vendor_cannot_download_or_submit_report():
    _confirm_fault(3)
    entry, _ = subcontract.authorize(vendor="甲厂", fault_ids=[3])
    list_no = entry["清单号"]

    rows, message = subcontract.export_rows(list_no, "乙厂")
    assert rows is None
    assert "无权" in message

    report, message = subcontract.submit_report({
        "list_no": list_no, "vendor": "乙厂", "fault_ids": [3],
    })
    assert report is None
    assert "越权提交" in message

    # 越权提交被拒绝后，正确厂商的报告仍能正常登记与验收。
    report, message = subcontract.submit_report({
        "list_no": list_no, "vendor": "甲厂", "fault_ids": [3],
    })
    assert report is not None, message
    accepted, message = subcontract.accept_report(report["报告号"])
    assert accepted is not None, message
    assert accepted["状态"] == "验收通过"


def test_report_rejects_fault_not_in_list():
    _confirm_fault(3)
    _confirm_fault(7)
    entry, _ = subcontract.authorize(vendor="甲厂", fault_ids=[3])
    report, message = subcontract.submit_report({
        "list_no": entry["清单号"], "vendor": "甲厂", "fault_ids": [3, 7],
    })
    assert report is None
    assert "不在清单" in message


def test_report_items_must_be_authorized():
    _confirm_fault(3)
    entry, _ = subcontract.authorize(
        vendor="甲厂", fault_ids=[3],
        repair_items={"3": [{"编号": "YS-A", "名称": "更换刀架轴承"}]},
    )
    report, message = subcontract.submit_report({
        "list_no": entry["清单号"], "vendor": "甲厂", "fault_ids": [3],
        "items": {"3": ["更换刀架轴承"]},
    })
    assert report is not None, message
    assert report["可验收件"][0]["名称"] == "更换刀架轴承"

    report, message = subcontract.submit_report({
        "list_no": entry["清单号"], "vendor": "甲厂", "fault_ids": [3],
        "items": {"3": ["更换整台设备"]},
    })
    assert report is None
    assert "不在清单授权范围内" in message


def test_reassign_while_report_in_transit_keeps_it_queryable_but_unacceptable():
    """调度刚导出给甲厂，改派乙厂时甲厂报告已在途：能查到原清单及授权情况。"""
    _confirm_fault(3)
    list_a, _ = subcontract.authorize(vendor="甲厂", fault_ids=[3])
    rows, _ = subcontract.export_rows(list_a["清单号"], "甲厂")
    assert rows is not None and len(rows) == 1

    report_a, message = subcontract.submit_report({
        "list_no": list_a["清单号"], "vendor": "甲厂", "fault_ids": [3],
    })
    assert report_a is not None, message
    assert report_a["状态"] == subcontract.REPORT_PENDING

    list_b, message = subcontract.reassign(list_a["清单号"], vendor="乙厂")
    assert list_b is not None, message
    assert list_a["状态"] == "已改派"

    # 甲厂的在途报告仍可查询，原清单所列故障与授权情况一目了然。
    detail = subcontract.report_detail(report_a["报告号"])
    assert detail is not None
    assert detail["清单"]["清单号"] == list_a["清单号"]
    assert [auth["故障id"] for auth in detail["授权情况"]] == [3]
    assert detail["可办理验收"] is False
    assert any("已改派" in reason for reason in detail["不可验收原因"])

    accepted, message = subcontract.accept_report(report_a["报告号"])
    assert accepted is None
    assert "已改派" in message

    # 乙厂正确提交报告后可以照常验收。
    report_b, message = subcontract.submit_report({
        "list_no": list_b["清单号"], "vendor": "乙厂", "fault_ids": [3],
    })
    assert report_b is not None, message
    accepted, message = subcontract.accept_report(report_b["报告号"])
    assert accepted is not None, message
    assert accepted["状态"] == "验收通过"


def test_external_repair_detail_lists_both_vendor_reports_and_eligibility():
    _confirm_fault(3)
    list_a, _ = subcontract.authorize(vendor="甲厂", fault_ids=[3])
    report_a, _ = subcontract.submit_report({
        "list_no": list_a["清单号"], "vendor": "甲厂", "fault_ids": [3],
    })
    list_b, _ = subcontract.reassign(list_a["清单号"], vendor="乙厂")
    report_b, _ = subcontract.submit_report({
        "list_no": list_b["清单号"], "vendor": "乙厂", "fault_ids": [3],
    })

    repair_id = list_b["关联委外单ids"][0]
    detail = subcontract.external_repair_detail(repair_id)
    assert detail is not None
    numbers = {item["报告"]["报告号"] for item in detail["交回报告"]}
    assert {report_a["报告号"], report_b["报告号"]} <= numbers
    assert detail["可验收报告"] == [report_b["报告号"]]
    statuses = {item["报告"]["报告号"]: item["可办理验收"] for item in detail["交回报告"]}
    assert statuses[report_a["报告号"]] is False
    assert statuses[report_b["报告号"]] is True


def test_same_repair_item_cannot_be_accepted_twice():
    _confirm_fault(3)
    entry, _ = subcontract.authorize(
        vendor="甲厂", fault_ids=[3],
        repair_items={"3": [{"编号": "YS-A", "名称": "更换刀架轴承"}]},
    )
    first, _ = subcontract.submit_report({
        "list_no": entry["清单号"], "vendor": "甲厂", "fault_ids": [3],
    })
    accepted, message = subcontract.accept_report(first["报告号"])
    assert accepted is not None, message

    # 同清单再交一份报告，同一项修理不能重复验收。
    second, message = subcontract.submit_report({
        "list_no": entry["清单号"], "vendor": "甲厂", "fault_ids": [3],
    })
    assert second is not None, message
    duplicate, message = subcontract.accept_report(second["报告号"])
    assert duplicate is None
    assert "重复验收" in message or "全部验收" in message


def test_partial_acceptance_can_continue_from_same_report():
    """同一报告的多项可验收件可分次办理，未验收部分仍可继续。"""
    _confirm_fault(3)
    entry, _ = subcontract.authorize(
        vendor="甲厂", fault_ids=[3],
        repair_items={"3": [
            {"编号": "YS-A", "名称": "更换刀架轴承"},
            {"编号": "YS-B", "名称": "更换锁紧装置"},
        ]},
    )
    report, message = subcontract.submit_report({
        "list_no": entry["清单号"], "vendor": "甲厂", "fault_ids": [3],
    })
    assert report is not None, message
    first, message = subcontract.accept_report(report["报告号"], items={"3": ["更换刀架轴承"]})
    assert first is not None, message
    assert first["状态"] == "部分验收"
    assert entry["状态"] == "已授权"

    second, message = subcontract.accept_report(report["报告号"], items={"3": ["更换锁紧装置"]})
    assert second is not None, message
    assert second["状态"] == "验收通过"
    assert entry["状态"] == "已验收"


def test_quick_action_on_external_repair_cannot_bypass_report_acceptance():
    """进入委外清单流程的委外单不能用通用按钮绕过报告验收。"""
    from app.services import service_for
    _confirm_fault(3)
    entry, _ = subcontract.authorize(vendor="甲厂", fault_ids=[3])
    repair_id = entry["关联委外单ids"][0]
    svc = service_for("external_repair")
    updated, message = svc.run_action(repair_id, "验收修理")
    assert updated is None
    assert "交回报告" in message

    report, _ = subcontract.submit_report({
        "list_no": entry["清单号"], "vendor": "甲厂", "fault_ids": [3],
    })
    accepted, _ = subcontract.accept_report(report["报告号"])
    assert accepted is not None
    updated, message = svc.run_action(repair_id, "验收修理")
    assert updated is not None
    assert updated["status"] == "验收通过"
    updated, message = svc.run_action(repair_id, "结算费用")
    assert updated is not None
    assert updated["支付状态"] == "已结算"
    again, message = svc.run_action(repair_id, "结算费用")
    assert again is None
    assert "重复付费" in message


def test_accept_then_settle_updates_external_repair():
    _confirm_fault(3)
    entry, _ = subcontract.authorize(
        vendor="甲厂", fault_ids=[3],
        repair_items={"3": [{"编号": "YS-A", "名称": "更换刀架轴承"}]},
    )
    report, _ = subcontract.submit_report({
        "list_no": entry["清单号"], "vendor": "甲厂", "fault_ids": [3],
        "items": {"3": ["更换刀架轴承"]}, "conclusion": "测试正常", "cost": 900,
    })
    accepted, message = subcontract.accept_report(report["报告号"], items={"3": ["更换刀架轴承"]})
    assert accepted is not None, message
    settled, message = subcontract.settle_report(report["报告号"])
    assert settled is not None, message
    assert settled["状态"] == "已结算"

    repair = store.find("external_repair", entry["关联委外单ids"][0])
    assert repair["status"] == "已结算"
    assert repair["支付状态"] == "已结算"
    assert str(repair["修理报价"]) == "900"


def test_two_devices_one_confirmed_one_pending_only_first_exported():
    """对两台设备一张同意委外、一张待确认：只导出前者，再趁甲厂报告在途时改派乙厂。"""
    _confirm_fault(3)
    entry_a, message = subcontract.authorize(vendor="甲厂", fault_ids=[3, 2])
    assert entry_a is not None, message
    rows, message = subcontract.export_rows(entry_a["清单号"], "甲厂")
    assert rows is not None, message
    assert [row["设备编号"] for row in rows] == ["EQUI-0003"]

    report_a, _ = subcontract.submit_report({
        "list_no": entry_a["清单号"], "vendor": "甲厂", "fault_ids": [3],
    })
    entry_b, message = subcontract.reassign(entry_a["清单号"], vendor="乙厂")
    assert entry_b is not None, message

    detail = subcontract.external_repair_detail(entry_b["关联委外单ids"][0])
    numbers = {item["报告"]["报告号"]: item["可办理验收"] for item in detail["交回报告"]}
    assert numbers[report_a["报告号"]] is False
    assert detail["可验收报告"] == []

    report_b, message = subcontract.submit_report({
        "list_no": entry_b["清单号"], "vendor": "乙厂", "fault_ids": [3],
    })
    assert report_b is not None, message
    accepted, message = subcontract.accept_report(report_b["报告号"])
    assert accepted is not None, message


def test_bad_vendor_submission_does_not_block_correct_vendor():
    """用错误厂商身份提交原清单号，拒绝后另一厂正确的报告仍可照常办理。"""
    _confirm_fault(3)
    entry_a, _ = subcontract.authorize(vendor="甲厂", fault_ids=[3])
    report_a, _ = subcontract.submit_report({
        "list_no": entry_a["清单号"], "vendor": "甲厂", "fault_ids": [3],
    })
    entry_b, _ = subcontract.reassign(entry_a["清单号"], vendor="乙厂")

    wrong, message = subcontract.submit_report({
        "list_no": entry_a["清单号"], "vendor": "乙厂", "fault_ids": [3],
    })
    assert wrong is None
    assert "越权提交" in message

    report_b, message = subcontract.submit_report({
        "list_no": entry_b["清单号"], "vendor": "乙厂", "fault_ids": [3],
    })
    assert report_b is not None, message
    accepted, message = subcontract.accept_report(report_b["报告号"])
    assert accepted is not None, message


def test_item_reported_by_code_and_name_cannot_be_accepted_twice():
    """同一可验收件一份报告写编号、另一份写名称，也必须识别为同一项。"""
    _confirm_fault(3)
    entry, _ = subcontract.authorize(
        vendor="甲厂", fault_ids=[3],
        repair_items={"3": [{"编号": "YS-A", "名称": "更换刀架轴承"}]},
    )
    first, _ = subcontract.submit_report({
        "list_no": entry["清单号"], "vendor": "甲厂", "fault_ids": [3],
        "items": {"3": ["YS-A"]},
    })
    accepted, message = subcontract.accept_report(first["报告号"])
    assert accepted is not None, message

    second, message = subcontract.submit_report({
        "list_no": entry["清单号"], "vendor": "甲厂", "fault_ids": [3],
        "items": {"3": ["更换刀架轴承"]},
    })
    assert second is not None, message
    assert second["可验收件"][0]["编号"] == "YS-A"
    duplicate, message = subcontract.accept_report(second["报告号"])
    assert duplicate is None
