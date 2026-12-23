'use client';

export type PdfSource = 'live' | 'draft';

export function PdfSourceSelect({ value, onChange }: { value: PdfSource; onChange: (value: PdfSource) => void }) {
  return <label className="flex items-center gap-2 text-sm text-slate-600">PDF from
    <select className="h-9 rounded-lg border border-slate-300 bg-white px-2 text-sm text-slate-900" value={value} onChange={event => onChange(event.target.value as PdfSource)}>
      <option value="live">Live (published)</option>
      <option value="draft">Latest draft</option>
    </select>
  </label>;
}

/** The file name the server chose (it contains the version), or a fallback. */
export function pdfFileName(headers: Record<string, unknown>, fallback: string) {
  const match = /filename="?([^";]+)"?/i.exec(String(headers['content-disposition'] ?? ''));
  return match ? match[1] : fallback;
}

export async function pdfErrorMessage(error: unknown, fallback: string) {
  const data = (error as { response?: { data?: unknown } }).response?.data;
  try {
    const body = data instanceof Blob ? JSON.parse(await data.text()) : data;
    if (body && typeof (body as { detail?: unknown }).detail === 'string') return (body as { detail: string }).detail;
  } catch { /* not JSON */ }
  return fallback;
}
