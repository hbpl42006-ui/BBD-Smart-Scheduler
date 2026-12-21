import { apiClient } from './client';

export type Scope = 'all' | 'department' | 'faculty';
export type Audience = { scope: Scope; department_ids: string[]; faculty_ids: string[] };
export type BroadcastOptions = {
  departments: { id: string; name: string }[];
  faculty: { id: string; name: string; employee_code: string; department: string; has_email: boolean }[];
  subject_prefix: string; test_mode: boolean;
};
export type Preview = { recipient_count: number; skipped: { name: string; employee_code: string; reason: string }[]; recipients: { name: string; email: string }[] };
export type BroadcastSummary = {
  id: string; subject: string; status: 'draft' | 'sending' | 'done' | 'failed'; total_count: number; sent_count: number;
  failed_count: number; pending_count: number; skipped_count: number; created_at: string; created_by: string;
};
export type BroadcastDetail = BroadcastSummary & {
  body: string; skipped: Preview['skipped'];
  recipients: { id: number; name: string; email: string; status: 'pending' | 'sent' | 'failed'; error: string; sent_at: string | null }[];
};

export const broadcastOptions = async () => (await apiClient.get<BroadcastOptions>('/broadcasts/options/')).data;
export const previewBroadcast = async (audience: Audience) => (await apiClient.post<Preview>('/broadcasts/preview/', audience)).data;
export const sendBroadcast = async (subject: string, body: string, audience: Audience) =>
  (await apiClient.post<BroadcastSummary>('/broadcasts/', { subject, body, ...audience, confirmed: true })).data;
export const listBroadcasts = async () => (await apiClient.get<BroadcastSummary[]>('/broadcasts/')).data;
export const getBroadcast = async (id: string) => (await apiClient.get<BroadcastDetail>(`/broadcasts/${id}/`)).data;
export const retryFailedBroadcast = async (id: string) => (await apiClient.post<BroadcastSummary>(`/broadcasts/${id}/retry-failed/`)).data;
