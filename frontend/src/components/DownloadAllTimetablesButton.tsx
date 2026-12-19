'use client';

import { useEffect, useState } from 'react';
import { Download } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { apiClient } from '@/lib/api/client';
import { me } from '@/lib/api/auth';

const ALLOWED_ROLES = ['SUPER_ADMIN', 'HOD_OR_DEAN_APPROVER', 'TIMETABLE_COORDINATOR'];

export function DownloadAllTimetablesButton() {
  const [allowed, setAllowed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => { me().then(user => setAllowed(ALLOWED_ROLES.includes(user.role))).catch(() => setAllowed(false)); }, []);

  const download = async () => {
    setBusy(true); setError('');
    try {
      const response = await apiClient.get<Blob>('/section-timetables/all-pdf/', { responseType: 'blob', timeout: 120000 });
      const url = URL.createObjectURL(response.data);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = 'All_Section_Timetables_Even_Sem.pdf';
      anchor.click();
      URL.revokeObjectURL(url);
    } catch { setError('The timetables PDF could not be downloaded.'); }
    finally { setBusy(false); }
  };

  if (!allowed) return null;
  return <div className="flex flex-col items-end gap-1">
    <Button onClick={() => void download()} disabled={busy}><Download className="mr-2 h-4 w-4"/>{busy ? 'Preparing PDF...' : 'Download All Timetables (PDF)'}</Button>
    {error && <p role="alert" className="text-xs text-red-700">{error}</p>}
  </div>;
}
