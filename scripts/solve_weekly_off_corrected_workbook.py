from collections import defaultdict
from pathlib import Path
import openpyxl
from ortools.sat.python import cp_model

SRC=Path(r'F:\BBD Time scheduler data\live data\New folder\BBDU_Timetable_24_Room_Faculty_Availability_Proposed.xlsx')
OUT=Path(r'F:\BBD Smart Scheduler\artifacts\BBDU_Timetable_24_Corrected_Weekly_Off_Draft.xlsx')
SECTIONS={'CS 3G':'Wednesday','CS 3H':'Thursday','CSAI 3A':'Monday','CSAI 3C':'Friday','CSAI 3F':'Thursday','CSAI 3H':'Tuesday','IOTBC 3A':'Friday'}
DAYS=['Monday','Tuesday','Wednesday','Thursday','Friday']
SLOTS=['09:00-10:00','10:00-11:00','11:00-12:00','12:00-13:00','14:00-15:00','15:00-16:00','16:00-17:00']

def main():
    wb=openpyxl.load_workbook(SRC); ws=wb['Timetable Import']
    h={c.value:c.column for c in ws[1]}; C=lambda r,n:str(ws.cell(r,h[n]).value or '').strip()
    affected=[r for r in range(2,ws.max_row+1) if C(r,'Section') in SECTIONS]
    affected_set=set(affected)
    fixed_s=set(); fixed_f=set(); fixed_r=set()
    for r in range(2,ws.max_row+1):
        if r in affected_set: continue
        sec,emp,day,slot,room=(C(r,n) for n in ('Section','Employee Code','Day','Time Slot','Room No.'))
        fixed_s.add((sec,day,slot)); fixed_f.add((emp,day,slot)); fixed_r.add((room,day,slot))

    # Preserve currently adjacent practical pairs as indivisible blocks.
    unused=set(affected); units=[]
    while unused:
        r=min(unused); unused.remove(r); rows=[r]
        code=C(r,'Course Code'); day=C(r,'Day'); slot=C(r,'Time Slot')
        if '455' in code and slot in SLOTS:
            i=SLOTS.index(slot)
            if i+1<len(SLOTS) and i!=3:
                for q in sorted(unused):
                    if (C(q,'Section'),C(q,'Course Code'),C(q,'Employee Code'),C(q,'Room No.'),C(q,'Day'),C(q,'Time Slot'))==(C(r,'Section'),code,C(r,'Employee Code'),C(r,'Room No.'),day,SLOTS[i+1]):
                        rows.append(q); unused.remove(q); break
        units.append(rows)

    model=cp_model.CpModel(); choices={}; occupancy=defaultdict(list); costs=[]
    for ui,rows in enumerate(units):
        r=rows[0]; sec,emp,room=(C(r,n) for n in ('Section','Employee Code','Room No.')); length=len(rows)
        opts=[]
        for day in DAYS:
            if day==SECTIONS[sec]: continue
            for start in range(len(SLOTS)-length+1):
                if length>1 and start==3: continue
                window=SLOTS[start:start+length]
                if any((emp,day,s) in fixed_f or (room,day,s) in fixed_r for s in window): continue
                v=model.NewBoolVar(f'u{ui}_{day}_{start}'); opts.append((v,day,window))
                old=[(C(x,'Day'),C(x,'Time Slot')) for x in rows]
                cost=0 if old==[(day,s) for s in window] else 10
                costs.append(cost*v)
                for s in window:
                    occupancy[('s',sec,day,s)].append(v); occupancy[('f',emp,day,s)].append(v); occupancy[('r',room,day,s)].append(v)
        if not opts: raise RuntimeError(f'No candidates for rows {rows}: {sec} {C(r,"Course Code")} {emp} {room}')
        model.AddExactlyOne(v for v,_,_ in opts); choices[ui]=opts
    for literals in occupancy.values(): model.AddAtMostOne(literals)
    model.Minimize(sum(costs)); solver=cp_model.CpSolver(); solver.parameters.max_time_in_seconds=60; solver.parameters.num_search_workers=8
    status=solver.Solve(model)
    if status not in (cp_model.OPTIMAL,cp_model.FEASIBLE): raise RuntimeError(f'No joint schedule: {solver.StatusName(status)}')
    changes=[]
    for ui,rows in enumerate(units):
        chosen=next((day,window) for v,day,window in choices[ui] if solver.Value(v))
        day,window=chosen
        for r,slot in zip(rows,window):
            old=(C(r,'Day'),C(r,'Time Slot')); ws.cell(r,h['Day']).value=day; ws.cell(r,h['Time Slot']).value=slot
            if old!=(day,slot): changes.append((r,C(r,'Section'),C(r,'Course Code'),*old,day,slot))
    if 'Weekly Off Corrections' in wb.sheetnames: del wb['Weekly Off Corrections']
    audit=wb.create_sheet('Weekly Off Corrections'); audit.append(['Source Row','Section','Course Code','Old Day','Old Time Slot','New Day','New Time Slot'])
    for row in sorted(changes): audit.append(row)
    OUT.parent.mkdir(parents=True,exist_ok=True); wb.save(OUT)
    print('OUTPUT',OUT); print('DATA_ROWS',ws.max_row-1); print('MOVED_ROWS',len(changes)); print('STATUS',solver.StatusName(status))

if __name__=='__main__': main()
