"""心理关怀送档（干预入档）领域服务。

负责同一次心理关怀访谈从「写入护理端」到「健康档案入档回执」再到
「照护复核签发」全过程的失败恢复、版本与凭据管理。

核心业务约束（与需求逐条对应）：

1. 同一次访谈（interview_key）只产生一份有效送档凭据：
   首次成功入档时生成唯一回执号 filing_no，之后无论哪个班次、
   重投多少次，都复用同一回执号，绝不生成第二份有效凭据。
2. 断线/交接丢失后可恢复送档：失败只记录送档尝试，不产生凭据、
   不入档；护理端可对「尚未入档」的关怀反复补送。
3. 重交不增加异常关怀计数：异常计数按访谈维度只计一次，由该轮
   访谈是否为异常情绪决定，与送档尝试次数、补交份数无关。
4. 初版与更正版均保留可验证签名和版本；复核签发前两版并存，
   复核只采信被指定的有效版本，另一版转交后续评估使用，
   不能凭同名老人或相同评估工具把不同访谈/版本关联起来。
5. 补送只能产生同一访谈的新版本/新尝试，绝不改写旧访谈内容、
   不把旧访谈变成新一轮访谈。
6. 健康档案依据「干预入档回执」决定本次关怀能否进入照护复核；
   护理端仍可补送尚未入档的关怀。
7. 草稿（未确认干预）与已确认干预分开查看；草稿不能送档。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

# 送档单状态（状态机）
STATUS_TO_FILE = "待送档"        # 已生成送档单，尚未成功入档（含断线/交接丢失）
STATUS_FILED = "已入档"          # 档案已签收，回执已生成（有效凭据）
STATUS_REVIEWING = "复核中"      # 档案已受理，正在照护复核
STATUS_REVIEWED = "复核已签发"   # 复核完成，采信版本已确定

# 送档结果
RESULT_PENDING = "未送达"
RESULT_DELIVERED = "档案已签收"

# 版本角色
VERSION_INITIAL = "初版"
VERSION_CORRECTED = "更正版"

# 复核结论
REVIEW_PENDING = "待复核"
REVIEW_PASS = "采信入照护复核"
REVIEW_DEFER = "转后续评估"

# 异常情绪（与 business.py 中心理关怀异常口径保持一致）
ABNORMAL_MOODS = {"焦虑", "抑郁", "孤寂"}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _filing_table() -> list[dict[str, Any]]:
    return store.rows("mental_filing")


def _review_table() -> list[dict[str, Any]]:
    return store.rows("mental_review")


def _next_filing_id() -> int:
    return max((int(r.get("id", 0)) for r in _filing_table()), default=0) + 1


def _next_review_id() -> int:
    return max((int(r.get("id", 0)) for r in _review_table()), default=0) + 1


def _find_filing(filing_id: int) -> dict[str, Any] | None:
    return store.find("mental_filing", filing_id)


def _find_filing_by_interview(interview_key: str) -> dict[str, Any] | None:
    for row in _filing_table():
        if row.get("interview_key") == interview_key:
            return row
    return None


def _find_care(care_id: int) -> dict[str, Any] | None:
    return store.find("mental_care", care_id)


def _find_health_file(elder_id: int) -> dict[str, Any] | None:
    for hf in store.rows("health_file"):
        if hf.get("关联老人ID") == elder_id:
            return hf
    return None


def _find_review_by_filing(filing_id: int) -> dict[str, Any] | None:
    for row in _review_table():
        if row.get("filing_id") == filing_id:
            return row
    return None


def _is_abnormal_care(care: dict[str, Any]) -> bool:
    return str(care.get("主要情绪", "")) in ABNORMAL_MOODS


def _make_version(care: dict[str, Any], role: str, signer: str,
                  shift: str, note: str) -> dict[str, Any]:
    """生成一份带可验证签名的版本快照（不改动原访谈内容）。"""
    return {
        "version": care.get("生效版本", "v1"),
        "role": role,
        "signer": signer,
        "shift": shift,
        "signed_at": _now(),
        "signature": f"SIG-{care.get('登记编号', '')}-{care.get('生效版本', 'v1')}-{shift}",
        "mood": care.get("主要情绪", ""),
        "intervention": care.get("干预方式", ""),
        "assessment_tool": care.get("评估工具", ""),
        "note": note,
    }


# ----------------------------------------------------------------------------
# 1. 首次送档（含断线/交接丢失模拟）
# ----------------------------------------------------------------------------

def submit_filing(care_id: int, *, shift: str, operator: str,
                  handover_no: str = "", simulate_loss: bool = False,
                  signer: str = "", note: str = "") -> dict[str, Any]:
    """护理端把一条已确认的心理关怀干预送档到健康档案。

    - 只有「已确认」的干预可以送档；草稿不允许。
    - simulate_loss=True 模拟交接丢失/断线：登记一次失败尝试，
      不生成回执、不入档，护理端之后可用 recover_filing 恢复。
    - 若该访谈已有送档单，则拒绝重复建立，引导走恢复/补送流程，
      从入口上保证「同一次访谈只有一份送档凭据」。
    """
    care = _find_care(care_id)
    if care is None:
        return {"ok": False, "message": f"关怀记录 {care_id} 不存在，无法送档"}
    if care.get("status") != "已确认":
        return {
            "ok": False,
            "message": "只有已确认的干预才能送档，草稿请先在关怀页确认",
            "care_status": care.get("status"),
        }

    interview_key = str(care.get("interview_key") or f"IV-{care_id:04d}")
    care["interview_key"] = interview_key

    existing = _find_filing_by_interview(interview_key)
    if existing is not None:
        return {
            "ok": False,
            "message": "该访谈已存在送档单，重复提交不会新建凭据，请使用恢复送档",
            "filing_id": existing["id"],
            "interview_key": interview_key,
            "duplicate": True,
        }

    signer = signer or operator
    version = _make_version(care, VERSION_INITIAL, signer, shift, note or "首次送档")
    filing_id = _next_filing_id()
    filing = {
        "id": filing_id,
        "interview_key": interview_key,
        "care_id": care_id,
        "elder_id": care.get("关联老人ID"),
        "elder_name": care.get("对象", ""),
        "assessment_tool": care.get("评估工具", ""),
        "mood": care.get("主要情绪", ""),
        "intervention": care.get("干预方式", ""),
        "status": STATUS_TO_FILE,
        "filing_no": "",                  # 成功入档后才生成回执号
        "receipt": None,
        "active_version": care.get("生效版本", "v1"),
        "accepted_version": "",          # 复核采信的版本
        "versions": [version],
        "attempts": [],
        "abnormal_interview": _is_abnormal_care(care),
        "abnormal_counted": False,       # 只有成功入档才计一次异常
        "created_shift": shift,
        "current_shift": shift,
        "handover_no": handover_no,
        "created_at": _now(),
        "updated_at": _now(),
    }

    attempt = {
        "shift": shift,
        "operator": operator,
        "handover_no": handover_no,
        "result": RESULT_PENDING if simulate_loss else RESULT_PENDING,
        "simulated_loss": bool(simulate_loss),
        "at": _now(),
    }

    if simulate_loss:
        # 模拟交接丢失：送档未到达档案，无回执、不入档
        attempt["result"] = RESULT_PENDING
        attempt["reason"] = "交接丢失（模拟断线），档案未签收"
        filing["attempts"].append(attempt)
        _filing_table().append(filing)
        return {
            "ok": False,
            "message": "送档中断：模拟交接丢失，档案未签收，可使用恢复送档补送",
            "filing_id": filing_id,
            "interview_key": interview_key,
            "status": STATUS_TO_FILE,
            "filed": False,
            "simulated_loss": True,
        }

    # 正常路径：直接签收入档
    attempt["result"] = RESULT_DELIVERED
    filing["attempts"].append(attempt)
    receipt = _accept_into_archive(filing, version)
    _filing_table().append(filing)
    return {
        "ok": True,
        "message": "干预已入档，回执已生成",
        "filing_id": filing_id,
        "interview_key": interview_key,
        "filing_no": receipt["filing_no"],
        "receipt": receipt,
        "status": filing["status"],
        "filed": True,
    }


def _accept_into_archive(filing: dict[str, Any],
                         version: dict[str, Any]) -> dict[str, Any]:
    """把送档单签收进健康档案，生成唯一回执，并建立/更新复核受理记录。

    同一 interview_key 只在第一次成功入档时生成回执号；后续重投
    复用该回执号，因此重复签收不会发生。
    """
    if not filing.get("filing_no"):
        seq = sum(1 for r in _filing_table() if r.get("filing_no")) + 1
        filing["filing_no"] = f"RCV-{filing['interview_key']}-{seq:03d}"

    filing["status"] = STATUS_FILED
    filing["updated_at"] = _now()

    # 异常关怀按访谈只计一次
    if filing.get("abnormal_interview") and not filing.get("abnormal_counted"):
        filing["abnormal_counted"] = True

    receipt = {
        "filing_no": filing["filing_no"],
        "interview_key": filing["interview_key"],
        "care_id": filing["care_id"],
        "elder_id": filing["elder_id"],
        "elder_name": filing["elder_name"],
        "accepted_version": version["version"],
        "active_version": filing["active_version"],
        "signed_by": version["signer"],
        "signed_at": version["signed_at"],
        "signature": version["signature"],
        "received_at": _now(),
        "result": RESULT_DELIVERED,
    }
    filing["receipt"] = receipt

    # 同步到健康档案备注（只追加一次入档事实，重投不重复追加）
    hf = _find_health_file(int(filing["elder_id"])) if filing.get("elder_id") is not None else None
    marker = f"干预入档回执 {filing['filing_no']}"
    if hf is not None and marker not in str(hf.get("备注说明", "")):
        old = str(hf.get("备注说明", ""))
        hf["备注说明"] = (
            f"{old} | 心理关怀入档（{filing['interview_key']}）："
            f"{filing['mood']}/{filing['assessment_tool']}，回执 {filing['filing_no']}，"
            f"版本 {version['version']}"
        ).strip(" |")

    _upsert_review(filing)
    return receipt


def _upsert_review(filing: dict[str, Any]) -> dict[str, Any]:
    """档案侧依据回执建立照护复核受理记录（一个访谈一份）。"""
    review = _find_review_by_filing(filing["id"])
    if review is None:
        review = {
            "id": _next_review_id(),
            "filing_id": filing["id"],
            "filing_no": filing["filing_no"],
            "interview_key": filing["interview_key"],
            "elder_id": filing["elder_id"],
            "elder_name": filing["elder_name"],
            "status": "待受理",
            "conclusion": REVIEW_PENDING,
            "accepted_version": "",
            "deferred_version": "",
            "handover_no": filing.get("handover_no", ""),
            "history": [],
            "created_at": _now(),
            "updated_at": _now(),
        }
        _review_table().append(review)

    # 只要回执有效，档案就受理进入复核（尚未签发）
    review["status"] = STATUS_REVIEWING
    review["filing_no"] = filing["filing_no"]
    review["updated_at"] = _now()
    review["history"].append({
        "at": _now(),
        "event": "档案依据回执受理照护复核",
        "active_version": filing["active_version"],
    })
    return review


# ----------------------------------------------------------------------------
# 2. 恢复送档（断线/交接丢失后的补送，支持班次与交班号）
# ----------------------------------------------------------------------------

def recover_filing(filing_id: int, *, shift: str, operator: str,
                   handover_no: str = "", simulate_loss: bool = False) -> dict[str, Any]:
    """对一份「待送档」（含断线丢失）的送档单执行恢复补送。

    幂等保证：
    - 若已入档，任何班次的重复恢复都直接返回同一份回执，不再签收、
      不新增有效凭据、不增加异常计数。
    - 若仍待送档，登记本次尝试；simulate_loss=True 时继续保持待送档。
    """
    filing = _find_filing(filing_id)
    if filing is None:
        return {"ok": False, "message": f"送档单 {filing_id} 不存在"}

    attempt = {
        "shift": shift,
        "operator": operator,
        "handover_no": handover_no,
        "at": _now(),
    }
    filing["current_shift"] = shift
    if handover_no:
        filing["handover_no"] = handover_no

    # 已入档：幂等返回既有回执（两个班分别恢复结果一致）
    if filing.get("filing_no"):
        attempt["result"] = "重复补送（已入档，复用回执）"
        filing["attempts"].append(attempt)
        filing["updated_at"] = _now()
        return {
            "ok": True,
            "message": "该访谈已入档，补送复用原回执，未产生重复签收",
            "filing_id": filing_id,
            "interview_key": filing["interview_key"],
            "filing_no": filing["filing_no"],
            "receipt": filing["receipt"],
            "status": filing["status"],
            "filed": True,
            "idempotent": True,
        }

    if simulate_loss:
        attempt["result"] = RESULT_PENDING
        attempt["reason"] = "恢复送档再次断线（模拟）"
        filing["attempts"].append(attempt)
        filing["updated_at"] = _now()
        return {
            "ok": False,
            "message": "恢复送档仍未送达，可继续补送",
            "filing_id": filing_id,
            "status": STATUS_TO_FILE,
            "filed": False,
            "simulated_loss": True,
        }

    # 真正恢复成功：用当前生效版本签收，生成（唯一）回执
    version = _latest_version(filing)
    attempt["result"] = RESULT_DELIVERED
    filing["attempts"].append(attempt)
    receipt = _accept_into_archive(filing, version)
    return {
        "ok": True,
        "message": "恢复送档成功，干预已入档并生成回执",
        "filing_id": filing_id,
        "interview_key": filing["interview_key"],
        "filing_no": receipt["filing_no"],
        "receipt": receipt,
        "status": filing["status"],
        "filed": True,
    }


def _latest_version(filing: dict[str, Any]) -> dict[str, Any]:
    versions = filing.get("versions", [])
    for v in reversed(versions):
        if v["version"] == filing.get("active_version"):
            return v
    return versions[-1]


# ----------------------------------------------------------------------------
# 3. 更正版（来访人补签 / 乙班交班收到更正）
# ----------------------------------------------------------------------------

def add_correction(filing_id: int, *, signer: str, shift: str,
                   corrected_mood: str = "", corrected_intervention: str = "",
                   handover_no: str = "", note: str = "") -> dict[str, Any]:
    """为同一访谈追加一份带签名的更正版。

    - 不修改初版内容、不改变 interview_key，因此不是新一轮访谈。
    - 更正版在复核签发前与初版并存，均有可验证签名。
    - 生效版本切换到更正版，但旧版本仍保留，供复核决定采信哪版。
    """
    filing = _find_filing(filing_id)
    if filing is None:
        return {"ok": False, "message": f"送档单 {filing_id} 不存在"}

    care = _find_care(int(filing["care_id"]))
    if care is None:
        return {"ok": False, "message": "原关怀记录不存在，无法更正"}

    last_ver = str(filing.get("active_version", "v1"))
    try:
        base = int(last_ver.lstrip("v"))
    except ValueError:
        base = 1
    new_ver = f"v{base + 1}"

    # 更正只落在送档版本快照上，原访谈（mental_care 行）内容保持不变
    snapshot = {
        "version": new_ver,
        "role": VERSION_CORRECTED,
        "signer": signer,
        "shift": shift,
        "signed_at": _now(),
        "signature": f"SIG-{filing['interview_key']}-{new_ver}-{shift}",
        "mood": corrected_mood or filing.get("mood", ""),
        "intervention": corrected_intervention or filing.get("intervention", ""),
        "assessment_tool": filing.get("assessment_tool", ""),
        "note": note or "来访人补签更正",
        "handover_no": handover_no,
    }
    filing["versions"].append(snapshot)
    filing["active_version"] = new_ver
    filing["updated_at"] = _now()
    if handover_no:
        filing["handover_no"] = handover_no

    # 若已入档，回执的活动版本同步更新，但回执号不变（同一份凭据）
    if filing.get("receipt"):
        filing["receipt"]["active_version"] = new_ver
        review = _find_review_by_filing(filing_id)
        if review is not None and review.get("status") != STATUS_REVIEWED:
            review["history"].append({
                "at": _now(),
                "event": "收到更正版，待复核裁定采信版本",
                "active_version": new_ver,
            })
            review["updated_at"] = _now()

    return {
        "ok": True,
        "message": f"更正版 {new_ver} 已签名留存，原访谈内容不变",
        "filing_id": filing_id,
        "interview_key": filing["interview_key"],
        "active_version": new_ver,
        "versions": filing["versions"],
    }


# ----------------------------------------------------------------------------
# 4. 照护复核签发（采信哪一版 / 另一版转后续评估）
# ----------------------------------------------------------------------------

def issue_review(filing_id: int, *, accepted_version: str = "",
                 reviewer: str = "", handover_no: str = "") -> dict[str, Any]:
    """健康档案签发照护复核，明确本轮采信版本与另一版去向。

    - 必须存在有效入档回执才能签发（档案凭回执决定能否进入复核）。
    - 复核只采信这位老人这一轮访谈的一个有效版本；同名/同评估工具
      不作为跨访谈关联依据。
    - 未被采信的另一版标记为「转后续评估」，不计入本轮有效干预。
    """
    filing = _find_filing(filing_id)
    if filing is None:
        return {"ok": False, "message": f"送档单 {filing_id} 不存在"}
    if not filing.get("filing_no"):
        return {"ok": False, "message": "尚无干预入档回执，本次关怀不能进入照护复核"}

    versions = filing.get("versions", [])
    available = {v["version"] for v in versions}
    target = accepted_version or filing.get("active_version")
    if target not in available:
        return {"ok": False, "message": f"版本 {target} 不存在，可采信版本：{sorted(available)}"}

    review = _find_review_by_filing(filing_id)
    if review is None:
        review = _upsert_review(filing)
    if review.get("status") == STATUS_REVIEWED:
        return {
            "ok": False,
            "message": "复核已签发，不能重复签发",
            "filing_no": filing["filing_no"],
            "accepted_version": review.get("accepted_version"),
            "already_issued": True,
        }

    deferred = sorted(v for v in available if v != target)
    filing["accepted_version"] = target
    filing["status"] = STATUS_REVIEWED
    filing["updated_at"] = _now()

    review["status"] = STATUS_REVIEWED
    review["conclusion"] = REVIEW_PASS
    review["accepted_version"] = target
    review["deferred_version"] = deferred[0] if deferred else ""
    review["reviewer"] = reviewer or "健康管理师"
    if handover_no:
        review["handover_no"] = handover_no
    review["updated_at"] = _now()
    review["history"].append({
        "at": _now(),
        "event": "复核签发",
        "accepted_version": target,
        "deferred_versions": deferred,
        "reviewer": review["reviewer"],
    })

    return {
        "ok": True,
        "message": f"复核已签发，本轮采信 {target}" + (
            f"，另一版 {deferred[0]} 转后续评估" if deferred else ""),
        "filing_id": filing_id,
        "filing_no": filing["filing_no"],
        "interview_key": filing["interview_key"],
        "accepted_version": target,
        "deferred_versions": deferred,
        "review_status": review["status"],
    }


# ----------------------------------------------------------------------------
# 5. 查询：回执、送档单、草稿/已确认分视图、档案复核
# ----------------------------------------------------------------------------

def get_receipt(filing_id: int) -> dict[str, Any]:
    """护理员查询干预入档回执（恢复送档后据此确认签收）。"""
    filing = _find_filing(filing_id)
    if filing is None:
        return {"ok": False, "message": f"送档单 {filing_id} 不存在"}
    if not filing.get("receipt"):
        return {
            "ok": False,
            "message": "该关怀尚未入档，暂无回执，可执行恢复送档",
            "filing_id": filing_id,
            "filed": False,
            "status": filing["status"],
        }
    return {
        "ok": True,
        "filed": True,
        "receipt": filing["receipt"],
        "status": filing["status"],
        "abnormal_counted": filing.get("abnormal_counted", False),
    }


def list_filings(*, status: str = "", elder_id: int | None = None,
                 shift: str = "") -> dict[str, Any]:
    """送档单列表，可按状态/老人/班次过滤，供两个入口保持一致展示。"""
    rows = list(_filing_table())
    if status:
        rows = [r for r in rows if r.get("status") == status]
    if elder_id is not None:
        rows = [r for r in rows if r.get("elder_id") == elder_id]
    if shift:
        rows = [
            r for r in rows
            if r.get("created_shift") == shift or r.get("current_shift") == shift
        ]
    return {"ok": True, "total": len(rows), "items": rows}


def list_care_views() -> dict[str, Any]:
    """关怀页：确认前的草稿与已确认干预分别查看，并回显实际入档结果。

    重新进入关怀页时，入档状态以档案侧回执为准（与档案同步）。
    """
    drafts: list[dict[str, Any]] = []
    confirmed: list[dict[str, Any]] = []
    for care in store.rows("mental_care"):
        iv_key = care.get("interview_key")
        filing = _find_filing_by_interview(str(iv_key)) if iv_key else None
        view = {
            "care_id": care.get("id"),
            "登记编号": care.get("登记编号"),
            "对象": care.get("对象"),
            "评估工具": care.get("评估工具"),
            "主要情绪": care.get("主要情绪"),
            "干预方式": care.get("干预方式"),
            "生效版本": care.get("生效版本"),
            "care_status": care.get("status"),
            "interview_key": iv_key or "",
        }
        if filing is not None:
            view.update({
                "filing_id": filing["id"],
                "filing_no": filing.get("filing_no", ""),
                "filing_status": filing.get("status"),
                "filed": bool(filing.get("filing_no")),
                "active_version": filing.get("active_version"),
                "accepted_version": filing.get("accepted_version", ""),
            })
        else:
            view.update({"filing_id": None, "filing_no": "", "filing_status": None, "filed": False})

        if care.get("status") == "已确认":
            confirmed.append(view)
        else:
            drafts.append(view)
    return {"ok": True, "drafts": drafts, "confirmed": confirmed}


def list_reviews(*, elder_id: int | None = None) -> dict[str, Any]:
    """档案侧照护复核受理列表（健康档案入口）。"""
    rows = list(_review_table())
    if elder_id is not None:
        rows = [r for r in rows if r.get("elder_id") == elder_id]
    return {"ok": True, "total": len(rows), "items": rows}


def get_filing_detail(filing_id: int) -> dict[str, Any]:
    """送档单详情，含全部版本、尝试与回执，供核对唯一有效干预。"""
    filing = _find_filing(filing_id)
    if filing is None:
        return {"ok": False, "message": f"送档单 {filing_id} 不存在"}
    review = _find_review_by_filing(filing_id)
    return {
        "ok": True,
        "filing": filing,
        "review": review,
        "unique_receipt": filing.get("filing_no", ""),
        "attempt_count": len(filing.get("attempts", [])),
        "version_count": len(filing.get("versions", [])),
    }


def continue_by_handover(handover_no: str, *, shift: str,
                         operator: str, simulate_loss: bool = False) -> dict[str, Any]:
    """乙班凭交班号申请续办：定位交班的送档单并执行恢复送档。"""
    target = None
    for row in _filing_table():
        if row.get("handover_no") == handover_no:
            target = row
            break
    if target is None:
        return {"ok": False, "message": f"交班号 {handover_no} 无对应送档单"}
    return recover_filing(
        target["id"], shift=shift, operator=operator,
        handover_no=handover_no, simulate_loss=simulate_loss)


def abnormal_care_summary() -> dict[str, Any]:
    """异常关怀计数：按访谈维度统计，重交不增加计数。"""
    rows = _filing_table()
    abnormal_interviews = {r["interview_key"] for r in rows if r.get("abnormal_interview")}
    counted = {r["interview_key"] for r in rows if r.get("abnormal_counted")}
    return {
        "ok": True,
        "abnormal_interview_count": len(abnormal_interviews),
        "abnormal_filed_count": len(counted),
        "total_filing_attempts": sum(len(r.get("attempts", [])) for r in rows),
        "note": "异常关怀按访谈只计一次，重复补交不增加计数",
    }
