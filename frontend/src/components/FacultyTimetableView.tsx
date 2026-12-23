'use client';

import { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import { Button } from '@/components/ui/button';
import { FacultyTimetableSheet } from '@/components/FacultyTimetableSheet';
import { FacultyPageResponse, Source, fetchFacultyPage, fetchFacultyPdf } from '@/lib/api/facultyTimetable';
import { pdfFileName } from '@/components/PdfSourceSelect';

const select = 'h-9 rounded-lg border border-slate-300 bg-white px-2 text-sm text-slate-900';

async function problemText(error: unknown) {
  if (axios.isAxiosError(error)) {
    const data = error.response?.data as unknown;
    try {
      const body = (data instanceof Blob ? JSON.parse(await data.text()) : data) as { code?: string; detail?: string } | undefined;
      if (body?.code === 'FACULTY_PROFILE_NOT_LINKED') return 'Your account is not linked to a faculty record, contact the Timetable Coordinator.';
      if (body?.detail) return body.detail;
    } catch { /* not JSON */ }
  }
  return 'The timetable could not be loaded.';
}

/** One faculty timetable with Download PDF and Print. `facultyId` is a faculty id, or 'me' for the signed in faculty.
 *  Only admins may choose the latest draft; the server refuses it for faculty. */
export function FacultyTimetableView({ facultyId, allowDraft = false }: { facultyId: string | 'me'; allowDraft?: boolean }) {
  const [source, setSource] = useState<Source>('live');
  const [data, setData] = useState<FacultyPageResponse>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    fetchFacultyPage(facultyId, source)
      .then(result => { if (active) { setData(result); setError(''); } })
      .catch(async reason => { if (active) { setData(undefined); setError(await problemText(reason)); } });
    return () => { active = false; };
  }, [facultyId, source]);

  const download = useCallback(async () => {
    setBusy(true);
    try {
      const response = await fetchFacultyPdf(facultyId, source);
      const url = URL.createObjectURL(response.data);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = pdfFileName(response.headers as Record<string, unknown>, 'Faculty_Timetable.pdf');
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (reason) { setError(await problemText(reason)); } finally { setBusy(false); }
  }, [facultyId, source]);

  return (
    <div className="space-y-3">
      <div className="no-print flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          {allowDraft && <label className="flex items-center gap-2 text-sm text-slate-600">Show
            <select className={select} value={source} onChange={event => setSource(event.target.value as Source)}>
              <option value="live">Live (published)</option><option value="draft">Latest draft</option>
            </select></label>}
          {data && <span className={`rounded-full px-3 py-1 text-xs font-medium ${data.version.is_live ? 'bg-green-100 text-green-800' : 'bg-amber-100 text-amber-900'}`}>{data.version.label}</span>}
        </div>
        {data && <div className="flex gap-2">
          <Button type="button" variant="outline" onClick={download} disabled={busy}>{busy ? 'Preparing…' : 'Download PDF'}</Button>
          <Button type="button" onClick={() => window.print()}>Print</Button>
        </div>}
      </div>
      {error && <p role="alert" className="rounded-lg bg-amber-50 p-4 text-sm text-amber-900">{error}</p>}
      {data && <FacultyTimetableSheet page={data.page} />}
    </div>
  );
}
