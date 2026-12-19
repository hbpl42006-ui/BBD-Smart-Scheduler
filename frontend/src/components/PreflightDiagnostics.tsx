'use client';

import { useState } from 'react';
import Link from 'next/link';
import type { GenerationPreflightResult, GenerationPreflightError } from '@/lib/api/scheduling';

const entryLabel = (entry?: GenerationPreflightError['entry_1']) => entry ? `${entry.section} / ${entry.course}` : '—';

export function PreflightDiagnostics({ result }: { result: GenerationPreflightResult }) {
  const [showAll, setShowAll] = useState(false);
  const [showWeeklyOffMappings, setShowWeeklyOffMappings] = useState(false);
  const errors = result.errors ?? [];
  const count = (code: string) => errors.filter(error => error.code === code).length;
  const patterns = errors.filter(error => error.code === 'INVALID_SESSION_PATTERN');
  const clashes = errors.filter(error => error.code?.startsWith('LOCKED_'));
  const other = errors.filter(error => error.code !== 'INVALID_SESSION_PATTERN' && !error.code?.startsWith('LOCKED_'));
  const capacity = errors.filter(error => error.code === 'SECTION_WEEKLY_CAPACITY_EXCEEDED');
  const facultyCapacity = errors.filter(error => error.code === 'FACULTY_DAILY_CAPACITY_INSUFFICIENT');
  const limit = showAll ? undefined : 20;
  const retainedLabel = result.mode === 'REBUILD_UNLOCKED' ? 'Locked' : 'Preserved';
  return <div className="mt-4 space-y-4 text-sm">
    <p className={result.valid ? 'font-semibold text-green-700' : 'font-semibold text-red-700'}>{result.valid ? 'Preflight passed' : 'Preflight failed'}</p>
    {(capacity.length > 0 || facultyCapacity.length > 0) && <section className="rounded border border-amber-300 bg-amber-50 p-3 text-amber-950">
      <h3 className="font-semibold">Academic capacity decisions required</h3>
      <p>Figures use persisted requirements and reservations only. Uncommitted official LIB annotations are not included.</p>
      {capacity.map((error,index) => <p key={`section-${index}`}>{error.section}: {error.required_periods ?? '?'} required / {error.available_periods ?? '?'} available; shortage {Math.max(0,(error.required_periods ?? 0)-(error.available_periods ?? 0))} period(s). OFF day: {error.day ?? 'see policy'}. Persisted LIB: {error.reserved_lib_minutes ?? 0} minutes.</p>)}
      {facultyCapacity.map((error,index) => <p key={`faculty-${index}`}>{typeof error.faculty === 'string' ? error.faculty : 'Faculty'}: {error.remaining_required_hours ?? '?'} remaining hours / {error.available_capacity_hours ?? '?'} available; deficit {Math.max(0,(error.remaining_required_minutes ?? 0)-(error.available_capacity_minutes ?? 0))/60} hours.</p>)}
      <Link href="/academic-reconciliation" className="text-blue-800 underline">Review academic requirements and approvals</Link>
    </section>}
    <p>Mode: {result.mode ?? 'Unknown'} · {retainedLabel} entries: {result.statistics?.preserved_entry_count ?? 0} · {retainedLabel} periods: {result.statistics?.preserved_period_count ?? 0} · Fully satisfied offerings skipped: {result.statistics?.fully_satisfied_offerings_skipped ?? 0} · Invalid session patterns: {patterns.length} · {retainedLabel} room conflicts: {count('LOCKED_ROOM_CLASH')} · {retainedLabel} faculty conflicts: {count('LOCKED_FACULTY_CLASH')} · {retainedLabel} section conflicts: {count('LOCKED_SECTION_CLASH')}</p>
    <p className="rounded bg-slate-50 p-3 text-slate-700">Physical periods required: {result.statistics?.physical_required_periods ?? 0} · Hybrid periods with placement-dependent delivery: {result.statistics?.hybrid_flexible_periods ?? 0} · Room periods available on configured hybrid offline days: {result.statistics?.hybrid_offline_room_capacity_periods ?? 0}</p>
    {patterns.length > 0 && <div className="overflow-x-auto"><h3 className="font-medium">Invalid session patterns</h3><table className="w-full border-collapse text-left text-xs"><thead><tr>{['Section', 'Course', 'Type', 'Weekly', 'Preserved', 'Remaining', 'Block', 'Problem'].map(label => <th className="border p-2" key={label}>{label}</th>)}</tr></thead><tbody>{patterns.slice(0, limit).map((error, index) => <tr key={`${error.course_offering_id}-${index}`}><td className="border p-2">{error.section}</td><td className="border p-2">{error.course_code} {error.course_name}</td><td className="border p-2">{error.activity_type}</td><td className="border p-2">{error.weekly_periods}</td><td className="border p-2">{error.locked_periods}</td><td className="border p-2">{error.remaining_periods}</td><td className="border p-2">{error.required_block_size}</td><td className="border p-2">{error.message} Pattern: {JSON.stringify(error.pattern)}</td></tr>)}</tbody></table></div>}
    {clashes.length > 0 && <div className="overflow-x-auto"><h3 className="font-medium">{retainedLabel} entry conflicts</h3><table className="w-full border-collapse text-left text-xs"><thead><tr>{['Type', 'Day', 'Time', 'Resource', 'Entry A', 'Entry B'].map(label => <th className="border p-2" key={label}>{label}</th>)}</tr></thead><tbody>{clashes.slice(0, limit).map((error, index) => <tr key={`${error.code}-${error.slot_id}-${index}`}><td className="border p-2">{error.code?.replace('LOCKED_', '').replace('_CLASH', '')}</td><td className="border p-2">{error.day}</td><td className="border p-2">{error.time_slot}</td><td className="border p-2">{error.resource}</td><td className="border p-2">{entryLabel(error.entry_1)}</td><td className="border p-2">{entryLabel(error.entry_2)}</td></tr>)}</tbody></table></div>}
    {other.slice(0, limit).map((error, index) => <p className="text-red-700" key={`${error.code}-${index}`}>{error.code}: {error.message}</p>)}
    {errors.length > 20 && <button type="button" className="text-blue-700 underline" onClick={() => setShowAll(value => !value)}>{showAll ? 'Show fewer errors' : `Show all ${errors.length} errors`}</button>}
    <div className="rounded border border-slate-200 bg-white p-3 text-slate-700">
      <p>Weekly OFF-day policies: {result.statistics?.weekly_off_policy_count ?? 0} | Full-week sections: {result.statistics?.no_weekly_off_policy_count ?? 0} | Source-confirmed sections: {result.statistics?.source_confirmed_section_count ?? 0} | Missing OFF-day sources: {result.statistics?.missing_off_day_source_count ?? count('OFF_DAY_SOURCE_MISSING')} | Locked OFF-day conflicts: {result.statistics?.locked_off_day_conflict_count ?? count('LOCKED_ENTRY_ON_SECTION_OFF_DAY')} | Capacity conflicts: {result.statistics?.section_weekly_capacity_conflict_count ?? count('SECTION_WEEKLY_CAPACITY_EXCEEDED')}</p>
      {(result.statistics?.weekly_off_day_mappings?.length ?? 0) > 0 && <>
        <button type="button" className="mt-2 text-blue-700 underline" onClick={() => setShowWeeklyOffMappings(value => !value)}>{showWeeklyOffMappings ? 'Hide weekly OFF-day mappings' : 'Show weekly OFF-day mappings'}</button>
        {showWeeklyOffMappings && <div className="mt-2 grid gap-3 sm:grid-cols-2">{[2, 3].map(year => <section key={year}><h3 className="font-medium">Year {year}</h3><ul className="list-inside list-disc">{result.statistics?.weekly_off_day_mappings?.filter(item => item.year === year).map(item => <li key={item.section_id}>{item.section} - {item.day}</li>)}</ul></section>)}</div>}
      </>}
    </div>
  </div>;
}
