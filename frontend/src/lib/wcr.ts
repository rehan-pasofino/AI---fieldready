/** WCR — Weekly Client Report types + API calls (admin-only, /api/wcr). */

import { apiDelete, apiGet, apiPatch, apiPost, apiPut, apiUpload } from './api'

export interface WcrContact {
  title: string
  name: string
  phone: string
  email: string
}

/** Client contact — name shows on the PDF header, email lands in the report
 * email's To line. */
export interface WcrClient {
  name: string
  email: string
}

export interface WcrProjectSummary {
  id: string
  name: string
  number: string
  initials: string
  pm_name: string
  has_sync: boolean
  milestones_tagged: number
  last_generated: string | null
  n_tasks: number
  n_done: number
  next_milestone: { date: string; label: string } | null
  delay_days: number
}

export interface WcrTask {
  id: number
  name: string
  duration_days: number | null
  start: string | null
  finish: string | null
  predecessors: string
  pct_complete: number
  is_summary: boolean
  parent_id: number | null
  baseline_finish: string | null
}

/** task_id null = manual milestone (no schedule task backs it); orig_date
 * then carries its date. */
export interface WcrMilestoneTag {
  task_id: number | null
  label: string
  orig_date: string | null
}

export interface WcrSyncInfo {
  id: string
  synced_at: string
  source: string
  filename: string
  is_baseline: boolean
  n_tasks: number
  n_done: number
  stale_summaries: WcrStaleSummary[]
}

export interface WcrStaleSummary {
  id: number
  name: string
  finish: string
  should_be: string
}

export interface WcrProjectDetail {
  id: string
  name: string
  number: string
  initials: string
  clients: WcrClient[]
  /** Extra report-email recipients (join client emails in the To line) */
  distribution: string[]
  team: { pe: WcrContact; pm: WcrContact; super: WcrContact }
  lookahead_days: number
  milestone_tags: WcrMilestoneTag[]
  milestone_actuals: Record<string, string>
  latest_sync: WcrSyncInfo | null
  /** The original (contract) schedule — freezes milestone "Orig. Sched" dates */
  baseline_sync: WcrBaselineInfo | null
  week_ending: string
}

export interface WcrBaselineInfo {
  id: string
  filename: string
  synced_at: string
  n_tasks: number
}

export interface WcrTaskLine {
  text: string
  source: number | 'user'
  detail?: string
  checked: boolean
  removed: boolean
}

export interface WcrNeededItem {
  text: string
  urgent: boolean
}

export interface WcrPhoto {
  file: string
  caption: string
}

export interface WcrReportDoc {
  id: string
  week_ending: string
  /** First day of the report period (custom PM-set date, else end − 6) */
  week_start: string
  status: string
  current_week: WcrTaskLine[]
  upcoming_week: WcrTaskLine[]
  needed_from_client: WcrNeededItem[]
  narrative: string
  photos: WcrPhoto[]
  include_schedule: boolean
  include_pictures: boolean
  overrides: Record<string, string>
  pdf_files: Record<string, string>
  delay_log: WcrDelayEntry[]
  change_orders: WcrChangeOrder[]
  /** Present when status === 'generated' — restores the wizard's final step
   * (PDF + email draft) without demanding a re-generate. */
  generated?: {
    filename: string
    email: { to: string[]; cc: string[]; subject: string }
  }
}

export interface WcrDelayEntry {
  id: string
  desc: string
  dates: string
  days: number
  kind: 'weather' | 'other'
  week_ending: string
}

export interface WcrChangeOrder {
  id: string
  desc: string
  cost: string
  approved: string
  source: string
}

export interface WcrAccessUser {
  id: string
  name: string
  email: string
}

export interface WcrProjectAccess {
  creator: WcrAccessUser | null
  granted: { user_id: string; name: string; email: string; granted_at: string }[]
  candidates: WcrAccessUser[]
}

export interface WcrSyncResult {
  sync_id: string
  is_baseline: boolean
  n_tasks: number
  n_done: number
  stale_summaries: WcrStaleSummary[]
  moved_milestones: { label: string; from: string; to: string; days: number }[]
  report_id: string
  week_ending: string
}

export interface WcrGateCheck {
  key: string
  status: 'pass' | 'fail' | 'warn' | 'overridden'
  title: string
  detail: string
  fix: null | {
    type: 'confirm_actual' | 'log_delay' | 'tag_turnover'
    task_id?: number
    label?: string
    date?: string
    days?: number
  }
  override_reason?: string
}

export interface WcrGateResult {
  checks: WcrGateCheck[]
  blocked: boolean
  unresolved: number
}

export interface WcrGenerateResult {
  filename: string
  renderer: 'v1' | 'v2'
  /** Absent when restored from a previous session (size isn't persisted) */
  bytes?: number
  email: { to: string[]; cc: string[]; subject: string }
}

export interface WcrHistoryReport {
  id: string
  week_ending: string
  status: string
  generated_at: string | null
  pdf_files: string[]
}

export interface WcrHistorySync {
  id: string
  synced_at: string
  filename: string
  source: string
  is_baseline: boolean
  n_tasks: number
  has_file: boolean
}

export interface WcrHistory {
  reports: WcrHistoryReport[]
  syncs: WcrHistorySync[]
}

export interface WcrArchiveRow {
  id: string
  project_id: string
  project_name: string
  project_number: string
  initials: string
  week_ending: string
  status: string
  generated_at: string | null
  pdf_files: string[]
}

export interface WcrStats {
  week_ending: string
  active_projects: number
  due_this_week: number
  generated_this_week: number
  needs_setup: number
  delay_days_weather: number
  delay_days_other: number
  reports_generated_total: number
}

// ---------------------------------------------------------------- calls
export const wcrApi = {
  listProjects: (archived = false) =>
    apiGet<WcrProjectSummary[]>(`/api/wcr/projects${archived ? '?archived=true' : ''}`),
  getStats: () => apiGet<WcrStats>('/api/wcr/stats'),
  /** Mark complete — leaves the active list; past reports stay in the archive. */
  archiveProject: (id: string) =>
    apiPost<{ id: string; is_active: boolean }>(`/api/wcr/projects/${id}/archive`),
  reactivateProject: (id: string) =>
    apiPost<{ id: string; is_active: boolean }>(`/api/wcr/projects/${id}/reactivate`),
  createProject: (body: unknown) => apiPost<{ id: string }>('/api/wcr/projects', body),
  getProject: (id: string) => apiGet<WcrProjectDetail>(`/api/wcr/projects/${id}`),
  getTasks: (id: string) => apiGet<WcrTask[]>(`/api/wcr/projects/${id}/tasks`),
  sync: (id: string, file: File, weekEnding: string) => {
    const form = new FormData()
    form.append('file', file)
    return apiUpload<WcrSyncResult>(
      `/api/wcr/projects/${id}/sync?week_ending=${weekEnding}`, form,
    )
  },
  updateProject: (id: string, body: unknown) =>
    apiPatch<{ updated: string[] }>(`/api/wcr/projects/${id}`, body),
  /** Upload the original (contract) schedule — re-freezes milestone
   * "Orig. Sched" dates from it (overwrites prior values). */
  uploadBaseline: (id: string, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return apiUpload<{
      baseline_sync: WcrBaselineInfo
      milestone_tags: WcrMilestoneTag[]
      refroze: boolean
    }>(`/api/wcr/projects/${id}/baseline`, form)
  },
  /** Undo a bad upload — only the most recent sync is removable. */
  deleteSync: (id: string, syncId: string) =>
    apiDelete<{ deleted: boolean; latest_sync: WcrSyncInfo | null }>(
      `/api/wcr/projects/${id}/syncs/${syncId}`,
    ),
  setMilestones: (
    id: string,
    tags: { task_id: number | null; label: string; orig_date?: string | null }[],
  ) =>
    apiPut<{ tags: WcrMilestoneTag[] }>(`/api/wcr/projects/${id}/milestones`, { tags }),
  addDelay: (id: string, weekEnding: string, body: unknown) =>
    apiPost(`/api/wcr/projects/${id}/delays?week_ending=${weekEnding}`, body),
  updateDelay: (id: string, delayId: string, body: unknown) =>
    apiPatch(`/api/wcr/projects/${id}/delays/${delayId}`, body),
  deleteDelay: (id: string, delayId: string) =>
    apiDelete(`/api/wcr/projects/${id}/delays/${delayId}`),
  addChangeOrder: (id: string, body: unknown) =>
    apiPost(`/api/wcr/projects/${id}/change-orders`, body),
  updateChangeOrder: (id: string, coId: string, body: unknown) =>
    apiPatch(`/api/wcr/projects/${id}/change-orders/${coId}`, body),
  deleteChangeOrder: (id: string, coId: string) =>
    apiDelete(`/api/wcr/projects/${id}/change-orders/${coId}`),
  getAccess: (id: string) =>
    apiGet<WcrProjectAccess>(`/api/wcr/projects/${id}/access`),
  grantAccess: (id: string, userId: string) =>
    apiPost(`/api/wcr/projects/${id}/access`, { user_id: userId }),
  revokeAccess: (id: string, userId: string) =>
    apiDelete(`/api/wcr/projects/${id}/access/${userId}`),
  recordActual: (id: string, taskId: number, date: string) =>
    apiPost(`/api/wcr/projects/${id}/actuals`, { task_id: taskId, date }),
  /** Without weekEnding the backend returns the working draft (follows
   * PM-re-dated drafts); with it, exact get-or-create for that week. */
  getReport: (id: string, weekEnding?: string) =>
    apiGet<WcrReportDoc>(
      `/api/wcr/projects/${id}/report${weekEnding ? `?week_ending=${weekEnding}` : ''}`,
    ),
  patchReport: (reportId: string, body: unknown) =>
    apiPatch(`/api/wcr/reports/${reportId}`, body),
  addPhoto: (reportId: string, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return apiUpload<{ photos: WcrPhoto[] }>(`/api/wcr/reports/${reportId}/photos`, form)
  },
  removePhoto: (reportId: string, index: number) =>
    apiDelete<{ photos: WcrPhoto[] }>(`/api/wcr/reports/${reportId}/photos/${index}`),
  photoUrl: (reportId: string, file: string) =>
    `/api/wcr/reports/${reportId}/photos/${file.split('/').pop()}`,
  runGate: (reportId: string) =>
    apiGet<WcrGateResult>(`/api/wcr/reports/${reportId}/gate`),
  override: (reportId: string, key: string, reason: string) =>
    apiPost(`/api/wcr/reports/${reportId}/override`, { key, reason }),
  generate: (reportId: string, renderer: 'v1' | 'v2') =>
    apiPost<WcrGenerateResult>(`/api/wcr/reports/${reportId}/generate`, { renderer }),
  pdfUrl: (reportId: string, renderer: string, inline = true) =>
    `/api/wcr/reports/${reportId}/pdf/${renderer}${inline ? '?inline=1' : ''}`,
  /** .eml Outlook draft with the Redesigned PDF attached (X-Unsent) */
  emlUrl: (reportId: string) => `/api/wcr/reports/${reportId}/eml`,
  getHistory: (projectId: string) =>
    apiGet<WcrHistory>(`/api/wcr/projects/${projectId}/history`),
  listReports: (limit = 20, offset = 0) =>
    apiGet<WcrArchiveRow[]>(`/api/wcr/reports?limit=${limit}&offset=${offset}`),
  syncFileUrl: (syncId: string) => `/api/wcr/syncs/${syncId}/file`,
}

/** "2026-08-20" → "8/20/26" (display) */
export function fmtShort(iso: string | null | undefined): string {
  if (!iso) return '—'
  const [y, m, d] = iso.split('-').map(Number)
  return `${m}/${d}/${String(y).slice(2)}`
}

/** "2026-08-20" → "8/20/2026" */
export function fmtLong(iso: string | null | undefined): string {
  if (!iso) return '—'
  const [y, m, d] = iso.split('-').map(Number)
  return `${m}/${d}/${y}`
}
