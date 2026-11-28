"""统一资源接口：查询、导出、登记和动作按模块 key 分派到领域服务，含跨模块数据流管理。"""
from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.schemas import ActionPayload, ActionResult, EntryPayload, PageResult
from app.services import service_for
from app.services import subcontract
from app.services.data_flow import DATA_FLOWS

router = APIRouter(prefix="/api", tags=["业务资源"])


# ======== 委外清单 / 交回报告接口 ========
# 注意：必须定义在 /{module}/... 动态路由之前，否则 /api/subcontract 会被当成业务模块。
subcontract_router = APIRouter(prefix="/api/subcontract", tags=["委外清单"])


def _operator(payload: dict[str, Any]) -> str:
    return str(payload.get("operator") or payload.get("授权人") or "设备主管")


@subcontract_router.post("/authorize", response_model=ActionResult)
def authorize_subcontract(payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    """设备主管按已确认故障授权厂商，生成委外清单。"""
    fault_ids = (
        payload.get("fault_ids") or payload.get("故障ids")
        or payload.get("故障单号") or []
    )
    entry, message = subcontract.authorize(
        vendor=str(payload.get("vendor") or payload.get("厂商") or ""),
        fault_ids=fault_ids,
        operator=_operator(payload),
        external_repair_id=payload.get("external_repair_id"),
        repair_items=payload.get("repair_items") or payload.get("维修内容"),
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@subcontract_router.get("/lists", response_model=list[dict])
def list_subcontract_lists(
    vendor: str | None = Query(default=None),
    fault_id: int | None = Query(default=None),
    external_repair_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    return subcontract.list_lists(
        vendor=vendor, fault_id=fault_id,
        external_repair_id=external_repair_id, status=status,
    )


@subcontract_router.get("/lists/{list_no}", response_model=dict)
def get_subcontract_list(list_no: str) -> dict[str, Any]:
    detail = subcontract.list_detail(list_no)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"委外清单 {list_no} 不存在")
    return detail


@subcontract_router.get("/lists/{list_no}/export")
def export_subcontract_list(
    list_no: str, vendor: str = Query(default=""),
) -> StreamingResponse:
    """厂商按清单号下载委外清单；只带当前批准给该厂商的故障和维修内容。"""
    rows, message = subcontract.export_rows(list_no, vendor)
    if rows is None:
        status = 403 if "无权" in message else 404
        raise HTTPException(status_code=status, detail=message)
    return StreamingResponse(
        iter([subcontract.render_csv(rows)]), media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": (
                f"attachment; filename=subcontract-{list_no}.csv"
            ),
            "X-Subcontract-Rows": str(len(rows)),
            "X-Subcontract-List": list_no,
        },
    )


@subcontract_router.post("/lists/{list_no}/reassign", response_model=ActionResult)
def reassign_subcontract_list(list_no: str, payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    """改派厂商：原清单标注已改派，原交回报告仍可查询但不能验收。"""
    entry, message = subcontract.reassign(
        list_no, vendor=str(payload.get("vendor") or payload.get("厂商") or ""),
        operator=_operator(payload),
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@subcontract_router.post("/reports", response_model=ActionResult)
def submit_subcontract_report(payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    """厂商交回报告：必须携带本厂清单号与厂商身份，越权提交一律拒绝。"""
    entry, message = subcontract.submit_report(payload)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@subcontract_router.get("/reports", response_model=list[dict])
def list_subcontract_reports(
    list_no: str | None = Query(default=None),
    vendor: str | None = Query(default=None),
    fault_id: int | None = Query(default=None),
    external_repair_id: int | None = Query(default=None),
) -> list[dict[str, Any]]:
    return subcontract.list_reports(
        list_no=list_no, vendor=vendor, fault_id=fault_id,
        external_repair_id=external_repair_id,
    )


@subcontract_router.get("/reports/{report_no}", response_model=dict)
def get_subcontract_report(report_no: str) -> dict[str, Any]:
    """查看交回报告：含原清单所列故障、授权情况与是否可办理验收。"""
    detail = subcontract.report_detail(report_no)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"交回报告 {report_no} 不存在")
    return detail


@subcontract_router.post("/reports/{report_no}/accept", response_model=ActionResult)
def accept_subcontract_report(report_no: str, payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    """从交回报告办理验收；同一项修理不能被第二份报告重复验收。"""
    entry, message = subcontract.accept_report(
        report_no, operator=_operator(payload),
        items=payload.get("items") or payload.get("可验收件"),
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@subcontract_router.post("/reports/{report_no}/reject", response_model=ActionResult)
def reject_subcontract_report(report_no: str, payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    entry, message = subcontract.reject_report(
        report_no, operator=_operator(payload),
        reason=str(payload.get("reason") or payload.get("验收结论") or ""),
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@subcontract_router.post("/reports/{report_no}/settle", response_model=ActionResult)
def settle_subcontract_report(report_no: str, payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    """验收通过后接着结算付费。"""
    entry, message = subcontract.settle_report(report_no, operator=_operator(payload))
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@subcontract_router.get("/external-repairs/{entry_id}", response_model=dict)
def get_subcontract_external_repair(entry_id: int) -> dict[str, Any]:
    """外委修理详情页：同时列出参与交接的各厂商交回报告及验收资格。"""
    detail = subcontract.external_repair_detail(entry_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"委外单 {entry_id} 不存在")
    return detail


def require_service(module: str):
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    return service


@router.get("/{module}", response_model=PageResult[dict])
def list_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, total = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


@router.get("/{module}/export")
def export_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> StreamingResponse:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, _ = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=1, size=1_000_000)
    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["id", *service.LIST_FIELDS, "status"])
    for item in items:
        values = [item.get("id"), *(item.get(field, "") for field in service.LIST_FIELDS),
                  item.get("status", "")]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return StreamingResponse(
        iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{module}.csv"'},
    )


@router.get("/{module}/{entry_id}", response_model=dict)
def get_entry(module: str, entry_id: int) -> dict[str, Any]:
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在或已归档")
    return entry


@router.post("/{module}", response_model=ActionResult)
def create_entry(module: str, payload: EntryPayload) -> ActionResult:
    service = require_service(module)
    entry, missing = service.create_entry(payload.values)
    if missing:
        return ActionResult(ok=False, message=f"缺少必填字段：{'、'.join(missing)}")
    return ActionResult(ok=True, message=f"{service.ENTITY}已登记", entry=entry)


@router.post("/{module}/{entry_id}/actions", response_model=ActionResult)
def run_action(module: str, entry_id: int, payload: ActionPayload) -> ActionResult:
    service = require_service(module)
    entry, message = service.run_action(entry_id, payload.action.strip())
    return ActionResult(ok=entry is not None, message=message, entry=entry)


# ======== 跨模块数据流接口 ========

@router.get("/data-flows", response_model=list[dict])
def list_data_flows() -> list[dict[str, Any]]:
    """列出所有跨模块数据流定义。"""
    return [
        {"key": key, "name": flow["name"], "desc": flow["desc"],
         "source": flow["source"], "target": flow["target"]}
        for key, flow in DATA_FLOWS.items()
    ]


@router.get("/data-flows/{flow_key}", response_model=dict)
def get_data_flow(flow_key: str) -> dict[str, Any]:
    """查看单条数据流的详情。"""
    flow = DATA_FLOWS.get(flow_key)
    if flow is None:
        raise HTTPException(status_code=404, detail=f"数据流 {flow_key} 不存在")
    return {"key": flow_key, "name": flow["name"], "desc": flow["desc"],
            "source": flow["source"], "target": flow["target"]}


@router.post("/data-flows/{flow_key}/dry-run", response_model=ActionResult)
def dry_run_data_flow(flow_key: str, payload: dict[str, Any]) -> ActionResult:
    """对指定数据流执行干跑（不修改 store，仅返回理论结果描述）。"""
    flow = DATA_FLOWS.get(flow_key)
    if flow is None:
        return ActionResult(ok=False, message=f"数据流 {flow_key} 不存在")
    return ActionResult(
        ok=True,
        message=f"数据流「{flow['name']}」干跑完成：{flow['desc']}",
        entry={"source_module": flow["source"], "target_module": flow["target"],
               "input_entity_id": payload.get("entry_id")})
