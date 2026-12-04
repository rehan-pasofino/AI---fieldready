import { apiDelete, apiGet, apiPost, apiPostStream, apiUpload } from './api'
import type { ApiEnvelope, StreamHandlers } from './api'

export interface SopGenMessage {
  role: 'user' | 'assistant'
  content: string
}

export interface SopGenRecord {
  id: string
  title: string
  created_at: string
  docx_filename: string
  published_doc_id: string | null
}

/** The `done` frame of /generate: a finished SOP or a clarifying question. */
export type GenerateDone =
  | { kind: 'clarify'; message: string; options: string[] }
  | { kind: 'sop'; sop_md: string; record: SopGenRecord }

// Exact first-turn wrapper from the Lovable app — the prompt was tuned on it.
export const TRANSCRIPT_PREFIX =
  'Here is the meeting transcript. Generate the SOP per the rules.\n\n---TRANSCRIPT---\n'

export function streamGenerate(
  transcript: string,
  messages: SopGenMessage[],
  handlers: StreamHandlers<GenerateDone>,
): Promise<void> {
  return apiPostStream<GenerateDone>(
    '/api/sop-generator/generate',
    { transcript, messages },
    handlers,
  )
}

export function extractTranscript(file: File): Promise<ApiEnvelope<{ text: string }>> {
  const form = new FormData()
  form.append('file', file)
  return apiUpload<{ text: string }>('/api/sop-generator/extract-transcript', form)
}

export function listHistory(): Promise<ApiEnvelope<SopGenRecord[]>> {
  return apiGet<SopGenRecord[]>('/api/sop-generator/history')
}

export function publishSop(
  id: string,
): Promise<ApiEnvelope<{ document_id: string; title: string; already_published: boolean }>> {
  return apiPost(`/api/sop-generator/${id}/publish`)
}

export function deleteSop(id: string): Promise<ApiEnvelope<{ deleted: string }>> {
  return apiDelete(`/api/sop-generator/${id}`)
}

export function docxUrl(id: string): string {
  return `/api/sop-generator/${id}/docx`
}
