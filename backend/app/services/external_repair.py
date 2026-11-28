"""外委修理领域服务：委外单本身沿用通用骨架，验收/结算必须回到厂商交回报告。

通用动作接口只负责列表上的快速流转；一旦委外单关联了故障上报（即进入委外清单流程），
验收与付费都必须以设备主管从交回报告办理的结果为准，不能在这里绕过核对。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.subcontract import ACCEPTANCE_TABLE, REPORT_TABLE
from app.store import store


class ExternalRepairService(BaseModuleService):
    MODULE = "external_repair"
    ENTITY = "委外单"
    OPERATION_TERM = "验收修理"
    LIST_FIELDS = ["委外设备", "故障描述", "委外厂商", "送修日期", "预计取回", "修理报价", "验收结论", "备注说明"]
    REQUIRED_FIELDS = ["委外设备", "故障描述", "委外厂商"]
    STATUS_ORDER = ["草稿", "待验收", "验收通过", "验收不通过"]
    ACTION_RULES = {"验收修理": "验收通过", "退回重修": "草稿", "结算费用": "待验收"}
    NEGATIVE_ACTIONS = []

    def _linked_fault_ids(self, entry: dict[str, Any]) -> list[int]:
        raw = entry.get("关联故障ids") or []
        ids: list[int] = []
        for value in raw:
            try:
                ids.append(int(value))
            except (TypeError, ValueError):
                continue
        return ids

    def _has_accepted_item(self, fault_ids: list[int]) -> bool:
        if not fault_ids:
            return False
        accepted = [
            row for row in store.rows(ACCEPTANCE_TABLE)
            if int(row.get("故障id", 0)) in fault_ids
        ]
        if accepted:
            return True
        reports = [
            row for row in store.rows(REPORT_TABLE)
            if set(int(x) for x in row.get("关联故障ids", [])) & set(fault_ids)
            and row.get("状态") in ("验收通过", "已结算")
        ]
        return bool(reports)

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        fault_ids = self._linked_fault_ids(entry)
        if fault_ids:
            if action == "验收修理":
                if not self._has_accepted_item(fault_ids):
                    return None, (
                        "该委外单已进入委外清单流程，请从厂商交回报告按清单核对实际故障、"
                        "厂商和可验收件后再办理验收"
                    )
                entry["status"] = "验收通过"
                entry["pending"] = False
                entry["abnormal"] = False
                return entry, f"{self.ENTITY}已验收修理（依据交回报告）"
            if action == "结算费用":
                if entry.get("支付状态") == "已结算":
                    return None, f"{self.ENTITY} {entry_id} 已结算，不能重复付费"
                if entry.get("status") not in ("验收通过", "已结算"):
                    return None, "必须先依据交回报告验收通过，再办理结算费用"
                entry["status"] = "已结算"
                entry["支付状态"] = "已结算"
                entry["pending"] = False
                return entry, f"{self.ENTITY}已结算费用"
        return super().run_action(entry_id, action)
