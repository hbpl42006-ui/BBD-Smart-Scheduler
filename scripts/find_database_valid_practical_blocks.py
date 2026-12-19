from pathlib import Path
import os,sys
ROOT=Path(r"F:\BBD Smart Scheduler"); BACKEND=ROOT/"backend"; FILE=ROOT/"artifacts"/"BBDU_Timetable_24_Corrected_Weekly_Off_Draft.xlsx"
sys.path.insert(0,str(BACKEND)); os.environ.setdefault("DJANGO_SETTINGS_MODULE","config.settings"); os.chdir(BACKEND)
import django; django.setup()
import openpyxl
from academics.models import CourseOffering
from academics.weekly_off import get_section_weekly_off_policy
from common.models import TimeSlot
from faculty.models import FacultyAvailability
from rooms.models import Room,RoomAvailability
from rooms.services.eligibility import room_eligibility_error,room_satisfies_requirement

TARGETS=[(1099,"CSAI 3C","NAI4552",[1099,1100]),(1415,"CS 4G","NCS4751",[1415,1416]),(1497,"CS 4K","NCS4751",[1497,1498])]
DAYS=["Monday","Tuesday","Wednesday","Thursday","Friday"]

def main():
    w=openpyxl.load_workbook(FILE,data_only=True,read_only=True); s=w["Timetable Import"]; it=s.iter_rows(values_only=True); h=next(it); ix={v:i for i,v in enumerate(h)}; rows=list(it)
    slots=list(TimeSlot.objects.filter(is_break=False).order_by('order')); bylabel={x.label:x for x in slots}; dayidx={name:i for i,name in enumerate(DAYS)}
    for _rownum,secname,code,target_rows in TARGETS:
        first=rows[target_rows[0]-2]; emp=str(first[ix['Employee Code']]).strip(); section=CourseOffering.objects.get(section__name=secname,course__code=code).section
        offering=CourseOffering.objects.get(section=section,course__code=code,active=True); faculty=FacultyAvailability.objects.filter(faculty__employee_code=emp,is_available=False).values_list('weekday','time_slot_id'); fblocked=set(faculty)
        active_rooms=list(Room.objects.filter(active=True).select_related('reserved_program')); blocked_rooms=set(RoomAvailability.objects.filter(status__in=['BLOCKED','MAINTENANCE']).values_list('room_id','weekday','time_slot_id'))
        room_candidates=[r for r in active_rooms if room_satisfies_requirement(r,offering.room_type_requirement) and not room_eligibility_error(r,offering,section)]
        used_s=set(); used_f=set(); used_r=set()
        for n,row in enumerate(rows,2):
            if n in target_rows: continue
            sec=str(row[ix['Section']] or '').strip(); fac=str(row[ix['Employee Code']] or '').strip(); day=str(row[ix['Day']] or '').strip(); label=str(row[ix['Time Slot']] or '').strip(); roomcode=str(row[ix['Room No.']] or '').strip()
            slot=bylabel.get(label)
            if not slot or day not in dayidx: continue
            if sec==secname: used_s.add((dayidx[day],slot.pk))
            if fac==emp: used_f.add((dayidx[day],slot.pk))
            if roomcode:
                for rm in active_rooms:
                    if rm.code.casefold()==roomcode.casefold(): used_r.add((rm.pk,dayidx[day],slot.pk))
        policy=get_section_weekly_off_policy(section,section.semester.session,section.semester); off=policy.weekday if policy and policy.policy_type=='WEEKLY_OFF' else None
        results=[]
        for day in range(5):
            if day==off: continue
            for i,slot in enumerate(slots):
                if slot.is_break: continue
                window=[x for x in slots if slot.order<=x.order<slot.order+2]
                if len(window)!=2 or any(x.is_break for x in window): continue
                if any((day,x.pk) in used_s or (day,x.pk) in used_f or (emp,day,x.pk) in fblocked for x in window): continue
                for room in room_candidates:
                    if any((room.pk,day,x.pk) in used_r or (room.pk,day,x.pk) in blocked_rooms for x in window): continue
                    results.append((0 if offering.preferred_room_id==room.pk else 1,day,slot.order,room.code,slot.label,window[-1].label))
        results.sort(); print('\n',secname,code,'offday',off,'eligible_rooms',len(room_candidates),'candidates',len(results))
        for x in results[:15]: print(x)

if __name__=='__main__':main()
