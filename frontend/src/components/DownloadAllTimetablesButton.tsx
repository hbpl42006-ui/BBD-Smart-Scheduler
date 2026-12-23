'use client';

import { useEffect, useState } from 'react';
import { Download } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { apiClient } from '@/lib/api/client';
import { me } from '@/lib/api/auth';
import { PdfSource, PdfSourceSelect, pdfErrorMessage, pdfFileName } from '@/components/PdfSourceSelect';

const ALLOWED_ROLES = ['SUPER_ADMIN', 'HOD_OR_DEAN_APPROVER', 'TIMETABLE_COORDINATOR'];

// `source` comes from the page when it shows one shared choice; alone, the button shows its own.
export function DownloadAllTimetablesButton({ source: given }: { source?: PdfSource }) {
  const [own, setOwn] = useState<PdfSource>('live');
  const source = given ?? own;
  const [allowed, setAllowed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => { me().then(user => setAllowed(ALLOWED_ROLES.includes(user.role))).catch(() => setAllowed(false)); }, []);

  const download = async () => {
    setBusy(true); setError('');
    try {
      const response = await apiClient.get<Blob>('/section-timetables/all-pdf/', { params: { source }, responseType: 'blob', timeout: 120000 });
      const url = URL.createObjectURL(response.data);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = pdfFileName(response.headers as Record<string, unknown>, `Timetables_${source === 'draft' ? 'Draft' : 'Live'}.pdf`);
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (reason) { setError(await pdfErrorMessage(reason, 'The timetables PDF could not be downloaded.')); }
    finally { setBusy(false); }
  };

  if (!allowed) return null;
  return <div className="flex flex-col items-end gap-1">
    {given === undefined && <PdfSourceSelect value={own} onChange={setOwn} />}
    <Button onClick={() => void download()} disabled={busy}><Download className="mr-2 h-4 w-4"/>{busy ? 'Preparing PDF...' : 'Download All Timetables (PDF)'}</Button>
    {error && <p role="alert" className="text-xs text-red-700">{error}</p>}
  </div>;
}
