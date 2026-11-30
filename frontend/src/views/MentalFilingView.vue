<template>
  <section class="page mental-filing-page">
    <header class="page-head">
      <div>
        <h2>心理关怀送档恢复</h2>
        <p class="page-desc">
          护理端送档与健康档案复核同源：同一次访谈只产生一份有效入档回执，
          断线/交接丢失后可恢复补送，重交不增加异常关怀计数。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" data-testid="refresh" @click="reloadAll">刷新同步</button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">送档单总数</span>
        <strong class="stat-value">{{ filings.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待送档（可恢复）</span>
        <strong class="stat-value">{{ pendingCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已入档回执</span>
        <strong class="stat-value">{{ filedCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">异常关怀（按访谈计一次）</span>
        <strong class="stat-value">{{ metrics.abnormal_interview_count ?? 0 }}</strong>
      </article>
    </div>

    <p v-if="message" class="page-foot" :class="{ 'error-text': !lastOk }">{{ message }}</p>

    <!-- 操作区：首次送档 / 交班号续办 -->
    <div class="analysis-form">
      <label>
        关怀记录ID
        <input v-model.number="submitForm.care_id" data-testid="submit-care-id" type="number" placeholder="如 1" />
      </label>
      <label>
        班次
        <select v-model="submitForm.shift" data-testid="submit-shift">
          <option>甲班</option>
          <option>乙班</option>
        </select>
      </label>
      <label>
        护理员
        <input v-model="submitForm.operator" data-testid="submit-operator" placeholder="操作护理员" />
      </label>
      <label>
        交班号
        <input v-model="submitForm.handover_no" data-testid="submit-handover" placeholder="可选" />
      </label>
      <label class="check-line">
        <input v-model="submitForm.simulate_loss" data-testid="submit-loss" type="checkbox" />
        模拟交接丢失
      </label>
      <button class="btn primary" data-testid="btn-submit" type="button" @click="onSubmit">送档</button>
      <button class="btn" data-testid="btn-handover" type="button" @click="onContinueHandover">
        凭交班号续办
      </button>
    </div>

    <!-- 关怀页视图：草稿 / 已确认分开，回显实际入档结果 -->
    <h3>关怀页（与档案同步的实际入档结果）</h3>
    <div class="two-col">
      <div>
        <h4 class="col-title">确认前草稿（不可送档）</h4>
        <table class="data-table">
          <thead>
            <tr><th>编号</th><th>对象</th><th>情绪</th><th>状态</th></tr>
          </thead>
          <tbody>
            <tr v-for="row in careViews.drafts" :key="`d-${row.care_id}`">
              <td>{{ row.登记编号 }}</td>
              <td>{{ row.对象 }}</td>
              <td>{{ row.主要情绪 }}</td>
              <td>{{ row.care_status }}</td>
            </tr>
            <tr v-if="!careViews.drafts.length">
              <td colspan="4" class="empty-state">暂无草稿</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div>
        <h4 class="col-title">已确认干预（可送档/补送）</h4>
        <table class="data-table">
          <thead>
            <tr><th>编号</th><th>对象</th><th>入档状态</th><th>回执号</th><th>生效版本</th></tr>
          </thead>
          <tbody>
            <tr v-for="row in careViews.confirmed" :key="`c-${row.care_id}`" :data-testid="`care-row-${row.care_id}`">
              <td>{{ row.登记编号 }}</td>
              <td>{{ row.对象 }}</td>
              <td>
                <span class="tag" :class="row.filed ? 'tag-ok' : 'tag-pending'">
                  {{ row.filed ? row.filing_status : '待送档' }}
                </span>
              </td>
              <td>{{ row.filing_no || '—' }}</td>
              <td>{{ row.active_version || row.生效版本 }}</td>
            </tr>
            <tr v-if="!careViews.confirmed.length">
              <td colspan="5" class="empty-state">暂无已确认干预</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 送档单列表：恢复 / 更正 / 复核 / 回执 -->
    <h3>送档单与干预入档回执</h3>
    <table class="data-table">
      <thead>
        <tr>
          <th>ID</th><th>访谈键</th><th>老人</th><th>评估工具</th><th>班次</th>
          <th>送档状态</th><th>回执号</th><th>版本</th><th>尝试</th><th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in filings" :key="row.id" :data-testid="`filing-row-${row.id}`">
          <td>{{ row.id }}</td>
          <td>{{ row.interview_key }}</td>
          <td>{{ row.elder_name }}</td>
          <td>{{ row.assessment_tool }}</td>
          <td>{{ row.created_shift }}→{{ row.current_shift }}</td>
          <td>
            <span class="tag" :class="statusTagClass(row.status)">{{ row.status }}</span>
            <span v-if="row.abnormal_interview" class="tag tag-abn">异常</span>
          </td>
          <td>{{ row.filing_no || '—' }}</td>
          <td>{{ row.active_version }}<template v-if="row.accepted_version"> / 采信{{ row.accepted_version }}</template></td>
          <td>{{ row.attempts.length }}</td>
          <td class="row-actions">
            <button class="link" data-testid="recover" type="button" @click="onRecover(row)">恢复送档</button>
            <button class="link" data-testid="correction" type="button" @click="openCorrection(row)">更正</button>
            <button class="link" data-testid="review" type="button" @click="openReview(row)">复核签发</button>
            <button class="link" data-testid="receipt" type="button" @click="onReceipt(row)">查回执</button>
            <button class="link" data-testid="detail" type="button" @click="onDetail(row)">详情</button>
          </td>
        </tr>
        <tr v-if="!filings.length">
          <td colspan="10" class="empty-state">暂无送档单，可在上方对已确认关怀发起送档</td>
        </tr>
      </tbody>
    </table>

    <!-- 健康档案复核入口：与关怀页同源 -->
    <h3>健康档案 · 照护复核受理</h3>
    <table class="data-table">
      <thead>
        <tr><th>受理ID</th><th>回执号</th><th>访谈键</th><th>老人</th><th>复核状态</th><th>采信版本</th><th>转后续评估</th><th>交班号</th></tr>
      </thead>
      <tbody>
        <tr v-for="r in reviews" :key="r.id" :data-testid="`review-row-${r.id}`">
          <td>{{ r.id }}</td>
          <td>{{ r.filing_no }}</td>
          <td>{{ r.interview_key }}</td>
          <td>{{ r.elder_name }}</td>
          <td><span class="tag" :class="statusTagClass(r.status)">{{ r.status }}</span></td>
          <td>{{ r.accepted_version || '—' }}</td>
          <td>{{ r.deferred_version || '—' }}</td>
          <td>{{ r.handover_no || '—' }}</td>
        </tr>
        <tr v-if="!reviews.length">
          <td colspan="8" class="empty-state">档案尚未受理任何关怀复核（以入档回执为准）</td>
        </tr>
      </tbody>
    </table>

    <!-- 更正弹窗 -->
    <div v-if="correctionModal.open" class="modal-backdrop" data-testid="correction-modal">
      <form class="modal" @submit.prevent="onCorrectionSubmit">
        <h3>追加更正版（不改写原访谈）</h3>
        <p class="page-desc">送档单 #{{ correctionModal.filingId }}，当前版本 {{ correctionModal.activeVersion }}</p>
        <label class="create-field"><span>补签人</span>
          <input v-model="correctionModal.signer" data-testid="corr-signer" required />
        </label>
        <label class="create-field"><span>签名班次</span>
          <select v-model="correctionModal.shift" data-testid="corr-shift">
            <option>甲班</option><option>乙班</option>
          </select>
        </label>
        <label class="create-field"><span>更正后主要情绪（留空沿用）</span>
          <input v-model="correctionModal.corrected_mood" data-testid="corr-mood" />
        </label>
        <label class="create-field"><span>更正后干预方式（留空沿用）</span>
          <input v-model="correctionModal.corrected_intervention" data-testid="corr-intervention" />
        </label>
        <label class="create-field"><span>交班号</span>
          <input v-model="correctionModal.handover_no" data-testid="corr-handover" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="correctionModal.open = false">取消</button>
          <button class="btn primary" data-testid="corr-submit" type="submit">签名留存更正版</button>
        </div>
      </form>
    </div>

    <!-- 复核签发弹窗 -->
    <div v-if="reviewModal.open" class="modal-backdrop" data-testid="review-modal">
      <form class="modal" @submit.prevent="onReviewSubmit">
        <h3>照护复核签发</h3>
        <p class="page-desc">送档单 #{{ reviewModal.filingId }}，只采信本轮一个有效版本，另一版转后续评估。</p>
        <label class="create-field"><span>采信版本</span>
          <select v-model="reviewModal.accepted_version" data-testid="review-version">
            <option v-for="v in reviewModal.versions" :key="v" :value="v">{{ v }}</option>
          </select>
        </label>
        <label class="create-field"><span>复核签发人</span>
          <input v-model="reviewModal.reviewer" data-testid="review-reviewer" placeholder="健康管理师" />
        </label>
        <label class="create-field"><span>交班号</span>
          <input v-model="reviewModal.handover_no" data-testid="review-handover" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="reviewModal.open = false">取消</button>
          <button class="btn primary" data-testid="review-submit" type="submit">签发复核</button>
        </div>
      </form>
    </div>

    <!-- 详情/回执弹窗 -->
    <div v-if="detailModal.open" class="modal-backdrop" data-testid="detail-modal">
      <div class="modal">
        <h3>{{ detailModal.title }}</h3>
        <pre class="detail-pre">{{ detailModal.body }}</pre>
        <div class="page-actions">
          <button class="btn primary" type="button" @click="detailModal.open = false">关闭</button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span>送档尝试合计 {{ metrics.total_filing_attempts ?? 0 }} 次，异常计数不随重交增长</span>
      <span v-if="message" :class="{ 'error-text': !lastOk }">{{ message }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  mentalFilingApi,
  type AbnormalMetrics,
  type CareViewRow,
  type FilingRow,
  type ReviewRow,
} from '@/api/mental-filing'

const filings = ref<FilingRow[]>([])
const reviews = ref<ReviewRow[]>([])
const metrics = ref<Partial<AbnormalMetrics>>({})
const careViews = ref<{ drafts: CareViewRow[]; confirmed: CareViewRow[] }>({ drafts: [], confirmed: [] })
const message = ref('')
const lastOk = ref(true)

const submitForm = reactive({
  care_id: 1,
  shift: '甲班',
  operator: '',
  handover_no: '',
  simulate_loss: false,
})

const correctionModal = reactive({
  open: false,
  filingId: 0,
  activeVersion: '',
  signer: '',
  shift: '乙班',
  corrected_mood: '',
  corrected_intervention: '',
  handover_no: '',
})

const reviewModal = reactive({
  open: false,
  filingId: 0,
  accepted_version: '',
  versions: [] as string[],
  reviewer: '',
  handover_no: '',
})

const detailModal = reactive({ open: false, title: '', body: '' })

const pendingCount = computed(() => filings.value.filter((f) => f.status === '待送档').length)
const filedCount = computed(() => filings.value.filter((f) => f.filing_no).length)

function statusTagClass(status: string): string {
  if (status === '已入档' || status === '复核中') return 'tag-ok'
  if (status === '复核已签发') return 'tag-done'
  return 'tag-pending'
}

function notify(ok: boolean, text: string) {
  lastOk.value = ok
  message.value = text
}

async function reloadAll() {
  try {
    const [filingData, viewData, reviewData, metricData] = await Promise.all([
      mentalFilingApi.listFilings(),
      mentalFilingApi.careViews(),
      mentalFilingApi.reviewList(),
      mentalFilingApi.abnormalMetrics(),
    ])
    filings.value = filingData.items
    careViews.value = { drafts: viewData.drafts, confirmed: viewData.confirmed }
    reviews.value = reviewData.items
    metrics.value = metricData
  } catch (error) {
    notify(false, error instanceof Error ? error.message : '数据加载失败')
  }
}

async function handle(result: Promise<Record<string, unknown>>, successText: string) {
  try {
    const data = await result
    const ok = Boolean(data.ok)
    notify(ok, ok ? successText : String(data.message ?? '操作失败'))
    await reloadAll()
  } catch (error) {
    notify(false, error instanceof Error ? error.message : '请求失败')
  }
}

function onSubmit() {
  void handle(
    mentalFilingApi.submit({ ...submitForm }),
    '送档完成，若成功可在回执列查看唯一回执号',
  )
}

function onContinueHandover() {
  if (!submitForm.handover_no) {
    notify(false, '凭交班号续办需填写交班号')
    return
  }
  void handle(
    mentalFilingApi.continueByHandover({
      handover_no: submitForm.handover_no,
      shift: submitForm.shift,
      operator: submitForm.operator,
    }),
    '交班号续办完成',
  )
}

function onRecover(row: FilingRow) {
  void handle(
    mentalFilingApi.recover(row.id, {
      shift: submitForm.shift,
      operator: submitForm.operator || '护理员',
      handover_no: row.handover_no,
    }),
    `恢复送档完成（送档单 #${row.id}）`,
  )
}

function openCorrection(row: FilingRow) {
  correctionModal.open = true
  correctionModal.filingId = row.id
  correctionModal.activeVersion = row.active_version
  correctionModal.signer = ''
  correctionModal.corrected_mood = ''
  correctionModal.corrected_intervention = ''
  correctionModal.handover_no = row.handover_no
}

function onCorrectionSubmit() {
  correctionModal.open = false
  void handle(
    mentalFilingApi.correction(correctionModal.filingId, { ...correctionModal, open: undefined }),
    '更正版已签名留存，原访谈内容不变',
  )
}

function openReview(row: FilingRow) {
  reviewModal.open = true
  reviewModal.filingId = row.id
  reviewModal.versions = row.versions.map((v) => v.version)
  reviewModal.accepted_version = row.active_version
  reviewModal.reviewer = ''
  reviewModal.handover_no = row.handover_no
}

function onReviewSubmit() {
  reviewModal.open = false
  void handle(
    mentalFilingApi.review(reviewModal.filingId, {
      accepted_version: reviewModal.accepted_version,
      reviewer: reviewModal.reviewer,
      handover_no: reviewModal.handover_no,
    }),
    '复核已签发',
  )
}

async function onReceipt(row: FilingRow) {
  try {
    const data = await mentalFilingApi.receipt(row.id)
    detailModal.open = true
    detailModal.title = `干预入档回执 · 送档单 #${row.id}`
    detailModal.body = JSON.stringify(data, null, 2)
  } catch (error) {
    notify(false, error instanceof Error ? error.message : '回执查询失败')
  }
}

async function onDetail(row: FilingRow) {
  try {
    const data = await mentalFilingApi.detail(row.id)
    detailModal.open = true
    detailModal.title = `送档单详情 #${row.id}（唯一回执 ${data.unique_receipt || '未生成'}）`
    detailModal.body = JSON.stringify(data, null, 2)
  } catch (error) {
    notify(false, error instanceof Error ? error.message : '详情查询失败')
  }
}

onMounted(reloadAll)
</script>

<style scoped>
.two-col {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
  margin-bottom: 16px;
}
.col-title {
  margin: 6px 0;
  font-size: 14px;
}
.tag {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 10px;
  font-size: 12px;
  white-space: nowrap;
}
.tag-ok {
  background: #dcfae6;
  color: #067647;
}
.tag-done {
  background: #e0e7ff;
  color: #3538cd;
}
.tag-pending {
  background: #fef3c7;
  color: #b45309;
}
.tag-abn {
  background: #fee4e2;
  color: #b42318;
  margin-left: 4px;
}
.check-line {
  flex-direction: row !important;
  align-items: center;
  gap: 6px;
}
.check-line input {
  width: auto;
}
.detail-pre {
  max-height: 60vh;
  overflow: auto;
  background: #1e293b;
  color: #e2e8f0;
  border-radius: 6px;
  padding: 12px;
  font-size: 12px;
}
h3 {
  margin: 18px 0 8px;
  font-size: 15px;
}
</style>
