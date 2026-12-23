import { apiClient } from './client';

export type MailOptions = {
  test_mode: boolean; redirect_to: string; message: string; configured: boolean; per_minute: number;
  faculty: { id: string; name: string; has_email: boolean }[];
  version: { id: string; version_no: number; label: string; semester: string };
};
export type MailChoice = { faculty_ids: string[] | null; include_empty: boolean; resend_all: boolean };
export type MailPreview = { will_send: number; already_sent: number; version: string; skipped: { name: string; employee_code: string; reason: string }[]; test_mode: boolean; message: string };
export type MailRow = { id: string; faculty: string; email: string; status: 'pending' | 'sent' | 'failed' | 'skipped'; reason: string; error: string; attempts: number };
export type MailStatus = { version: string; counts: Record<'pending' | 'sent' | 'failed' | 'skipped', number>; total: number; rows: MailRow[] };

export const mailOptions = () => apiClient.get<MailOptions>('/timetable-mail/options/').then(r => r.data);
export const previewMail = (choice: MailChoice) => apiClient.post<MailPreview>('/timetable-mail/preview/', choice).then(r => r.data);
export const sendMail = (choice: MailChoice) => apiClient.post<{ queued: number; started: boolean }>('/timetable-mail/send/', choice).then(r => r.data);
export const testMail = (faculty_id: string) => apiClient.post<{ sent_to: string; faculty: string }>('/timetable-mail/test/', { faculty_id }).then(r => r.data);
export const mailStatus = () => apiClient.get<MailStatus>('/timetable-mail/status/').then(r => r.data);
export const retryFailedMail = () => apiClient.post('/timetable-mail/retry-failed/', {}).then(r => r.data);
