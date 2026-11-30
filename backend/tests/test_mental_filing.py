"""心理关怀送档失败恢复与照护复核的端到端业务测试。

覆盖需求场景：
- 写入后模拟交接丢失，甲班/乙班分别恢复送档，档案复核接收、唯一有效干预
- 同一次访谈断线后两份补送不产生重复回执、不增加异常关怀计数
- 初版与更正版均带可验证签名，复核只采信一轮中的一个版本，另一版转后续评估
- 乙班凭交班号续办；重投原访谈不重复签收
- 草稿不可送档、已确认干预才可送档；护理端仍可补送未入档关怀
- 关怀页与健康档案两个入口数据一致
"""
from __future__ import annotations


class TestFilingHappyPath:
    """正常送档：已确认干预 → 回执 → 复核。"""

    def test_confirmed_care_filing_generates_unique_receipt(self, client, seed_store):
        resp = client.post("/api/mental-filing/submit", params={
            "care_id": 1, "shift": "甲班", "operator": "护理员-甲",
            "signer": "护理员-甲", "note": "当天访谈送档"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["filed"] is True
        assert data["filing_no"].startswith("RCV-")
        assert data["receipt"]["signature"].startswith("SIG-")

    def test_draft_care_cannot_be_filed(self, client, seed_store):
        # 先把已确认的记录改回草稿不可行，改用新建草稿
        created = client.post("/api/mental_care", json={"values": {
            "对象": "测试老人", "评估工具": "GDS-15", "主要情绪": "正常",
            "干预方式": "观察"}}).json()
        draft_id = created["entry"]["id"]
        resp = client.post("/api/mental-filing/submit", params={
            "care_id": draft_id, "shift": "甲班", "operator": "护理员-甲"})
        data = resp.json()
        assert data["ok"] is False
        assert "草稿" in data["message"]

    def test_health_file_records_receipt_and_enters_review(self, client, seed_store):
        filing = client.post("/api/mental-filing/submit", params={
            "care_id": 1, "shift": "甲班", "operator": "护理员-甲"}).json()
        filing_no = filing["filing_no"]

        # 健康档案备注含回执
        hf = client.get("/api/health_file?size=200").json()["items"]
        linked = [h for h in hf if h.get("关联老人ID") == 8]
        assert any(filing_no in str(h.get("备注说明", "")) for h in linked)

        # 档案侧复核受理列表出现该回执，状态为复核中
        reviews = client.get("/api/mental-filing/reviews/list").json()["items"]
        mine = [r for r in reviews if r["filing_no"] == filing_no]
        assert len(mine) == 1
        assert mine[0]["status"] == "复核中"

    def test_care_view_reflects_actual_filing_result(self, client, seed_store):
        client.post("/api/mental-filing/submit", params={
            "care_id": 1, "shift": "甲班", "operator": "护理员-甲"})
        views = client.get("/api/mental-filing/care/views").json()
        confirmed = {v["care_id"]: v for v in views["confirmed"]}
        assert confirmed[1]["filed"] is True
        assert confirmed[1]["filing_no"].startswith("RCV-")
        # 草稿与已确认分开
        assert all(v["care_status"] != "已确认" for v in views["drafts"])
        assert all(v["care_status"] == "已确认" for v in views["confirmed"])


class TestHandoverLossRecovery:
    """写入后模拟交接丢失，两个班次分别恢复送档。"""

    def _lost_filing(self, client):
        resp = client.post("/api/mental-filing/submit", params={
            "care_id": 1, "shift": "甲班", "operator": "护理员-甲",
            "handover_no": "HD-20261130-01", "simulate_loss": True})
        return resp.json()

    def test_simulated_loss_has_no_receipt_and_remains_pending(self, client, seed_store):
        data = self._lost_filing(client)
        assert data["ok"] is False
        assert data["filed"] is False
        assert data["status"] == "待送档"
        receipt = client.get(f"/api/mental-filing/{data['filing_id']}/receipt").json()
        assert receipt["ok"] is False
        assert receipt["filed"] is False

    def test_recover_filing_after_loss_generates_receipt(self, client, seed_store):
        lost = self._lost_filing(client)
        rec = client.post(f"/api/mental-filing/{lost['filing_id']}/recover",
                          params={"shift": "甲班", "operator": "护理员-甲"}).json()
        assert rec["ok"] is True
        assert rec["filed"] is True
        assert rec["filing_no"].startswith("RCV-")

    def test_two_shifts_recover_but_only_one_valid_receipt(self, client, seed_store):
        lost = self._lost_filing(client)
        fid = lost["filing_id"]

        # 乙班已经重发一次（恢复成功）
        yi = client.post(f"/api/mental-filing/{fid}/recover", params={
            "shift": "乙班", "operator": "护理员-乙",
            "handover_no": "HD-20261130-01"}).json()
        assert yi["ok"] is True
        receipt_no = yi["filing_no"]

        # 甲班又重复提交（首次送档接口）→ 拒绝新建，引导恢复
        dup_submit = client.post("/api/mental-filing/submit", params={
            "care_id": 1, "shift": "甲班", "operator": "护理员-甲"}).json()
        assert dup_submit["ok"] is False
        assert dup_submit["duplicate"] is True

        # 甲班再走恢复 → 幂等，复用同一回执
        jia = client.post(f"/api/mental-filing/{fid}/recover", params={
            "shift": "甲班", "operator": "护理员-甲"}).json()
        assert jia["ok"] is True
        assert jia["idempotent"] is True
        assert jia["filing_no"] == receipt_no

        # 全局只有这一份送档单、一份回执
        filings = client.get("/api/mental-filing").json()["items"]
        assert len(filings) == 1
        receipts = {f["filing_no"] for f in filings if f["filing_no"]}
        assert receipts == {receipt_no}

    def test_continue_by_handover_number(self, client, seed_store):
        lost = self._lost_filing(client)
        rec = client.post("/api/mental-filing/continue-handover", params={
            "handover_no": "HD-20261130-01", "shift": "乙班",
            "operator": "护理员-乙"}).json()
        assert rec["ok"] is True
        assert rec["filing_id"] == lost["filing_id"]
        assert rec["filed"] is True

    def test_repeated_recovery_attempts_do_not_inflate_abnormal_count(self, client, seed_store):
        # care_id=1 冯秀珍，主要情绪=抑郁 → 异常关怀
        lost = self._lost_filing(client)
        fid = lost["filing_id"]
        # 多次失败恢复
        for _ in range(2):
            r = client.post(f"/api/mental-filing/{fid}/recover", params={
                "shift": "乙班", "operator": "护理员-乙",
                "simulate_loss": True}).json()
            assert r["filed"] is False
        # 成功恢复
        client.post(f"/api/mental-filing/{fid}/recover", params={
            "shift": "乙班", "operator": "护理员-乙"})
        # 再重复补送两次
        for _ in range(2):
            client.post(f"/api/mental-filing/{fid}/recover", params={
                "shift": "甲班", "operator": "护理员-甲"})

        metrics = client.get("/api/mental-filing/metrics/abnormal").json()
        assert metrics["abnormal_interview_count"] == 1
        assert metrics["abnormal_filed_count"] == 1
        # 送档尝试有多条，但异常计数不随之增长
        assert metrics["total_filing_attempts"] >= 4

    def test_resubmit_original_interview_no_duplicate_signoff(self, client, seed_store):
        """重投原访谈：再次首次送档 + 再次恢复，签收都不重复。"""
        lost = self._lost_filing(client)
        fid = lost["filing_id"]
        first = client.post(f"/api/mental-filing/{fid}/recover", params={
            "shift": "乙班", "operator": "护理员-乙"}).json()
        # 重投原访谈（模拟客户端重新发起）
        re_submit = client.post("/api/mental-filing/submit", params={
            "care_id": 1, "shift": "甲班", "operator": "护理员-甲"}).json()
        assert re_submit["ok"] is False
        re_recover = client.post(f"/api/mental-filing/{fid}/recover", params={
            "shift": "甲班", "operator": "护理员-甲"}).json()
        assert re_recover["filing_no"] == first["filing_no"]

        detail = client.get(f"/api/mental-filing/{fid}/detail").json()
        assert detail["unique_receipt"] == first["filing_no"]


class TestCorrectionAndReview:
    """初版/更正版签名并存，复核签发采信一版、另一版转后续评估。"""

    def _filed_with_correction(self, client):
        # 甲的评估已受理初版（先入档）
        filing = client.post("/api/mental-filing/submit", params={
            "care_id": 1, "shift": "甲班", "operator": "护理员-甲",
            "signer": "护理员-甲", "note": "初版"}).json()
        fid = filing["filing_id"]
        # 档案已收当天访谈签字版，来访人随即补签一处更正；乙交班也收到更正
        corr = client.post(f"/api/mental-filing/{fid}/correction", params={
            "signer": "来访人-冯秀珍", "shift": "乙班",
            "corrected_mood": "焦虑", "corrected_intervention": "每周2次心理咨询",
            "handover_no": "HD-20261130-02", "note": "来访人补签更正"}).json()
        return fid, filing, corr

    def test_correction_keeps_both_versions_with_signatures(self, client, seed_store):
        fid, filing, corr = self._filed_with_correction(client)
        assert corr["ok"] is True
        assert corr["active_version"] == "v2"
        detail = client.get(f"/api/mental-filing/{fid}/detail").json()["filing"]
        versions = detail["versions"]
        assert [v["version"] for v in versions] == ["v1", "v2"]
        assert all(v["signature"].startswith("SIG-") for v in versions)
        # 原访谈内容未被改成新一轮
        care = client.get("/api/mental_care/1").json()
        assert care["主要情绪"] == "抑郁"
        assert detail["interview_key"] == filing["interview_key"]

    def test_correction_does_not_change_receipt_number(self, client, seed_store):
        fid, filing, _ = self._filed_with_correction(client)
        receipt = client.get(f"/api/mental-filing/{fid}/receipt").json()["receipt"]
        assert receipt["filing_no"] == filing["filing_no"]
        assert receipt["active_version"] == "v2"

    def test_review_accepts_one_version_defers_other(self, client, seed_store):
        fid, _, _ = self._filed_with_correction(client)
        review = client.post(f"/api/mental-filing/{fid}/review", params={
            "accepted_version": "v2", "reviewer": "健康管理师-王",
            "handover_no": "HD-20261130-02"}).json()
        assert review["ok"] is True
        assert review["accepted_version"] == "v2"
        assert review["deferred_versions"] == ["v1"]

        archive = client.get("/api/mental-filing/reviews/list").json()["items"]
        mine = [r for r in archive if r["filing_id"] == fid][0]
        assert mine["status"] == "复核已签发"
        assert mine["accepted_version"] == "v2"
        assert mine["deferred_version"] == "v1"

    def test_review_cannot_issue_without_receipt(self, client, seed_store):
        lost = client.post("/api/mental-filing/submit", params={
            "care_id": 1, "shift": "甲班", "operator": "护理员-甲",
            "simulate_loss": True}).json()
        resp = client.post(f"/api/mental-filing/{lost['filing_id']}/review").json()
        assert resp["ok"] is False
        assert "回执" in resp["message"]

    def test_review_cannot_issue_twice(self, client, seed_store):
        fid, _, _ = self._filed_with_correction(client)
        client.post(f"/api/mental-filing/{fid}/review", params={"accepted_version": "v2"})
        again = client.post(f"/api/mental-filing/{fid}/review",
                            params={"accepted_version": "v1"}).json()
        assert again["ok"] is False
        assert again["already_issued"] is True

    def test_interleaved_correction_and_review_issue(self, client, seed_store):
        """更正与复核签发交错：先签发初版受理，再到更正，签发只采信一轮一版。"""
        filing = client.post("/api/mental-filing/submit", params={
            "care_id": 2, "shift": "甲班", "operator": "护理员-甲",
            "signer": "护理员-甲"}).json()
        fid = filing["filing_id"]
        # 先基于初版签发
        first_review = client.post(f"/api/mental-filing/{fid}/review", params={
            "accepted_version": "v1", "reviewer": "健康管理师-张"}).json()
        assert first_review["ok"] is True
        # 签发后再补更正：版本仍留存，但不能再次签发
        corr = client.post(f"/api/mental-filing/{fid}/correction", params={
            "signer": "来访人-王秀英", "shift": "乙班",
            "corrected_mood": "正常", "note": "补字更正"}).json()
        assert corr["ok"] is True
        again = client.post(f"/api/mental-filing/{fid}/review").json()
        assert again["ok"] is False
        detail = client.get(f"/api/mental-filing/{fid}/detail").json()
        assert detail["filing"]["accepted_version"] == "v1"
        assert [v["version"] for v in detail["filing"]["versions"]] == ["v1", "v2"]


class TestCrossInterviewsNotLinked:
    """复核只认这位老人这一轮的有效干预，同名/同工具不作为关联依据。"""

    def test_same_elder_same_tool_two_interviews_have_separate_receipts(self, client, seed_store):
        # care 1：老人8 冯秀珍，GDS-15，第一轮访谈
        f1 = client.post("/api/mental-filing/submit", params={
            "care_id": 1, "shift": "甲班", "operator": "护理员-甲"}).json()
        # 通过业务接口给同一位老人再做一轮、且用同一评估工具 GDS-15
        second = client.post("/api/business/record-mental-care", params={
            "elder_id": 8, "assessment_tool": "GDS-15",
            "mood": "焦虑", "intervention": "随访咨询"}).json()
        assert second["ok"] is True
        care2_id = second["mental_care_id"]
        # 业务接口默认建草稿，先确认干预才允许送档
        confirmed = client.post(f"/api/mental_care/{care2_id}/actions",
                                json={"action": "记录关怀"}).json()
        assert confirmed["entry"]["status"] == "已确认"

        f2 = client.post("/api/mental-filing/submit", params={
            "care_id": care2_id, "shift": "乙班", "operator": "护理员-乙"}).json()
        assert f2["ok"] is True
        # 同老人、同评估工具，但访谈键与回执相互独立，不被当作同一轮
        assert f1["interview_key"] != f2["interview_key"]
        assert f1["filing_no"] != f2["filing_no"]

        reviews = client.get("/api/mental-filing/reviews/list").json()["items"]
        filing_nos = {r["filing_no"] for r in reviews}
        assert filing_nos == {f1["filing_no"], f2["filing_no"]}
        # 各自复核独立，采信不串轮
        r1 = client.post(f"/api/mental-filing/{f1['filing_id']}/review",
                         params={"accepted_version": "v1"}).json()
        r2 = client.post(f"/api/mental-filing/{f2['filing_id']}/review",
                         params={"accepted_version": "v1"}).json()
        assert r1["ok"] is True and r2["ok"] is True
        assert r1["filing_no"] != r2["filing_no"]

    def test_nurse_can_still_recover_unfiled_while_other_is_in_review(self, client, seed_store):
        # 一份已入档在复核，另一份断线未入档，护理端仍可补送
        filed = client.post("/api/mental-filing/submit", params={
            "care_id": 1, "shift": "甲班", "operator": "护理员-甲"}).json()
        lost = client.post("/api/mental-filing/submit", params={
            "care_id": 3, "shift": "甲班", "operator": "护理员-甲",
            "simulate_loss": True}).json()
        assert filed["ok"] is True and lost["ok"] is False

        rec = client.post(f"/api/mental-filing/{lost['filing_id']}/recover", params={
            "shift": "乙班", "operator": "护理员-乙"}).json()
        assert rec["ok"] is True
        # 已在复核的那份不受影响
        reviews = client.get("/api/mental-filing/reviews/list").json()["items"]
        assert {r["filing_no"] for r in reviews} == {filed["filing_no"], rec["filing_no"]}


class TestTwoEntriesConsistency:
    """关怀页与健康档案两个入口显示一致。"""

    def test_both_entries_show_same_filing_status(self, client, seed_store):
        lost = client.post("/api/mental-filing/submit", params={
            "care_id": 1, "shift": "甲班", "operator": "护理员-甲",
            "simulate_loss": True}).json()
        fid = lost["filing_id"]

        # 恢复前：关怀页显示未入档，档案侧无该回执
        views_before = client.get("/api/mental-filing/care/views").json()
        v_before = next(v for v in views_before["confirmed"] if v["care_id"] == 1)
        assert v_before["filed"] is False
        reviews_before = client.get("/api/mental-filing/reviews/list").json()["items"]
        assert all(r["id"] != fid for r in reviews_before)

        # 乙班恢复
        client.post(f"/api/mental-filing/{fid}/recover", params={
            "shift": "乙班", "operator": "护理员-乙",
            "handover_no": "HD-X-01"})

        # 恢复后：两个入口同源一致
        views_after = client.get("/api/mental-filing/care/views").json()
        v_after = next(v for v in views_after["confirmed"] if v["care_id"] == 1)
        assert v_after["filed"] is True
        reviews_after = client.get("/api/mental-filing/reviews/list").json()["items"]
        r_after = next(r for r in reviews_after if r["filing_id"] == fid)
        assert r_after["filing_no"] == v_after["filing_no"]
        assert r_after["status"] == "复核中"
