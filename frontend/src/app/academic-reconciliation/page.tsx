'use client';

import {useCallback, useEffect, useMemo, useState} from 'react';
import {AdminLayout} from '@/components/layout/AdminLayout';
import {Header} from '@/components/layout/Header';
import {Card,CardContent,CardHeader,CardTitle} from '@/components/ui/card';
import {Button} from '@/components/ui/button';
import {apiClient} from '@/lib/api/client';
import {me} from '@/lib/api/auth';
import {canReviewAcademicReconciliation, type Role} from '@/lib/permissions';
import {AcademicDecisionCenter} from '@/components/AcademicDecisionCenter';

const TARGET_V5='b97544f8-ff6c-4082-871b-9c8ac09a3c67';
type ReqItem={id:string;plan_id:string;version_id:string;offering_id:string;section_id:string;section:string;course_code:string;course_title:string;change_type:string;current_weekly_periods:number;proposed_weekly_periods:number|null;activity_type:string;required_block_size:number;source_evidence:Record<string,unknown>;justification:string;status:string;reviewer_id:string|null;review_note:string;reviewed_at:string|null};
type Plan={id:string;version_id:string;title:string;status:string;items:ReqItem[]};
type Mapping={id:string;version_id:string;worksheet:string;section_id:string;section:string;source_evidence:Record<string,unknown>;source_fingerprint:string;status:string;review_note:string};
type Effective={version_id:string;requirements:Array<{course_offering_id:string;section_id:string;section:string;course_code:string;global_weekly_periods:number;effective_weekly_periods:number;activity_type:string;required_block_size:number;excluded:boolean;provenance:Record<string,unknown>}>;stale_approved_items:Array<{item_id:string;reasons:string[]}>};
type AuditEvent={id:string;action:string;actor:string;note:string;before_state:Record<string,unknown>;after_state:Record<string,unknown>;created_at:string};

export default function AcademicReconciliationPage(){
  const [role,setRole]=useState<Role>();
  const [plans,setPlans]=useState<Plan[]>([]);
  const [mappings,setMappings]=useState<Mapping[]>([]);
  const [effective,setEffective]=useState<Effective>();
  const [preview,setPreview]=useState<Record<string,unknown>>();
  const [statusFilter,setStatusFilter]=useState('ALL');
  const [sectionFilter,setSectionFilter]=useState('ALL');
  const [courseFilter,setCourseFilter]=useState('');
  const [changeFilter,setChangeFilter]=useState('ALL');
  const [history,setHistory]=useState<Record<string,AuditEvent[]>>({});
  const [message,setMessage]=useState('');
  const [busy,setBusy]=useState(false);
  const [versionId,setVersionId]=useState(TARGET_V5);
  const [offeringId,setOfferingId]=useState('');
  const [proposedPeriods,setProposedPeriods]=useState('');
  const [changeType,setChangeType]=useState('SET_WEEKLY_PERIODS');
  const [justification,setJustification]=useState('');
  const [evidence,setEvidence]=useState('{\n  "workbook_sha256": "",\n  "worksheet": "",\n  "cells": []\n}');
  const [worksheet,setWorksheet]=useState('');
  const [mappingSectionId,setMappingSectionId]=useState('');
  const [mappingFingerprint,setMappingFingerprint]=useState('');
  const [mappingEvidence,setMappingEvidence]=useState('{\n  "source_cells": [],\n  "identity_evidence": ""\n}');
  const isAdmin=canReviewAcademicReconciliation(role);

  const load=useCallback(async()=>{
    setBusy(true);setMessage('');
    try{
      const [p,m,e]=await Promise.all([
        apiClient.get<Plan[]>(`/academic-reconciliation/requirements/?version_id=${versionId}`),
        apiClient.get<Mapping[]>(`/academic-reconciliation/mappings/?version_id=${versionId}`),
        apiClient.get<Effective>(`/versions/${versionId}/effective-requirements/`),
      ]);
      setPlans(p.data);setMappings(m.data);setEffective(e.data);
    }catch{setMessage('Could not load academic reconciliation data. Confirm the backend migration is applied before using this page.');}
    finally{setBusy(false);}
  },[versionId]);
  useEffect(()=>{me().then(user=>setRole(user.role as Role)).catch(()=>setRole(undefined));},[]);
  useEffect(()=>{void Promise.resolve().then(load);},[load]);

  const allItems=useMemo(()=>plans.flatMap(plan=>plan.items),[plans]);
  const sections=useMemo(()=>Array.from(new Set(allItems.map(item=>item.section))).sort(),[allItems]);
  const shownItems=allItems.filter(item=>(statusFilter==='ALL'||item.status===statusFilter)&&(sectionFilter==='ALL'||item.section===sectionFilter)&&(changeFilter==='ALL'||item.change_type===changeFilter)&&(!courseFilter||item.course_code.toLowerCase().includes(courseFilter.toLowerCase())));
  const loadHistory=async(id:string,path:string)=>{try{const result=await apiClient.get<AuditEvent[]>(path);setHistory(current=>({...current,[id]:result.data}));}catch{setMessage('Could not load review history.');}};
  const decide=async(path:string,note:string,body:Record<string,unknown>={})=>{
    setBusy(true);setMessage('');
    try{await apiClient.post(path,{...body,note});await load();}
    catch(error:unknown){const err=error as {response?:{data?:{detail?:unknown}}};setMessage(typeof err.response?.data?.detail==='string'?err.response.data.detail:'Decision failed. Check authorization, evidence freshness and version status.');}
    finally{setBusy(false);}
  };
  const reviewRequirement=async(item:ReqItem,action:'approve'|'reject'|'clarify')=>{
    const note=window.prompt(`Reviewer note (${action})`);if(!note?.trim())return;
    if(action==='approve'&&!window.confirm(`Approve only for version ${item.version_id}?\n${item.section} / ${item.course_code}: ${item.current_weekly_periods} → ${item.proposed_weekly_periods ?? 0} periods.\nReview source evidence, existing timetable entries and the read-only Decision Center first. Existing entries will not be removed.`))return;
    await decide(`/academic-reconciliation/requirements/${item.plan_id}/items/${item.id}/${action}/`,note);
  };
  const reviewMapping=async(item:Mapping,action:'approve'|'reject'|'clarify')=>{
    const note=window.prompt(`Reviewer note (${action})`);if(!note?.trim())return;
    const sourceFingerprint=action==='approve'?window.prompt('Re-open the official workbook and enter its current SHA-256 fingerprint to confirm this exact source:'):item.source_fingerprint;
    if(action==='approve'&&sourceFingerprint?.trim().toLowerCase()!==item.source_fingerprint.toLowerCase()){setMessage('Mapping approval stopped: the entered workbook fingerprint does not match the proposal evidence.');return;}
    await decide(`/academic-reconciliation/mappings/${item.id}/${action}/`,note,{source_fingerprint:sourceFingerprint});
  };
  const createRequirement=async(event:React.FormEvent)=>{
    event.preventDefault();setBusy(true);setMessage('');
    try{
      const source=JSON.parse(evidence) as Record<string,unknown>;
      await apiClient.post('/academic-reconciliation/requirements/',{version_id:versionId,title:'Academic source reconciliation',items:[{offering_id:offeringId,change_type:changeType,proposed_weekly_periods:changeType==='SET_WEEKLY_PERIODS'?Number(proposedPeriods):null,justification,source_evidence:source}]});
      setMessage('Proposal created as PENDING. No global CourseOffering or timetable entry was changed.');setJustification('');await load();
    }catch(error:unknown){const err=error as {response?:{data?:{detail?:unknown}}};setMessage(typeof err.response?.data?.detail==='string'?err.response.data.detail:'Proposal creation failed; ensure evidence JSON is valid.');}
    finally{setBusy(false);}
  };
  const createMapping=async(event:React.FormEvent)=>{
    event.preventDefault();setBusy(true);setMessage('');
    try{await apiClient.post('/academic-reconciliation/mappings/',{version_id:versionId,worksheet,section_id:mappingSectionId,source_fingerprint:mappingFingerprint,source_evidence:JSON.parse(mappingEvidence)});setMessage('Mapping proposal created as PENDING. It has not changed global section aliases.');await load();}
    catch(error:unknown){const err=error as {response?:{data?:{detail?:unknown}}};setMessage(typeof err.response?.data?.detail==='string'?err.response.data.detail:'Mapping proposal failed; verify identifiers and evidence JSON.');}
    finally{setBusy(false);}
  };
  const showPreview=async(planId:string)=>{try{const result=await apiClient.post(`/academic-reconciliation/requirements/${planId}/preview/`,{});setPreview(result.data as Record<string,unknown>);}catch{setMessage('Unable to calculate proposal impact.');}};

  return <AdminLayout><Header title="Academic Reconciliation"/><main className="mx-auto max-w-7xl space-y-5 p-3 sm:p-5 md:p-8">
    <div><h1 className="text-2xl font-semibold">Version-scoped academic reconciliation</h1><p className="mt-1 text-sm text-slate-600">Review source mappings and academic requirement proposals without editing global CourseOffering records.</p></div>
    <div className="rounded border border-amber-300 bg-amber-50 p-4 text-sm font-medium text-amber-950">Approved changes affect only this timetable version. Global CourseOffering records and published timetable versions remain unchanged.</div>
    {isAdmin&&<AcademicDecisionCenter versionId={versionId}/>}
    <Card><CardContent className="flex flex-wrap items-end gap-3 p-4"><label className="text-sm">Timetable version UUID<input className="mt-1 block w-[26rem] max-w-full rounded border p-2" value={versionId} onChange={event=>setVersionId(event.target.value)}/></label><Button variant="outline" onClick={()=>void load()} disabled={busy}>Refresh</Button><span className="text-sm text-slate-600">{effective?.requirements.length ?? 0} active master requirements · {effective?.stale_approved_items.length ?? 0} stale approved overrides</span></CardContent></Card>
    {message&&<p className="rounded bg-blue-50 p-3 text-sm text-blue-900">{message}</p>}
    {effective?.stale_approved_items.map(item=><p key={item.item_id} className="rounded bg-red-50 p-3 text-sm text-red-800">Stale approved requirement {item.item_id}: {item.reasons.join(' ')}</p>)}
    <Card><CardHeader><CardTitle>Requirement proposals</CardTitle></CardHeader><CardContent>
      <div className="mb-4 flex flex-wrap gap-2"><select aria-label="Filter by status" className="rounded border p-2" value={statusFilter} onChange={event=>setStatusFilter(event.target.value)}><option value="ALL">All statuses</option>{['PENDING','APPROVED','REJECTED','NEEDS_CLARIFICATION'].map(value=><option key={value}>{value}</option>)}</select><select aria-label="Filter by section" className="rounded border p-2" value={sectionFilter} onChange={event=>setSectionFilter(event.target.value)}><option value="ALL">All sections</option>{sections.map(value=><option key={value}>{value}</option>)}</select><select aria-label="Filter by change type" className="rounded border p-2" value={changeFilter} onChange={event=>setChangeFilter(event.target.value)}><option value="ALL">All change types</option><option value="SET_WEEKLY_PERIODS">Set weekly periods</option><option value="EXCLUDE_FOR_VERSION">Version-only exclusion</option></select><input className="rounded border p-2" placeholder="Filter course code" value={courseFilter} onChange={event=>setCourseFilter(event.target.value)}/></div>
      <div className="space-y-3">{shownItems.map(item=><article key={item.id} className="rounded border p-4"><div className="flex flex-wrap items-start justify-between gap-3"><div><h3 className="font-semibold">{item.section} · {item.course_code} — {item.course_title}</h3><p className="text-sm">{item.activity_type}, block {item.required_block_size}: {item.current_weekly_periods} → {item.proposed_weekly_periods ?? 'excluded'} periods <span className="ml-2 rounded bg-slate-100 px-2 py-1">{item.status}</span></p><p className="mt-2 text-sm">{item.justification}</p><pre className="mt-2 overflow-auto rounded bg-slate-50 p-2 text-xs">{JSON.stringify(item.source_evidence,null,2)}</pre>{item.review_note&&<p className="mt-2 text-xs text-slate-600">Reviewer: {item.review_note}</p>}<Button className="mt-2" size="sm" variant="outline" onClick={()=>void loadHistory(item.id,`/academic-reconciliation/requirements/items/${item.id}/history/`)}>View audit history</Button>{history[item.id]&&<pre className="mt-2 max-h-40 overflow-auto rounded bg-slate-50 p-2 text-xs">{JSON.stringify(history[item.id],null,2)}</pre>}</div><div className="flex flex-wrap gap-2">{item.status==='PENDING'&&isAdmin&&<><Button disabled={busy} onClick={()=>void reviewRequirement(item,'approve')}>Approve</Button><Button variant="outline" disabled={busy} onClick={()=>void reviewRequirement(item,'reject')}>Reject</Button><Button variant="outline" disabled={busy} onClick={()=>void reviewRequirement(item,'clarify')}>Needs clarification</Button></>}</div></div></article>)}{!shownItems.length&&<p className="py-6 text-center text-sm text-slate-500">No proposals match these filters.</p>}</div>
      {plans.map(plan=><Button key={plan.id} className="mt-3 mr-2" variant="outline" onClick={()=>void showPreview(plan.id)}>Preview impact: {plan.title}</Button>)}
    </CardContent></Card>
    {preview&&<Card><CardHeader><CardTitle>Read-only before/after impact preview</CardTitle></CardHeader><CardContent><pre className="max-h-96 overflow-auto rounded bg-slate-50 p-3 text-xs">{JSON.stringify(preview,null,2)}</pre></CardContent></Card>}
    {isAdmin&&<Card><CardHeader><CardTitle>Create an individual requirement proposal</CardTitle></CardHeader><CardContent><form className="grid gap-3 md:grid-cols-2" onSubmit={createRequirement}><input required className="rounded border p-2" placeholder="CourseOffering UUID" value={offeringId} onChange={event=>setOfferingId(event.target.value)}/><select className="rounded border p-2" value={changeType} onChange={event=>setChangeType(event.target.value)}><option value="SET_WEEKLY_PERIODS">Set weekly periods</option><option value="EXCLUDE_FOR_VERSION">Version-only exclusion</option></select>{changeType==='SET_WEEKLY_PERIODS'&&<input required type="number" min="0" className="rounded border p-2" placeholder="Proposed weekly periods" value={proposedPeriods} onChange={event=>setProposedPeriods(event.target.value)}/>}<textarea required className="rounded border p-2 md:col-span-2" placeholder="Academic justification" value={justification} onChange={event=>setJustification(event.target.value)}/><textarea required className="min-h-28 rounded border p-2 font-mono text-xs md:col-span-2" value={evidence} onChange={event=>setEvidence(event.target.value)}/><Button disabled={busy||!offeringId||(changeType==='SET_WEEKLY_PERIODS'&&!proposedPeriods)||!justification}>Create pending proposal</Button></form></CardContent></Card>}
    {isAdmin&&<Card><CardHeader><CardTitle>Section mapping review</CardTitle></CardHeader><CardContent><form className="mb-5 grid gap-3 md:grid-cols-2" onSubmit={createMapping}><input required className="rounded border p-2" placeholder="Official worksheet name" value={worksheet} onChange={event=>setWorksheet(event.target.value)}/><input required className="rounded border p-2" placeholder="Candidate Section UUID" value={mappingSectionId} onChange={event=>setMappingSectionId(event.target.value)}/><input required className="rounded border p-2 md:col-span-2" placeholder="Official workbook SHA-256" value={mappingFingerprint} onChange={event=>setMappingFingerprint(event.target.value)}/><textarea required className="min-h-24 rounded border p-2 font-mono text-xs md:col-span-2" value={mappingEvidence} onChange={event=>setMappingEvidence(event.target.value)}/><Button disabled={busy}>Create pending mapping</Button></form><div className="space-y-2">{mappings.map(item=><div key={item.id} className="flex flex-wrap items-center justify-between gap-2 rounded border p-3 text-sm"><div><b>{item.worksheet}</b> → {item.section} <span className="ml-2 rounded bg-slate-100 px-2 py-1">{item.status}</span><pre className="mt-1 text-xs">{JSON.stringify(item.source_evidence)}</pre><Button className="mt-2" size="sm" variant="outline" onClick={()=>void loadHistory(item.id,`/academic-reconciliation/mappings/${item.id}/history/`)}>View mapping history</Button>{history[item.id]&&<pre className="mt-1 max-h-32 overflow-auto bg-slate-50 p-2 text-xs">{JSON.stringify(history[item.id],null,2)}</pre>}</div>{item.status==='PENDING'&&isAdmin&&<div className="flex gap-2"><Button size="sm" disabled={busy} onClick={()=>void reviewMapping(item,'approve')}>Approve</Button><Button size="sm" variant="outline" disabled={busy} onClick={()=>void reviewMapping(item,'reject')}>Reject</Button><Button size="sm" variant="outline" disabled={busy} onClick={()=>void reviewMapping(item,'clarify')}>Clarify</Button></div>}</div>)}</div></CardContent></Card>}
    {!isAdmin&&<p className="text-sm text-slate-500">You may view reconciliation items, but only academic administrators can create or decide proposals.</p>}
    <Card><CardHeader><CardTitle>Effective requirement snapshot</CardTitle></CardHeader><CardContent><div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr className="border-b"><th className="p-2">Section</th><th>Course</th><th>Global</th><th>Effective</th><th>Activity / block</th><th>Provenance</th></tr></thead><tbody>{effective?.requirements.map(row=><tr className="border-b" key={row.course_offering_id}><td className="p-2">{row.section}<span className="ml-1 text-xs text-slate-500">({row.section_id})</span></td><td>{row.course_code}</td><td>{row.global_weekly_periods}</td><td>{row.excluded?'Excluded':row.effective_weekly_periods}</td><td>{row.activity_type} / {row.required_block_size}</td><td>{String(row.provenance.kind||'')}</td></tr>)}</tbody></table></div></CardContent></Card>
  </main></AdminLayout>;
}
