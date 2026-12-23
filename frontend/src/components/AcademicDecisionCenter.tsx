'use client';

import {useCallback, useEffect, useState} from 'react';
import {Card, CardContent, CardHeader, CardTitle} from '@/components/ui/card';
import {Button} from '@/components/ui/button';
import {apiClient} from '@/lib/api/client';
import { formatRange, formatTime, localizeTimes } from '@/lib/time';

type Tab = 'lib' | 'academic' | 'mapping' | 'faculty' | 'capacity';
type Evidence = Record<string, unknown>;
type Page = {count:number;page:number;page_size:number;has_next:boolean;results:Evidence[];provenance:{stale:boolean;stale_reasons:string[];workbook_sha256:string}};
type Summary = {provenance:{stale:boolean;stale_reasons:string[]};live_database:{status:string;entries:number;persisted_lib_reservations:number;pending_requirement_items:number;preflight_valid:boolean;preflight_errors_by_code:Record<string,number>;current_section_shortage_periods:number};source_audit:{official_lib_cells:number;mapped_lib_cells:number;unresolved_lib_cells:string[];conflicting_entries:number};hypothetical:{lib_protected_shortage:number;all_eight_corrections_shortage:number};generation_ready:boolean};
const tabs: Array<{id:Tab;label:string}> = [
  {id:'lib',label:'LIB Conflicts'}, {id:'academic',label:'Academic Corrections'},
  {id:'mapping',label:'Section Mappings'}, {id:'faculty',label:'Faculty Workload'},
  {id:'capacity',label:'Capacity Simulation'},
];
const getText=(value:unknown) => typeof value==='string' ? value : value == null ? '—' : String(value);
const list=(value:unknown):Evidence[] => Array.isArray(value) ? value as Evidence[] : [];
const details=(value:unknown) => <pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap rounded bg-slate-50 p-3 text-xs">{JSON.stringify(value,null,2)}</pre>;

function Row({tab,row}:{tab:Tab;row:Evidence}){
  const severity=tab==='lib' ? 'Blocking LIB overlap' : tab==='faculty' ? 'Faculty capacity blocker' : tab==='academic' ? getText(row.classification) : tab==='mapping' ? getText(row.classification) : 'Hypothetical comparison';
  const title=tab==='lib' ? `${getText(row.section)} · ${getText(row.course)}` :
    tab==='academic' ? `${getText(row.section)} · ${getText(row.course_code)} ${getText(row.activity_type)}` :
    tab==='mapping' ? `${getText(row.worksheet)} → ${getText((row.candidate_section as Evidence | undefined)?.name)}` :
    tab==='faculty' ? getText(row.faculty) : getText(row.section);
  return <article className="rounded border p-3" data-testid={`decision-${tab}-row`}>
    <div className="flex flex-wrap items-center justify-between gap-2"><h4 className="font-medium">{title}</h4><span className="rounded bg-amber-100 px-2 py-1 text-xs text-amber-950">{severity}</span></div>
    {tab==='lib'&&<p className="mt-1 text-sm">{getText(row.day)} {formatTime(getText(row.start_time))} · room {getText(row.room)} · {getText(row.entry_type)} block {getText(row.block_length)} · {row.locked?'Locked':'Unlocked'} · entry {getText(row.entry_id)}. Source: {Array.isArray(row.lib_source_cells)?row.lib_source_cells.join(', '):'—'}</p>}
    {tab==='academic'&&<p className="mt-1 text-sm">Global {getText(row.database_periods)} → source {getText(row.official_source_periods)} periods; {list(row.entry_review).length} existing entries, {getText(row.locked_v5_periods)} locked periods. Offering {getText(row.offering_id)}. Approval: {getText(row.approval_status)}.</p>}
    {tab==='mapping'&&<p className="mt-1 text-sm">Candidate UUID {getText((row.candidate_section as Evidence | undefined)?.uuid)} · source LIB: {getText(row.source_cell ?? row.lib_cells)} · approval {getText(row.approval_status)}.</p>}
    {tab==='faculty'&&<p className="mt-1 text-sm">Employee {getText(row.employee_code)} · {getText(row.remaining_required_hours)} h remaining / {getText(row.available_capacity_hours)} h available; conditional deficit {Number(row.conditional_deficit_minutes ?? 0)/60} h. No automatic override.</p>}
    {tab==='capacity'&&<p className="mt-1 text-sm">Current {getText(row.current_required)} required / {getText(row.current_available)} available (shortage {getText(row.current_shortage)}). LIB-protected hypothetical: {getText(row.hypothetical_lib_available)} available, shortage {getText(row.hypothetical_lib_shortage)}. All-eight-corrections hypothetical shortage {getText(row.all_eight_corrections_conditional_shortage)}.</p>}
    <details className="mt-2"><summary className="cursor-pointer text-sm text-blue-800">View evidence and dependencies</summary>{details(row)}</details>
  </article>;
}

export function AcademicDecisionCenter({versionId}:{versionId:string}){
  const [tab,setTab]=useState<Tab>('lib');
  const [summary,setSummary]=useState<Summary>();
  const [page,setPage]=useState<Page>();
  const [pageNo,setPageNo]=useState(1);
  const [search,setSearch]=useState('');
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const load=useCallback(async()=>{
    setBusy(true);setError('');
    try{
      const base=`/versions/${versionId}/academic-decision-center/`;
      const params=new URLSearchParams({page:String(pageNo),page_size:'15',search});
      const [s,p]=await Promise.all([apiClient.get<Summary>(`${base}summary/`),apiClient.get<Page>(`${base}${tab}/?${params}`)]);
      setSummary(s.data);setPage(p.data);
    }catch(cause:unknown){
      const status=(cause as {response?:{status?:number}}).response?.status;
      setPage(undefined);setError(status===409?'Audit evidence is stale. Re-run the read-only official source audit before reviewing decisions.':
        'Could not load decision evidence. Check the backend, version UUID and source workbook.');
    }finally{setBusy(false);}
  },[versionId,tab,pageNo,search]);
  useEffect(()=>{void Promise.resolve().then(load);},[load]);
  const select=(value:Tab)=>{setTab(value);setPageNo(1);setSearch('');};
  return <Card><CardHeader><CardTitle>Administrator Academic Decision Center</CardTitle><p className="text-sm text-slate-600">Read-only evidence for this version. Source audits and hypothetical scenarios are never approvals.</p></CardHeader><CardContent className="space-y-4">
    {summary&&<div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4" aria-label="Decision center summary">
      <p className="rounded bg-slate-50 p-3">LIB grid cells: {summary.source_audit.official_lib_cells} <small>SOURCE AUDIT</small><br/>Mapped {summary.source_audit.mapped_lib_cells}; unresolved {summary.source_audit.unresolved_lib_cells.length}</p>
      <p className="rounded bg-slate-50 p-3">LIB entry conflicts: {summary.source_audit.conflicting_entries} <small>SOURCE AUDIT</small><br/>Persisted LIB reservations: {summary.live_database.persisted_lib_reservations} <small>LIVE DATABASE</small></p>
      <p className="rounded bg-slate-50 p-3">Capacity shortage: {summary.live_database.current_section_shortage_periods} periods across {summary.live_database.preflight_errors_by_code.SECTION_WEEKLY_CAPACITY_EXCEEDED ?? 0} sections <small>LIVE DATABASE</small><br/>LIB-protected: {summary.hypothetical.lib_protected_shortage} periods <small>HYPOTHETICAL</small></p>
      <p className="rounded bg-slate-50 p-3">Pending decisions: {summary.live_database.pending_requirement_items} <small>LIVE DATABASE</small><br/>Faculty blockers: {summary.live_database.preflight_errors_by_code.FACULTY_DAILY_CAPACITY_INSUFFICIENT ?? 0}; generation {summary.generation_ready?'ready':'BLOCKED'}</p>
    </div>}
    {summary?.provenance.stale&&<p role="alert" className="rounded bg-red-50 p-3 text-red-800">Stale source evidence: {summary.provenance.stale_reasons.join(' ')} Refresh the read-only audit before review.</p>}
    <div role="tablist" aria-label="Academic decisions" className="flex flex-wrap gap-2">{tabs.map(item=><Button key={item.id} type="button" role="tab" aria-selected={tab===item.id} variant={tab===item.id?'default':'outline'} onClick={()=>select(item.id)}>{item.label}</Button>)}</div>
    <div className="flex flex-wrap items-center gap-2"><input aria-label="Search decision evidence" className="w-72 max-w-full rounded border p-2 text-sm" value={search} onChange={event=>{setSearch(event.target.value);setPageNo(1);}} placeholder="Search section, course or UUID"/><Button type="button" variant="outline" onClick={()=>void load()} disabled={busy}>Refresh evidence</Button></div>
    {busy&&<p>Loading verified evidence…</p>}{error&&<p role="alert" className="rounded bg-red-50 p-3 text-red-800">{error}</p>}
    {!busy&&!error&&page&&<div role="tabpanel" className="space-y-2"><p className="text-xs text-slate-600">{page.count} records · SOURCE AUDIT snapshot · {page.provenance.stale?'STALE':'CURRENT'} · no changes applied</p>{page.results.map((row,index)=><Row key={getText(row.entry_id ?? row.offering_id ?? row.worksheet ?? row.faculty_id ?? row.section_id ?? index)} tab={tab} row={row}/>)}{!page.results.length&&<p className="rounded bg-slate-50 p-3">No evidence matches this filter.</p>}<div className="flex items-center gap-2"><Button type="button" variant="outline" disabled={pageNo===1} onClick={()=>setPageNo(value=>value-1)}>Previous</Button><span>Page {page.page}</span><Button type="button" variant="outline" disabled={!page.has_next} onClick={()=>setPageNo(value=>value+1)}>Next</Button></div></div>}
  </CardContent></Card>;
}
