/** Shared state + actions for the weekly-report wizard.
 *
 * WcrReportView owns one instance and `provide`s it; step components `inject`.
 * (Compound-component pattern: parent owns state, children consume via context.)
 */

import { computed, reactive, type InjectionKey } from 'vue'

import { useToastStore } from '../../stores/toasts'
import {
  wcrApi,
  type WcrGateResult,
  type WcrProjectDetail,
  type WcrReportDoc,
  type WcrSyncResult,
  type WcrTask,
  type WcrTaskLine,
} from '../../lib/wcr'

export interface WcrWizard {
  state: {
    project: WcrProjectDetail | null
    tasks: WcrTask[]
    report: WcrReportDoc | null
    gate: WcrGateResult | null
    lastSync: WcrSyncResult | null
    step: number
    unlocked: number
    busy: boolean
    error: string
  }
  weekEnding: () => string
  hasTurnover: () => boolean
  go: (n: number) => void
  unlockThrough: (n: number) => void
  load: (projectId: string) => Promise<void>
  updateProject: (fields: Record<string, unknown>) => Promise<boolean>
  updateDates: (weekStart: string, weekEnding: string) => Promise<boolean>
  startNextReport: (weekStart: string, weekEnding: string) => Promise<boolean>
  syncSchedule: (file: File) => Promise<void>
  removeSync: () => Promise<void>
  uploadBaseline: (file: File) => Promise<void>
  saveMilestones: (
    tags: { task_id: number | null; label: string; orig_date?: string | null }[],
  ) => Promise<void>
  saveLines: (key: 'current_week' | 'upcoming_week', lines: WcrTaskLine[]) => Promise<void>
  patchDoc: (fields: Record<string, unknown>) => Promise<void>
  addDelay: (body: { descr: string; dates: string; days: number; kind: string }) => Promise<boolean>
  updateDelay: (
    delayId: string,
    body: { descr: string; dates: string; days: number; kind: string },
  ) => Promise<boolean>
  deleteDelay: (delayId: string) => Promise<void>
  addChangeOrder: (body: { descr: string; cost: string; approved: string }) => Promise<boolean>
  updateChangeOrder: (
    coId: string,
    body: { descr: string; cost: string; approved: string },
  ) => Promise<boolean>
  deleteChangeOrder: (coId: string) => Promise<void>
  recordActual: (taskId: number, date: string) => Promise<void>
  addPhotos: (files: FileList | File[]) => Promise<void>
  removePhoto: (index: number) => Promise<void>
  refreshGate: () => Promise<void>
  overrideCheck: (key: string, reason: string) => Promise<void>
  refreshReport: () => Promise<void>
}

export const WCR_WIZARD: InjectionKey<WcrWizard> = Symbol('wcr-wizard')

export function createWcrWizard(): WcrWizard {
  const toasts = useToastStore()
  const state = reactive<WcrWizard['state']>({
    project: null, tasks: [], report: null, gate: null, lastSync: null,
    step: 1, unlocked: 1, busy: false, error: '',
  })

  const projectId = computed(() => state.project?.id ?? '')
  const weekEnding = () => state.report?.week_ending ?? state.project?.week_ending ?? ''

  const hasTurnover = () =>
    (state.project?.milestone_tags ?? []).some(
      (t) => t.label.trim().toLowerCase() === 'turnover',
    )

  function go(n: number) {
    if (n <= state.unlocked) state.step = n
  }
  function unlockThrough(n: number) {
    state.unlocked = Math.max(state.unlocked, n)
  }

  /** Recompute how far the wizard opens. A synced project WITHOUT a Turnover
   * milestone stays locked at step 1 until one is tagged (or entered
   * manually) — the report is built around that date. An already-generated
   * week always opens through step 5 (its PDF must stay reachable). */
  function applyUnlock() {
    if (state.report?.status === 'generated') {
      state.unlocked = 5
    } else if (state.project?.latest_sync) {
      state.unlocked = hasTurnover() ? 4 : 1
    } else {
      state.unlocked = 1
    }
    if (state.step > state.unlocked) state.step = state.unlocked
  }

  async function load(id: string) {
    state.busy = true
    const proj = await wcrApi.getProject(id)
    if (!proj.success || !proj.data) {
      state.error = proj.error ?? 'Could not load the project'
      state.busy = false
      return
    }
    state.project = proj.data
    if (proj.data.latest_sync) {
      // No explicit week: the backend returns the working draft, which
      // follows PM-re-dated drafts instead of spawning a fresh Friday row
      const [tasks, report] = await Promise.all([
        wcrApi.getTasks(id),
        wcrApi.getReport(id),
      ])
      state.tasks = tasks.data ?? []
      state.report = report.data ?? null
    }
    applyUnlock()
    state.busy = false
  }

  async function updateProject(fields: Record<string, unknown>): Promise<boolean> {
    const res = await wcrApi.updateProject(projectId.value, fields)
    if (!res.success) {
      toasts.error(res.error ?? 'Could not save the project')
      return false
    }
    const proj = await wcrApi.getProject(projectId.value)
    if (proj.data) state.project = proj.data
    toasts.success('Project details saved')
    return true
  }

  async function refreshReport() {
    if (!projectId.value) return
    const res = await wcrApi.getReport(projectId.value, weekEnding())
    if (res.success && res.data) state.report = res.data
  }

  async function updateDates(weekStart: string, weekEnding: string): Promise<boolean> {
    if (!state.report) return false
    const res = await wcrApi.patchReport(state.report.id, {
      week_start: weekStart, week_ending: weekEnding,
    })
    if (!res.success) {
      toasts.error(res.error ?? 'Could not change the report dates')
      return false
    }
    // Re-fetch WITHOUT the old weekEnding() — chasing the stale end date
    // would recreate the just-abandoned week's row
    const report = await wcrApi.getReport(projectId.value)
    if (report.success && report.data) state.report = report.data
    toasts.success('Report dates updated')
    return true
  }

  /** After a week's report is generated, begin the next one: get-or-create
   * the draft for the chosen end date, apply the custom start, and put the
   * wizard back at step 1 (sync the new week's schedule). */
  async function startNextReport(weekStart: string, weekEnding: string): Promise<boolean> {
    const res = await wcrApi.getReport(projectId.value, weekEnding)
    if (!res.success || !res.data) {
      toasts.error(res.error ?? 'Could not start the next report')
      return false
    }
    if (res.data.status === 'generated') {
      toasts.error(`A report ending ${weekEnding} is already generated on this project`)
      return false
    }
    state.report = res.data
    if (res.data.week_start !== weekStart) {
      const patched = await wcrApi.patchReport(res.data.id, { week_start: weekStart })
      if (patched.success) {
        const fresh = await wcrApi.getReport(projectId.value, weekEnding)
        if (fresh.success && fresh.data) state.report = fresh.data
      }
    }
    applyUnlock()
    state.step = 1
    toasts.success("New report started — sync this week's schedule")
    return true
  }

  async function syncSchedule(file: File) {
    state.busy = true
    const res = await wcrApi.sync(projectId.value, file, weekEnding() || state.project!.week_ending)
    state.busy = false
    if (!res.success || !res.data) {
      toasts.error(res.error ?? 'Could not read that schedule file')
      return
    }
    state.lastSync = res.data
    const [proj, tasks] = await Promise.all([
      wcrApi.getProject(projectId.value),
      wcrApi.getTasks(projectId.value),
    ])
    if (proj.data) state.project = proj.data
    state.tasks = tasks.data ?? []
    await refreshReport()
    applyUnlock()
    toasts.success(`Schedule synced — ${res.data.n_tasks} tasks read`)
  }

  /** Undo the last schedule upload (backend allows latest-only). The project
   * falls back to the previous sync — or to 'needs setup' if it was the only
   * one — ready for the corrected file. */
  async function removeSync() {
    const syncId = state.project?.latest_sync?.id
    if (!syncId) return
    state.busy = true
    const res = await wcrApi.deleteSync(projectId.value, syncId)
    if (!res.success) {
      state.busy = false
      toasts.error(res.error ?? 'Could not remove the schedule file')
      return
    }
    state.lastSync = null
    const proj = await wcrApi.getProject(projectId.value)
    if (proj.data) state.project = proj.data
    if (proj.data?.latest_sync) {
      const tasks = await wcrApi.getTasks(projectId.value)
      state.tasks = tasks.data ?? []
      await refreshReport()
    } else {
      state.tasks = []
    }
    applyUnlock()
    state.busy = false
    toasts.success(
      proj.data?.latest_sync
        ? 'Schedule removed — showing the previous sync'
        : 'Schedule removed — upload the corrected file',
    )
  }

  /** Upload the original (contract) schedule — milestone "Orig. Sched"
   * dates re-freeze from it (overwrite); the current-week view is untouched. */
  async function uploadBaseline(file: File) {
    state.busy = true
    const res = await wcrApi.uploadBaseline(projectId.value, file)
    state.busy = false
    if (!res.success || !res.data) {
      toasts.error(res.error ?? 'Could not read that schedule file')
      return
    }
    const proj = await wcrApi.getProject(projectId.value)
    if (proj.data) state.project = proj.data
    applyUnlock()
    toasts.success(
      res.data.refroze
        ? 'Baseline saved — original milestone dates now follow it'
        : 'Baseline saved',
    )
  }

  async function saveMilestones(
    tags: { task_id: number | null; label: string; orig_date?: string | null }[],
  ) {
    const res = await wcrApi.setMilestones(projectId.value, tags)
    if (res.success) {
      const proj = await wcrApi.getProject(projectId.value)
      if (proj.data) state.project = proj.data
      applyUnlock()
      toasts.success(`${tags.length} milestone${tags.length === 1 ? '' : 's'} saved`)
    } else {
      toasts.error(res.error ?? 'Could not save milestones')
    }
  }

  async function saveLines(key: 'current_week' | 'upcoming_week', lines: WcrTaskLine[]) {
    if (!state.report) return
    state.report[key] = lines
    await wcrApi.patchReport(state.report.id, { [key]: lines })
  }

  async function patchDoc(fields: Record<string, unknown>) {
    if (!state.report) return
    Object.assign(state.report, fields)
    await wcrApi.patchReport(state.report.id, fields)
  }

  async function addDelay(body: { descr: string; dates: string; days: number; kind: string }) {
    const res = await wcrApi.addDelay(projectId.value, weekEnding(), body)
    if (res.success) {
      await refreshReport()
      toasts.success(`Delay logged — ${body.days} day(s), ${body.kind}`)
      return true
    }
    toasts.error(res.error ?? 'Could not log the delay')
    return false
  }

  async function updateDelay(
    delayId: string,
    body: { descr: string; dates: string; days: number; kind: string },
  ) {
    const res = await wcrApi.updateDelay(projectId.value, delayId, body)
    if (res.success) {
      await refreshReport()
      toasts.success('Delay entry updated')
      return true
    }
    toasts.error(res.error ?? 'Could not update the delay')
    return false
  }

  async function deleteDelay(delayId: string) {
    const res = await wcrApi.deleteDelay(projectId.value, delayId)
    if (res.success) {
      await refreshReport()
      toasts.success('Delay entry removed')
    } else {
      toasts.error(res.error ?? 'Could not remove the delay')
    }
  }

  async function addChangeOrder(body: { descr: string; cost: string; approved: string }) {
    const res = await wcrApi.addChangeOrder(projectId.value, body)
    if (res.success) {
      await refreshReport()
      return true
    }
    toasts.error(res.error ?? 'Could not add the change order')
    return false
  }

  async function updateChangeOrder(
    coId: string,
    body: { descr: string; cost: string; approved: string },
  ) {
    const res = await wcrApi.updateChangeOrder(projectId.value, coId, body)
    if (res.success) {
      await refreshReport()
      toasts.success('Change order updated')
      return true
    }
    toasts.error(res.error ?? 'Could not update the change order')
    return false
  }

  async function deleteChangeOrder(coId: string) {
    const res = await wcrApi.deleteChangeOrder(projectId.value, coId)
    if (res.success) {
      await refreshReport()
      toasts.success('Change order removed')
    } else {
      toasts.error(res.error ?? 'Could not remove the change order')
    }
  }

  async function recordActual(taskId: number, date: string) {
    const res = await wcrApi.recordActual(projectId.value, taskId, date)
    if (res.success) {
      const proj = await wcrApi.getProject(projectId.value)
      if (proj.data) state.project = proj.data
      toasts.success('Actual recorded — milestone reads as done')
    }
  }

  async function addPhotos(files: FileList | File[]) {
    if (!state.report) return
    for (const file of Array.from(files)) {
      const res = await wcrApi.addPhoto(state.report.id, file)
      if (res.success && res.data) state.report.photos = res.data.photos
      else toasts.error(res.error ?? `Could not add ${file.name}`)
    }
  }

  async function removePhoto(index: number) {
    if (!state.report) return
    const res = await wcrApi.removePhoto(state.report.id, index)
    if (res.success && res.data) state.report.photos = res.data.photos
  }

  async function refreshGate() {
    if (!state.report) return
    const res = await wcrApi.runGate(state.report.id)
    if (res.success && res.data) state.gate = res.data
  }

  async function overrideCheck(key: string, reason: string) {
    if (!state.report) return
    const res = await wcrApi.override(state.report.id, key, reason)
    if (res.success) {
      toasts.success('Override recorded')
      await refreshGate()
    } else {
      toasts.error(res.error ?? 'Could not record the override')
    }
  }

  return {
    state, weekEnding, hasTurnover, go, unlockThrough, load, updateProject,
    updateDates, startNextReport, syncSchedule, removeSync, uploadBaseline,
    saveMilestones, saveLines, patchDoc,
    addDelay, updateDelay, deleteDelay,
    addChangeOrder, updateChangeOrder, deleteChangeOrder,
    recordActual, addPhotos, removePhoto, refreshGate, overrideCheck,
    refreshReport,
  }
}
