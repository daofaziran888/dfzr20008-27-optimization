"""心理关怀送档恢复与照护复核接口。

对应需求中的两个入口（护理端关怀页 / 健康档案复核），全部业务判断
放在 services/mental_filing.py，路由层只做参数透传。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from app.services import mental_filing as svc

router = APIRouter(prefix="/api/mental-filing", tags=["心理关怀送档"])


@router.post("/submit")
def submit_filing(
    care_id: int = Query(description="心理关怀记录ID"),
    shift: str = Query(description="送档班次，如 甲班/乙班"),
    operator: str = Query(description="操作护理员"),
    handover_no: str = Query(default="", description="交班号"),
    signer: str = Query(default="", description="签名护理员"),
    note: str = Query(default="", description="备注"),
    simulate_loss: bool = Query(default=False, description="模拟交接丢失/断线"),
) -> dict[str, Any]:
    """首次送档（可模拟写入后交接丢失）。"""
    return svc.submit_filing(
        care_id, shift=shift, operator=operator, handover_no=handover_no,
        simulate_loss=simulate_loss, signer=signer, note=note)


@router.post("/{filing_id}/recover")
def recover_filing(
    filing_id: int,
    shift: str = Query(description="恢复送档班次"),
    operator: str = Query(description="操作护理员"),
    handover_no: str = Query(default="", description="交班号"),
    simulate_loss: bool = Query(default=False, description="再次模拟断线"),
) -> dict[str, Any]:
    """恢复送档：对未入档（含断线丢失）的关怀补送，已入档则幂等返回原回执。"""
    return svc.recover_filing(
        filing_id, shift=shift, operator=operator,
        handover_no=handover_no, simulate_loss=simulate_loss)


@router.post("/continue-handover")
def continue_by_handover(
    handover_no: str = Query(description="交班号"),
    shift: str = Query(description="续办班次"),
    operator: str = Query(description="续办护理员"),
    simulate_loss: bool = Query(default=False, description="模拟断线"),
) -> dict[str, Any]:
    """乙班凭交班号申请续办并恢复送档。"""
    return svc.continue_by_handover(
        handover_no, shift=shift, operator=operator, simulate_loss=simulate_loss)


@router.post("/{filing_id}/correction")
def add_correction(
    filing_id: int,
    signer: str = Query(description="补签人（来访人/交班护理员）"),
    shift: str = Query(description="签名班次"),
    corrected_mood: str = Query(default="", description="更正后主要情绪"),
    corrected_intervention: str = Query(default="", description="更正后干预方式"),
    handover_no: str = Query(default="", description="交班号"),
    note: str = Query(default="", description="更正说明"),
) -> dict[str, Any]:
    """追加更正版（不改写原访谈，新旧版本均保留可验证签名）。"""
    return svc.add_correction(
        filing_id, signer=signer, shift=shift,
        corrected_mood=corrected_mood, corrected_intervention=corrected_intervention,
        handover_no=handover_no, note=note)


@router.post("/{filing_id}/review")
def issue_review(
    filing_id: int,
    accepted_version: str = Query(default="", description="本轮采信版本，缺省取当前生效版"),
    reviewer: str = Query(default="", description="复核签发人"),
    handover_no: str = Query(default="", description="交班号"),
) -> dict[str, Any]:
    """健康档案签发照护复核，确定采信版本，另一版转后续评估。"""
    return svc.issue_review(
        filing_id, accepted_version=accepted_version,
        reviewer=reviewer, handover_no=handover_no)


@router.get("/{filing_id}/receipt")
def get_receipt(filing_id: int) -> dict[str, Any]:
    """查询干预入档回执。"""
    return svc.get_receipt(filing_id)


@router.get("/{filing_id}/detail")
def get_detail(filing_id: int) -> dict[str, Any]:
    """送档单详情：版本、送档尝试、回执与复核信息。"""
    return svc.get_filing_detail(filing_id)


@router.get("")
def list_filings(
    status: str = Query(default="", description="按送档状态过滤"),
    elder_id: int | None = Query(default=None, description="按老人过滤"),
    shift: str = Query(default="", description="按班次过滤"),
) -> dict[str, Any]:
    """送档单列表（护理端入口，与档案侧数据同源）。"""
    return svc.list_filings(status=status, elder_id=elder_id, shift=shift)


@router.get("/care/views")
def care_views() -> dict[str, Any]:
    """关怀页：草稿与已确认干预分视图，并回显实际入档结果。"""
    return svc.list_care_views()


@router.get("/reviews/list")
def review_list(elder_id: int | None = Query(default=None)) -> dict[str, Any]:
    """健康档案侧照护复核受理列表。"""
    return svc.list_reviews(elder_id=elder_id)


@router.get("/metrics/abnormal")
def abnormal_metrics() -> dict[str, Any]:
    """异常关怀计数（按访谈维度，重交不增加）。"""
    return svc.abnormal_care_summary()
