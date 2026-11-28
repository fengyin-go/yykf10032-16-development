"""委外清单与交回报告领域服务。

业务链路：
1. 设备主管按「已确认」故障授权厂商，生成一张委外清单（清单号唯一）。
2. 厂商凭清单号下载清单；文件只含生成时批准、且当前仍为「已确认」的故障。
3. 厂商交回报告时必须声明清单号和自己的厂商身份；清单号不属于该厂商一律拒绝。
4. 同一故障可以改派第二家厂商；原清单标记「已改派」，原交回报告仍在途、可查询，
   但不再具备验收资格。
5. 设备主管从交回报告办理验收，按清单核对故障、厂商和可验收件；验收后可直接结算。
6. 每项可验收件写入验收台账，同一故障的同一项修理不能由第二份报告重复验收。
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta
from typing import Any, Iterable

from app.store import store


LIST_TABLE = "_subcontract_lists"
AUTH_TABLE = "_subcontract_authorizations"
REPORT_TABLE = "_subcontract_reports"
ACCEPTANCE_TABLE = "_subcontract_acceptances"

ACTIVE_LIST_STATUSES = ("已授权", "已导出")
REPORT_PENDING = "在途"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _int_id(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


# ---------------------------------------------------------------------------
# 可验收件：报告里既可传字符串，也可传带 fault_id 的结构
# ---------------------------------------------------------------------------

def _normalise_item(raw: Any) -> dict[str, str] | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        name = raw.strip()
        return {"编号": name, "名称": name} if name else None
    if isinstance(raw, dict):
        name = str(
            raw.get("名称") or raw.get("name") or raw.get("可验收件")
            or raw.get("item") or raw.get("编号") or raw.get("code") or ""
        ).strip()
        code = str(
            raw.get("编号") or raw.get("code") or raw.get("key")
            or raw.get("name") or name or ""
        ).strip()
        if not name and not code:
            return None
        return {"编号": code or name, "名称": name or code}
    name = str(raw).strip()
    return {"编号": name, "名称": name} if name else None


def _default_items(fault: dict[str, Any]) -> list[dict[str, str]]:
    name = f"{fault.get('故障设备', '')}：{fault.get('故障现象', '')}修复"
    return [{"编号": f"REP-F{fault.get('id')}-01", "名称": name}]


def _normalise_provided_items(raw: Any) -> dict[int, list[dict[str, str]]] | None:
    """把 repair_items 归一化成 {故障id: [可验收件]}。

    支持三种写法：
    - {"3": ["更换刀架轴承"]}
    - [{"fault_id": 3, "名称": "更换刀架轴承"}]
    - [{"3": ["..."]}]（少见，容错处理）
    """
    if raw is None:
        return None
    result: dict[int, list[dict[str, str]]] = {}
    if isinstance(raw, dict):
        for key, values in raw.items():
            fid = _int_id(key)
            if fid is None:
                continue
            if isinstance(values, (str, dict)):
                values = [values]
            items = [item for item in (_normalise_item(v) for v in values or []) if item]
            if items:
                result[fid] = items
        return result
    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, dict) and any(
                key in entry for key in ("fault_id", "故障id", "故障ID", "故障单号")
            ):
                fid = _int_id(
                    entry.get("fault_id") or entry.get("故障id")
                    or entry.get("故障ID") or entry.get("故障单号")
                )
                item = _normalise_item(entry)
                if fid is not None and item:
                    result.setdefault(fid, []).append(item)
                continue
            item = _normalise_item(entry)
            if item:
                result.setdefault(-1, []).append(item)
        return result
    return None


def _fault_ids_from(raw: Any) -> list[int]:
    ids: list[int] = []
    if raw is None:
        return ids
    if not isinstance(raw, list):
        raw = [raw]
    for entry in raw:
        if isinstance(entry, dict):
            candidate = (
                entry.get("fault_id") or entry.get("故障id")
                or entry.get("故障ID") or entry.get("id")
            )
        else:
            candidate = entry
        fid = _int_id(candidate)
        if fid is not None and fid not in ids:
            ids.append(fid)
    return ids


def _item_key(item: dict[str, Any]) -> str:
    return str(item.get("编号") or item.get("名称") or "").strip()


def _item_name(item: dict[str, Any]) -> str:
    return str(item.get("名称") or item.get("编号") or "").strip()


# ---------------------------------------------------------------------------
# 清单与授权
# ---------------------------------------------------------------------------

def _next_list_no() -> str:
    rows = store.rows(LIST_TABLE)
    return f"WX-{datetime.now().year}-{_next_id(rows):04d}"


def _next_report_no() -> str:
    rows = store.rows(REPORT_TABLE)
    return f"HB-{datetime.now().year}-{_next_id(rows):04d}"


def _active_auth_for_fault(fault_id: int) -> dict[str, Any] | None:
    for row in reversed(store.rows(AUTH_TABLE)):
        if int(row.get("故障id", 0)) == fault_id and row.get("状态") == "已授权":
            return row
    return None


def _list_for_no(list_no: str) -> dict[str, Any] | None:
    for row in store.rows(LIST_TABLE):
        if str(row.get("清单号")) == list_no:
            return row
    return None


def _report_for_no(report_no: str) -> dict[str, Any] | None:
    for row in store.rows(REPORT_TABLE):
        if str(row.get("报告号")) == report_no:
            return row
    return None


def _fault_row(fault_id: int) -> dict[str, Any] | None:
    return store.find("fault_report", fault_id)


def _ensure_external_repair(
    fault: dict[str, Any], vendor: str, list_no: str, repair_id: int | None = None,
) -> dict[str, Any]:
    """为故障找到（或创建）外委修理详情页使用的委外单。"""
    rows = store.rows("external_repair")
    fault_id = int(fault.get("id", 0))
    target: dict[str, Any] | None = None
    if repair_id is not None:
        target = store.find("external_repair", int(repair_id))
    if target is None:
        for row in rows:
            if fault_id in [int(x) for x in row.get("关联故障ids", []) if _int_id(x) is not None]:
                target = row
    if target is None:
        device = str(fault.get("故障设备", ""))
        matches = [row for row in rows if str(row.get("委外设备")) == device]
        if matches:
            target = matches[-1]
    if target is None:
        target = {
            "id": _next_id(rows),
            "status": "待验收",
            "pending": True,
            "abnormal": False,
            "委外设备": str(fault.get("故障设备", "")),
            "故障描述": str(fault.get("故障现象", "")),
            "委外厂商": vendor,
            "送修日期": _today(),
            "预计取回": (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d"),
            "修理报价": "",
            "验收结论": "",
            "备注说明": f"由故障上报 {fault_id} 授权委外自动生成",
            "关联故障ids": [],
        }
        rows.append(target)
    linked = [int(x) for x in target.get("关联故障ids", []) if _int_id(x) is not None]
    if not linked:
        # 详情页打开的是尚未关联故障的委外单时，以本次授权的故障校准设备和故障描述。
        target["委外设备"] = str(fault.get("故障设备", ""))
        target["故障描述"] = str(fault.get("故障现象", ""))
    if fault_id not in linked:
        linked.append(fault_id)
    target["关联故障ids"] = linked
    target["委外厂商"] = vendor
    target["关联清单号"] = list_no
    target["status"] = "待验收"
    target["pending"] = True
    target["abnormal"] = False
    target["验收结论"] = ""
    target["验收报告号"] = ""
    if not target.get("故障描述"):
        target["故障描述"] = str(fault.get("故障现象", ""))
    return target


def authorize(
    *,
    vendor: str,
    fault_ids: Iterable[int],
    operator: str = "设备主管",
    external_repair_id: int | None = None,
    repair_items: Any = None,
) -> tuple[dict[str, Any] | None, str]:
    """按已确认故障授权厂商并生成委外清单。"""
    vendor = (vendor or "").strip()
    if not vendor:
        return None, "必须指定授权厂商"
    requested = [fid for fid in (_int_id(x) for x in fault_ids or []) if fid is not None]
    if not requested:
        return None, "必须选择至少一条已确认故障"

    eligible: list[dict[str, Any]] = []
    skipped: list[str] = []
    for fid in requested:
        fault = _fault_row(fid)
        if fault is None:
            skipped.append(f"故障 {fid} 不存在")
            continue
        if str(fault.get("status")) != "已确认":
            skipped.append(
                f"故障 {fid}（{fault.get('故障设备', '')}）当前状态为「{fault.get('status')}」，"
                "只有已确认故障才能授权委外"
            )
            continue
        active = _active_auth_for_fault(fid)
        if active is not None and active.get("厂商") == vendor:
            skipped.append(f"故障 {fid} 已授权给厂商「{vendor}」，请从原清单继续办理")
            continue
        if active is not None and active.get("状态") == "已验收":
            skipped.append(f"故障 {fid} 已验收，不能再次授权")
            continue
        accepted = any(
            int(item.get("故障id", 0)) == fid for item in store.rows(ACCEPTANCE_TABLE)
        )
        if accepted:
            skipped.append(f"故障 {fid} 已有验收记录，不能再次授权")
            continue
        eligible.append(fault)

    if not eligible:
        return None, "没有可授权的已确认故障；" + "；".join(skipped)

    list_no = _next_list_no()
    provided = _normalise_provided_items(repair_items) or {}
    supplied_flat = provided.pop(-1, [])

    # 新授权会顶替同一故障上尚未验收的旧授权：旧清单改派，旧报告仍可查询但在途不可验收。
    superseded_lists: list[str] = []
    for fault in eligible:
        fault_id = int(fault["id"])
        old = _active_auth_for_fault(fault_id)
        if old is not None:
            old["状态"] = "已改派"
            old["改派时间"] = _now()
            old_list = _list_for_no(str(old.get("清单号", "")))
            if old_list is not None and old_list.get("状态") not in ("已验收",):
                old_list["状态"] = "已改派"
                old_list["改派时间"] = _now()
                superseded_lists.append(str(old.get("清单号")))
            for report in store.rows(REPORT_TABLE):
                if report.get("清单号") == old.get("清单号") and report.get("状态") == REPORT_PENDING:
                    report["末次改派时间"] = _now()

    details: list[dict[str, Any]] = []
    auth_rows: list[dict[str, Any]] = []
    repair_ids: list[int] = []
    for fault in eligible:
        fault_id = int(fault["id"])
        items = provided.get(fault_id) or supplied_flat or _default_items(fault)
        repair_content = f"{fault.get('故障设备', '')}：{fault.get('故障现象', '')}"
        details.append({
            "故障id": fault_id,
            "故障设备": str(fault.get("故障设备", "")),
            "故障现象": str(fault.get("故障现象", "")),
            "故障等级": str(fault.get("故障等级", "")),
            "影响范围": str(fault.get("影响范围", "")),
            "紧急程度": str(fault.get("紧急程度", "")),
            "维修内容": repair_content,
            "可验收件": [dict(item) for item in items],
        })
        repair = _ensure_external_repair(
            fault, vendor, list_no,
            external_repair_id if len(eligible) == 1 else None,
        )
        if int(repair.get("id", 0)) not in repair_ids:
            repair_ids.append(int(repair.get("id", 0)))
        auth_rows.append({
            "id": _next_id(store.rows(AUTH_TABLE)),
            "故障id": fault_id,
            "故障设备": str(fault.get("故障设备", "")),
            "清单号": list_no,
            "厂商": vendor,
            "授权人": operator,
            "授权时间": _now(),
            "状态": "已授权",
            "委外单id": int(repair.get("id", 0)),
            "可验收件": [dict(item) for item in items],
        })

    store.rows(AUTH_TABLE).extend(auth_rows)
    entry = {
        "id": _next_id(store.rows(LIST_TABLE)),
        "清单号": list_no,
        "厂商": vendor,
        "授权人": operator,
        "授权时间": _now(),
        "状态": "已授权",
        "关联故障ids": [int(fault["id"]) for fault in eligible],
        "故障明细": details,
        "关联委外单ids": repair_ids,
        "备注说明": "仅包含授权时已确认、且当前仍批准的故障",
    }
    store.rows(LIST_TABLE).append(entry)

    message = f"已授权厂商「{vendor}」{len(eligible)} 条故障，生成委外清单 {list_no}"
    if skipped:
        message += "；未纳入：" + "；".join(skipped)
    if superseded_lists:
        message += "；原清单已改派：" + "、".join(sorted(set(superseded_lists)))
    return entry, message


def list_lists(
    *, vendor: str | None = None, fault_id: int | None = None,
    external_repair_id: int | None = None, status: str | None = None,
) -> list[dict[str, Any]]:
    rows = list(store.rows(LIST_TABLE))
    if vendor:
        rows = [row for row in rows if row.get("厂商") == vendor]
    if fault_id is not None:
        rows = [row for row in rows if int(fault_id) in row.get("关联故障ids", [])]
    if external_repair_id is not None:
        rows = [row for row in rows if int(external_repair_id) in row.get("关联委外单ids", [])]
    if status:
        rows = [row for row in rows if row.get("状态") == status]
    return rows


def list_detail(list_no: str) -> dict[str, Any] | None:
    entry = _list_for_no(list_no)
    if entry is None:
        return None
    auth_rows = [
        row for row in store.rows(AUTH_TABLE) if row.get("清单号") == list_no
    ]
    reports = [
        row for row in store.rows(REPORT_TABLE) if row.get("清单号") == list_no
    ]
    return {**entry, "授权情况": auth_rows, "交回报告": reports}


# ---------------------------------------------------------------------------
# 下载：只带当前批准给该厂商的故障
# ---------------------------------------------------------------------------

EXPORT_HEADERS = [
    "清单号", "厂商", "故障单号", "设备编号", "故障现象", "故障等级",
    "影响范围", "紧急程度", "维修内容", "可验收件", "授权时间", "授权状态",
]


def export_rows(list_no: str, vendor: str) -> tuple[list[dict[str, Any]] | None, str]:
    entry = _list_for_no(list_no)
    if entry is None:
        return None, f"委外清单 {list_no} 不存在"
    if str(entry.get("厂商")) != (vendor or "").strip():
        return None, (
            f"厂商「{vendor}」无权下载清单 {list_no}：该清单授权给「{entry.get('厂商')}」"
        )
    if entry.get("状态") not in ACTIVE_LIST_STATUSES:
        return None, f"清单 {list_no} 当前状态为「{entry.get('状态')}」，不能再下载"

    rows: list[dict[str, Any]] = []
    for auth in store.rows(AUTH_TABLE):
        if auth.get("清单号") != list_no:
            continue
        if auth.get("状态") != "已授权" or auth.get("厂商") != entry.get("厂商"):
            continue
        fault = _fault_row(int(auth.get("故障id", 0)))
        # 导出时再核对一次实时状态：授权后又被退回待确认的设备不得出现在任何厂商文件里。
        if fault is None or str(fault.get("status")) != "已确认":
            continue
        rows.append({
            "清单号": list_no,
            "厂商": entry.get("厂商"),
            "故障单号": auth.get("故障id"),
            "设备编号": fault.get("故障设备", ""),
            "故障现象": fault.get("故障现象", ""),
            "故障等级": fault.get("故障等级", ""),
            "影响范围": fault.get("影响范围", ""),
            "紧急程度": fault.get("紧急程度", ""),
            "维修内容": next(
                (d.get("维修内容", "") for d in entry.get("故障明细", [])
                 if int(d.get("故障id", 0)) == int(auth.get("故障id", 0))), "",
            ),
            "可验收件": "、".join(
                _item_name(item) for item in auth.get("可验收件", [])
            ),
            "授权时间": auth.get("授权时间", ""),
            "授权状态": auth.get("状态", ""),
        })

    if entry.get("状态") == "已授权":
        entry["状态"] = "已导出"
        entry["导出时间"] = _now()
    return rows, f"清单 {list_no} 已生成下载文件，共 {len(rows)} 条当前批准故障"


def render_csv(rows: list[dict[str, Any]]) -> str:
    output = io.StringIO()
    output.write("﻿")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(EXPORT_HEADERS)
    for row in rows:
        values = [row.get(header, "") for header in EXPORT_HEADERS]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return output.getvalue()


# ---------------------------------------------------------------------------
# 交回报告
# ---------------------------------------------------------------------------

def _allowed_items(list_no: str, fault_id: int) -> list[dict[str, Any]]:
    auth = next(
        (
            row for row in store.rows(AUTH_TABLE)
            if row.get("清单号") == list_no and int(row.get("故障id", 0)) == fault_id
        ),
        None,
    )
    return list(auth.get("可验收件", [])) if auth else []


def _normalise_report_items(
    raw: Any, report_fault_ids: list[int], list_no: str,
) -> tuple[dict[int, list[dict[str, str]]] | None, str]:
    provided = _normalise_provided_items(raw)
    if provided is None:
        return {fid: _allowed_items(list_no, fid) for fid in report_fault_ids}, ""
    flat = provided.pop(-1, [])
    mapping: dict[int, list[dict[str, str]]] = {}
    for fid in report_fault_ids:
        items = provided.get(fid)
        if items is None and flat:
            items = flat
        if items is None:
            items = [dict(item) for item in _allowed_items(list_no, fid)]
        # 统一成授权时的编号/名称，避免同一项修理换一种写法绕过去重。
        allowed = _allowed_items(list_no, fid)
        by_key = {_item_key(item): item for item in allowed}
        by_name = {_item_name(item): item for item in allowed}
        if allowed:
            canonical: list[dict[str, str]] = []
            for item in items:
                match = by_key.get(_item_key(item)) or by_name.get(_item_name(item))
                if match is None:
                    canonical.append(item)
                elif match not in canonical:
                    canonical.append(dict(match))
            items = canonical
        mapping[fid] = items
    unexpected = [fid for fid in provided if fid not in report_fault_ids]
    if unexpected:
        return None, f"可验收件关联了未在报告实际故障中的故障单：{unexpected}"
    return mapping, ""


def submit_report(payload: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    list_no = str(payload.get("list_no") or payload.get("清单号") or "").strip()
    vendor = str(payload.get("vendor") or payload.get("厂商") or "").strip()
    entry = _list_for_no(list_no)
    if entry is None:
        return None, f"委外清单 {list_no or '（空）'} 不存在"
    if not vendor:
        return None, "交回报告必须声明厂商身份"
    if str(entry.get("厂商")) != vendor:
        return None, (
            f"越权提交：清单 {list_no} 授权给「{entry.get('厂商')}」，"
            f"厂商「{vendor}」不能以该清单号交回报告"
        )

    raw_faults = (
        payload.get("fault_ids") or payload.get("actual_fault_ids")
        or payload.get("actual_faults") or payload.get("实际故障") or payload.get("faults")
    )
    report_fault_ids = _fault_ids_from(raw_faults)
    if not report_fault_ids:
        return None, "交回报告必须列明实际故障"
    authorized_ids = [int(x) for x in entry.get("关联故障ids", [])]
    unexpected = [fid for fid in report_fault_ids if fid not in authorized_ids]
    if unexpected:
        return None, (
            "按委外清单核对失败：故障 "
            + "、".join(str(fid) for fid in unexpected)
            + " 不在清单 " + list_no + " 的授权范围内"
        )
    missing_faults = [
        fid for fid in report_fault_ids if _fault_row(fid) is None
    ]
    if missing_faults:
        return None, f"故障 {missing_faults} 不存在"

    item_map, item_error = _normalise_report_items(
        payload.get("items") or payload.get("可验收件") or payload.get("acceptable_items"),
        report_fault_ids, list_no,
    )
    if item_map is None:
        return None, item_error
    for fid, items in item_map.items():
        allowed_keys = {_item_key(item) for item in _allowed_items(list_no, fid)}
        allowed_names = {_item_name(item) for item in _allowed_items(list_no, fid)}
        for item in items:
            if _item_key(item) not in allowed_keys and _item_name(item) not in allowed_names:
                return None, (
                    f"按委外清单核对失败：故障 {fid} 的可验收件「{_item_name(item)}」"
                    "不在清单授权范围内"
                )

    already_accepted = [
        item for item in store.rows(ACCEPTANCE_TABLE)
        if int(item.get("故障id", 0)) in report_fault_ids
        and str(item.get("可验收件")) in {
            _item_key(candidate) for items in item_map.values() for candidate in items
        }
    ]

    report_no = _next_report_no()
    superseded = entry.get("状态") in ("已改派", "已关闭")
    report: dict[str, Any] = {
        "id": _next_id(store.rows(REPORT_TABLE)),
        "报告号": report_no,
        "清单号": list_no,
        "厂商": vendor,
        "关联故障ids": report_fault_ids,
        "实际故障": [
            {
                "故障id": fid,
                "故障设备": (_fault_row(fid) or {}).get("故障设备", ""),
                "故障现象": (_fault_row(fid) or {}).get("故障现象", ""),
            }
            for fid in report_fault_ids
        ],
        "可验收件": [
            {"故障id": fid, **item}
            for fid, items in item_map.items() for item in items
        ],
        "验收结论": str(payload.get("conclusion") or payload.get("验收结论") or ""),
        "修理费用": payload.get("cost") or payload.get("修理费用") or 0,
        "提交人": str(payload.get("reported_by") or payload.get("提交人") or vendor),
        "提交时间": _now(),
        "状态": "已失效" if superseded else REPORT_PENDING,
        "关联委外单ids": list(entry.get("关联委外单ids", [])),
        "备注说明": (
            "原清单已改派，报告仅登记留档，不能办理验收" if superseded
            else "已提交，待设备主管核验"
        ),
        "提交时原清单状态": entry.get("状态"),
        "提交时已验收件": len(already_accepted),
    }
    store.rows(REPORT_TABLE).append(report)
    if superseded:
        return report, (
            f"报告 {report_no} 已登记，但原清单 {list_no} 已改派，"
            "该报告不能办理验收，仅供查询原清单所列故障与授权情况"
        )
    return report, f"交回报告 {report_no} 已登记，等待设备主管验收"


def _accepted_item_keys(fault_id: int) -> set[str]:
    return {
        str(row.get("可验收件"))
        for row in store.rows(ACCEPTANCE_TABLE)
        if int(row.get("故障id", 0)) == fault_id
    }


def _all_items_accepted(list_no: str, fault_id: int) -> bool:
    allowed = {_item_key(item) for item in _allowed_items(list_no, fault_id)}
    return bool(allowed) and allowed <= _accepted_item_keys(fault_id)


def _outstanding_items(report: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        item for item in report.get("可验收件", [])
        if _item_key(item) not in _accepted_item_keys(int(item.get("故障id", 0)))
    ]


def _eligibility(report: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    status = report.get("状态")
    if status not in (REPORT_PENDING, "部分验收"):
        problems.append(f"报告状态为「{status}」，不能办理验收")
        return problems
    entry = _list_for_no(str(report.get("清单号", "")))
    if entry is None:
        problems.append("原清单不存在")
        return problems
    if entry.get("状态") == "已改派":
        problems.append(f"原清单 {entry.get('清单号')} 已改派，原授权已失效，不能验收")
    elif entry.get("状态") == "已验收":
        problems.append(f"原清单 {entry.get('清单号')} 已验收，不能重复验收")
    elif entry.get("状态") == "已关闭":
        problems.append(f"原清单 {entry.get('清单号')} 已关闭，不能验收")
    for fid in report.get("关联故障ids", []):
        auth = next(
            (
                row for row in store.rows(AUTH_TABLE)
                if int(row.get("故障id", 0)) == int(fid)
                and row.get("清单号") == report.get("清单号")
                and row.get("厂商") == report.get("厂商")
                and row.get("状态") == "已授权"
            ),
            None,
        )
        if auth is None:
            problems.append(f"故障 {fid} 的原清单授权已失效或被改派")
    outstanding = _outstanding_items(report)
    if not outstanding:
        problems.append("报告的可验收件已全部验收，不能重复验收")
    return problems


def report_detail(report_no: str) -> dict[str, Any] | None:
    report = _report_for_no(report_no)
    if report is None:
        return None
    entry = _list_for_no(str(report.get("清单号", "")))
    auth_rows = [
        row for row in store.rows(AUTH_TABLE)
        if row.get("清单号") == report.get("清单号")
    ]
    problems = _eligibility(report)
    accepted_rows = [
        row for row in store.rows(ACCEPTANCE_TABLE)
        if int(row.get("故障id", 0)) in {int(fid) for fid in report.get("关联故障ids", [])}
        and row.get("报告号") == report.get("报告号")
    ]
    return {
        "报告": report,
        "清单": entry,
        "授权情况": auth_rows,
        "已验收件": [
            {"故障id": row.get("故障id"), "编号": row.get("可验收件"),
             "名称": row.get("可验收件名称")}
            for row in accepted_rows
        ],
        "可办理验收": not problems,
        "不可验收原因": problems,
    }


def list_reports(
    *, list_no: str | None = None, vendor: str | None = None,
    fault_id: int | None = None, external_repair_id: int | None = None,
) -> list[dict[str, Any]]:
    rows = list(store.rows(REPORT_TABLE))
    if list_no:
        rows = [row for row in rows if row.get("清单号") == list_no]
    if vendor:
        rows = [row for row in rows if row.get("厂商") == vendor]
    if fault_id is not None:
        rows = [row for row in rows if int(fault_id) in row.get("关联故障ids", [])]
    if external_repair_id is not None:
        rows = [row for row in rows if int(external_repair_id) in row.get("关联委外单ids", [])]
    return rows


def accept_report(
    report_no: str, *, operator: str = "设备主管", items: Any = None,
) -> tuple[dict[str, Any] | None, str]:
    report = _report_for_no(report_no)
    if report is None:
        return None, f"交回报告 {report_no} 不存在"
    entry = _list_for_no(str(report.get("清单号", "")))
    if entry is None:
        return None, "交回报告关联的委外清单不存在"
    if report.get("状态") == "已结算" or report.get("结算状态") == "已结算":
        return None, f"报告 {report_no} 已结算，不能再次验收"
    problems = _eligibility(report)
    if problems:
        return None, "不能办理验收：" + "；".join(problems)

    selected = _normalise_provided_items(items)
    if selected is not None:
        flat = selected.pop(-1, [])
        selected_items: list[dict[str, Any]] = []
        for fid in report.get("关联故障ids", []):
            chosen = selected.get(fid)
            if chosen is None and flat:
                chosen = flat
            if chosen is not None:
                selected_items.extend({"故障id": int(fid), **item} for item in chosen)
        if not selected_items:
            return None, "必须勾选至少一项可验收件"
    else:
        selected_items = _outstanding_items(report)
        if not selected_items:
            return None, "报告的可验收件已全部验收，不能重复验收"

    report_item_keys = {
        (int(item.get("故障id", 0)), _item_key(item))
        for item in report.get("可验收件", [])
    }
    report_item_names = {
        (int(item.get("故障id", 0)), _item_name(item))
        for item in report.get("可验收件", [])
    }

    def _matches_report_item(item: dict[str, Any]) -> bool:
        pair = (int(item.get("故障id", 0)), _item_key(item))
        return pair in report_item_keys or pair in report_item_names

    for item in selected_items:
        if not _matches_report_item(item):
            return None, f"可验收件「{_item_name(item)}」不在该交回报告中"
    # 统一成清单/报告里的编号，后续台账和去重都按编号比对。
    for item in selected_items:
        pair = (int(item.get("故障id", 0)), _item_key(item))
        if pair not in report_item_keys:
            match = next(
                row for row in report.get("可验收件", [])
                if int(row.get("故障id", 0)) == pair[0] and _item_name(row) == pair[1]
            )
            item["编号"] = _item_key(match)
            item["名称"] = _item_name(match)
    duplicate = [
        row for row in store.rows(ACCEPTANCE_TABLE)
        if (int(row.get("故障id", 0)), str(row.get("可验收件")))
        in {(int(item.get("故障id", 0)), _item_key(item)) for item in selected_items}
    ]
    if duplicate:
        first = duplicate[0]
        return None, (
            f"同一项修理不能重复验收：故障 {first.get('故障id')} 的可验收件"
            f"「{first.get('可验收件')}」已由报告 {first.get('报告号')} 验收"
        )

    now = _now()
    for item in selected_items:
        fid = int(item.get("故障id", 0))
        acceptance_id = _next_id(store.rows(ACCEPTANCE_TABLE))
        store.rows(ACCEPTANCE_TABLE).append({
            "id": acceptance_id,
            "验收编号": f"YS-{datetime.now().year}-{acceptance_id:04d}",
            "故障id": fid,
            "可验收件": _item_key(item),
            "可验收件名称": _item_name(item),
            "报告号": report_no,
            "清单号": report.get("清单号"),
            "厂商": report.get("厂商"),
            "验收人": operator,
            "验收时间": now,
            "费用": report.get("修理费用", 0),
        })

    report["状态"] = "验收通过"
    report["验收人"] = operator
    report["验收时间"] = now
    report["验收件明细"] = selected_items
    report["备注说明"] = "已按委外清单核对实际故障、厂商和可验收件"

    accepted_faults = sorted({int(item.get("故障id", 0)) for item in selected_items})
    for auth in store.rows(AUTH_TABLE):
        fault_id = int(auth.get("故障id", 0))
        if auth.get("清单号") != report.get("清单号"):
            continue
        if fault_id not in accepted_faults:
            continue
        # 只有该故障清单内的全部可验收件都验收后，这项授权才算验收完成。
        if _all_items_accepted(str(report.get("清单号")), fault_id):
            auth["状态"] = "已验收"
            auth["验收时间"] = now
    # 一张清单可能含多台设备：全部授权项都验收后才关闭清单，否则保留继续办理。
    remaining = [
        row for row in store.rows(AUTH_TABLE)
        if row.get("清单号") == report.get("清单号") and row.get("状态") != "已验收"
    ]
    if remaining:
        entry["部分验收时间"] = now
    else:
        entry["状态"] = "已验收"
        entry["验收时间"] = now

    all_items_done = not _outstanding_items(report)
    report["状态"] = "验收通过" if all_items_done else "部分验收"
    report["验收人"] = operator
    report["验收时间"] = now
    report["验收件明细"] = selected_items
    report["备注说明"] = (
        "已按委外清单核对实际故障、厂商和可验收件"
        if all_items_done
        else "已部分验收，剩余可验收件可继续办理"
    )

    # 验收后回填外委修理详情页：状态、结论、报价，主管可继续结算付费。
    for repair in store.rows("external_repair"):
        linked = [int(x) for x in repair.get("关联故障ids", []) if _int_id(x) is not None]
        if not set(linked) & set(accepted_faults):
            continue
        if all(linked_id in accepted_faults for linked_id in linked):
            repair["status"] = "验收通过"
            repair["pending"] = False
            repair["abnormal"] = False
        repair["验收结论"] = report.get("验收结论") or "验收通过"
        repair["验收报告号"] = report_no
        if report.get("修理费用"):
            repair["修理报价"] = report.get("修理费用")
        repair["备注说明"] = f"交回报告 {report_no} 验收通过，可办理结算"

    if all_items_done:
        return report, f"报告 {report_no} 验收通过，可继续办理结算费用"
    return report, f"报告 {report_no} 已部分验收，剩余可验收件可继续办理"


def reject_report(report_no: str, *, operator: str = "设备主管", reason: str = "") -> tuple[dict[str, Any] | None, str]:
    report = _report_for_no(report_no)
    if report is None:
        return None, f"交回报告 {report_no} 不存在"
    if report.get("状态") in ("验收通过", "已结算"):
        return None, f"报告 {report_no} 已验收，不能驳回"
    report["状态"] = "已驳回"
    report["驳回人"] = operator
    report["驳回时间"] = _now()
    report["驳回原因"] = reason or "验收不通过"
    return report, f"报告 {report_no} 已驳回"


def settle_report(report_no: str, *, operator: str = "设备主管") -> tuple[dict[str, Any] | None, str]:
    report = _report_for_no(report_no)
    if report is None:
        return None, f"交回报告 {report_no} 不存在"
    if report.get("结算状态") == "已结算" or report.get("状态") == "已结算":
        return None, f"报告 {report_no} 已结算，不能重复付费"
    if report.get("状态") != "验收通过":
        return None, f"报告 {report_no} 尚未全部验收通过，不能结算"
    report["状态"] = "已结算"
    report["结算状态"] = "已结算"
    report["结算人"] = operator
    report["结算时间"] = _now()
    # 结算由外委单写入支付状态；同一委外单不能被两张报告重复付费。
    linked_repair_ids = [
        int(x) for x in report.get("关联委外单ids", []) if _int_id(x) is not None
    ]
    for repair in store.rows("external_repair"):
        if linked_repair_ids and int(repair.get("id", 0)) not in linked_repair_ids:
            continue
        linked = [int(x) for x in repair.get("关联故障ids", []) if _int_id(x) is not None]
        if not linked_repair_ids and not set(linked) & set(
            int(fid) for fid in report.get("关联故障ids", [])
        ):
            continue
        if repair.get("支付状态") == "已结算":
            return None, f"委外单 {repair.get('id')} 已结算，不能重复付费"
        repair["status"] = "已结算"
        repair["支付状态"] = "已结算"
        repair["结算时间"] = report.get("结算时间")
        repair["结算金额"] = report.get("修理费用", 0)
        repair["备注说明"] = f"交回报告 {report_no} 验收后结算"
    return report, f"报告 {report_no} 已结算付费"


def reassign(list_no: str, *, vendor: str, operator: str = "设备主管") -> tuple[dict[str, Any] | None, str]:
    entry = _list_for_no(list_no)
    if entry is None:
        return None, f"委外清单 {list_no} 不存在"
    if entry.get("状态") not in ACTIVE_LIST_STATUSES:
        return None, f"清单 {list_no} 当前状态为「{entry.get('状态')}」，不能改派"
    fault_ids = [
        int(row.get("故障id", 0))
        for row in store.rows(AUTH_TABLE)
        if row.get("清单号") == list_no and row.get("状态") == "已授权"
    ]
    if not fault_ids:
        return None, f"清单 {list_no} 没有可改派的授权故障"
    # 改派沿用原清单批准给厂商的可验收件范围，不擅自扩大或更换维修内容。
    carried_items = {
        int(row.get("故障id", 0)): [dict(item) for item in row.get("可验收件", [])]
        for row in store.rows(AUTH_TABLE)
        if row.get("清单号") == list_no and row.get("状态") == "已授权"
    }
    new_entry, message = authorize(
        vendor=vendor, fault_ids=fault_ids, operator=operator,
        repair_items=carried_items or None,
    )
    if new_entry is None:
        return None, message
    return new_entry, f"清单 {list_no} 已改派给「{vendor}」，生成新清单 {new_entry.get('清单号')}；{message}"


def external_repair_detail(entry_id: int) -> dict[str, Any] | None:
    """外委修理详情页数据：委外单 + 相关清单 + 甲乙两厂交回报告及验收资格。"""
    entry = store.find("external_repair", entry_id)
    if entry is None:
        return None
    linked_faults = [int(x) for x in entry.get("关联故障ids", []) if _int_id(x) is not None]
    lists = [
        row for row in store.rows(LIST_TABLE)
        if set(linked_faults) & set(int(x) for x in row.get("关联故障ids", []))
        or int(entry_id) in row.get("关联委外单ids", [])
    ]
    reports: list[dict[str, Any]] = []
    for report in store.rows(REPORT_TABLE):
        linked = set(int(x) for x in report.get("关联故障ids", []))
        if linked_faults and linked & set(linked_faults):
            detail = report_detail(str(report.get("报告号")))
            if detail is not None:
                reports.append(detail)
        elif int(entry_id) in report.get("关联委外单ids", []):
            detail = report_detail(str(report.get("报告号")))
            if detail is not None:
                reports.append(detail)
    return {
        "委外单": entry,
        "关联故障ids": linked_faults,
        "委外清单": lists,
        "交回报告": reports,
        "可验收报告": [r["报告"]["报告号"] for r in reports if r["可办理验收"]],
    }
