'use client';
import { useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import Link from 'next/link';
import { AdminLayout } from '@/components/layout/AdminLayout';
import { Header } from '@/components/layout/Header';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { schedulingApi, Version } from '@/lib/api/scheduling';
import { me } from '@/lib/api/auth';
import { apiClient } from '@/lib/api/client';
import { canGenerateTimetable, Role } from '@/lib/permissions';
import { formatDateTime, localizeTimes } from '@/lib/time';
import { ChangeNoticePanel, ChangeNoticeResult } from '@/components/ChangeNoticePanel';

const reviewers = ['SUPER_ADMIN', 'ACADEMIC_ADMIN', 'HOD_OR_DEAN_APPROVER'];
const publishers = ['SUPER_ADMIN', 'ACADEMIC_ADMIN'];
const apiError = (error: unknown) => (error as { response?: { data?: { detail?: string } } }).response?.data?.detail || 'The requested action failed.';

export default function Page() {
  const { id } = useParams<{ id: string }>();
  const [versions, setVersions] = useState<Version[]>([]);
  const [role, setRole] = useState<Role>();
  const [error, setError] = useState('');
  const [publishing, setPublishing] = useState<Version>();
  const [notifyFaculty, setNotifyFaculty] = useState(true);
  const [published, setPublished] = useState('');
  // Straight from the server: the shared list cache would keep showing the status from before Approve or Publish.
  const load = async () => { const { data } = await apiClient.get<Version[] | { results?: Version[] }>(`/timetables/${id}/versions/`); setVersions(Array.isArray(data) ? data : data.results ?? []); };
  useEffect(() => {
    void (async () => {
      try {
        const [loadedVersions, user] = await Promise.all([schedulingApi.listVersions(id), me()]);
        setVersions(loadedVersions);
        setRole(user.role as Role);
      } catch {
        setError('Unable to load versions.');
      }
    })();
  }, [id]);
  const action = async (version: Version, path: string, body?: Record<string, string>) => { try { await apiClient.post(`/versions/${version.id}/${path}/`, body); await load(); } catch (requestError: unknown) { setError(apiError(requestError)); } };
  const submitVersion = async (version: Version) => {
    const url = `/versions/${version.id}/submit-for-approval/`;
    console.log('[VERSION SUBMIT]', { versionNumber: version.version_no, versionId: version.id, status: version.status, url });
    try { await apiClient.post(url); await load(); } catch (requestError: unknown) { setError(apiError(requestError)); }
  };
  const publishVersion = async (version: Version) => {
    try {
      await apiClient.post(`/versions/${version.id}/publish/`, { notify_faculty: notifyFaculty });
      setPublishing(undefined); setPublished(version.id); await load();
    } catch (requestError: unknown) { setError(apiError(requestError)); }
  };
  const createDraft = async (version: Version) => { if (!window.confirm(`Create New Draft?\n\nA new editable draft will be created from Version ${version.version_no}. The published version will remain unchanged.`)) return; try { const response = await apiClient.post<Version>(`/versions/${version.id}/create-draft/`); await load(); window.alert(`Version ${response.data.version_no} draft created successfully.`); } catch (requestError: unknown) { setError(apiError(requestError)); } };
  return <AdminLayout><Header title="Timetable Versions" /><main className="p-3 sm:p-5 md:p-8"><div className="mb-4 flex items-center justify-between"><div><h1 className="text-2xl font-semibold">Versions</h1><p className="text-sm text-slate-500">Source versions and lifecycle history.</p></div><div className="flex gap-2">{canGenerateTimetable(role) && <Link href={`/timetables/${id}/generate`}><Button>Generate Timetable</Button></Link>}<Link href={`/timetables/${id}/compare`}><Button variant="outline">Compare Versions</Button></Link></div></div><Card><CardHeader><CardTitle>Version history</CardTitle></CardHeader><CardContent>{error && <p className="mb-3 rounded bg-red-50 p-3 text-red-700">{error}</p>}{published && <div className="mb-3"><ChangeNoticeResult versionId={published} /></div>}{publishing && <div className="mb-4 space-y-3 rounded-lg border border-blue-200 bg-blue-50/40 p-3"><p className="font-medium">Publish v{publishing.version_no}</p><ChangeNoticePanel versionId={publishing.id} notify={notifyFaculty} onNotifyChange={setNotifyFaculty} superAdmin={role === 'SUPER_ADMIN'} /><div className="flex gap-2"><Button size="sm" onClick={() => void publishVersion(publishing)}>Publish v{publishing.version_no} now</Button><Button size="sm" variant="outline" onClick={() => setPublishing(undefined)}>Cancel</Button></div></div>}<div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr className="border-b">{['Version', 'Status', 'Created At', 'Entries', 'Submitted', 'Approved', 'Published', 'Actions'].map(label => <th key={label} className="p-3">{label}</th>)}</tr></thead><tbody>{versions.map(version => <tr key={version.id} className="border-b"><td className="p-3">v{version.version_no}</td><td className="p-3">{version.status.replace('_', ' ')}</td><td className="p-3">{formatDateTime(version.created_at)}</td><td className="p-3">{version.entry_count}</td><td className="p-3">{version.submitted_at ? 'Yes' : '—'}</td><td className="p-3">{version.approved_at ? 'Yes' : '—'}</td><td className="p-3">{version.published_at ? 'Yes' : '—'}</td><td className="flex flex-wrap gap-2 p-3"><Link href={`/timetables/${id}/builder?version=${version.id}`}><Button size="sm" variant="outline">{version.status === 'DRAFT' ? 'Open Builder' : 'View'}</Button></Link><Link href={`/timetables/${id}/compare?from=${version.id}`}><Button size="sm" variant="outline">Compare</Button></Link><Link href={`/timetables/${id}/versions/${version.id}/history`}><Button size="sm" variant="outline">History</Button></Link>{role && version.status === 'DRAFT' && canGenerateTimetable(role) && <Button size="sm" onClick={() => void submitVersion(version)}>Submit</Button>}{role && version.status === 'IN_REVIEW' && reviewers.includes(role) && <><Button size="sm" onClick={() => void action(version, 'approve')}>Approve</Button><Button size="sm" variant="outline" onClick={() => { const reason = window.prompt('Reason for rejection'); if (reason?.trim()) void action(version, 'reject', { reason }); }}>Reject</Button></>}{role && version.status === 'APPROVED' && publishers.includes(role) && <Button size="sm" onClick={() => { setPublished(''); setNotifyFaculty(true); setPublishing(version); }}>Publish</Button>}{role && version.status === 'PUBLISHED' && canGenerateTimetable(role) && <Button size="sm" onClick={() => void createDraft(version)}>Create New Draft</Button>}</td></tr>)}</tbody></table></div></CardContent></Card></main></AdminLayout>;
}
