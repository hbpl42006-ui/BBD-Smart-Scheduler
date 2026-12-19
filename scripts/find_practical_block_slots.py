from pathlib import Path
import openpyxl

ROOT=Path(r"F:\BBD Smart Scheduler")
FILE=ROOT/"artifacts"/"BBDU_Timetable_24_Corrected_Weekly_Off_Draft.xlsx"
DAYS=["Monday","Tuesday","Wednesday","Thursday","Friday"]
SLOTS=["09:00-10:00","10:00-11:00","11:00-12:00","12:00-13:00","14:00-15:00","15:00-16:00","16:00-17:00"]
TARGETS={1099:("CSAI 3C","NAI4552"),1415:("CS 4G","NCS4751"),1497:("CS 4K","NCS4751")}

def main():
    wb=openpyxl.load_workbook(FILE,data_only=True,read_only=True); ws=wb["Timetable Import"]
    it=ws.iter_rows(values_only=True); h=next(it); ix={v:i for i,v in enumerate(h)}; rows=list(it)
    for source,(section,course) in TARGETS.items():
        row=rows[source-2]; faculty=str(row[ix["Employee Code"]]).strip(); room=str(row[ix["Room No."]]).strip()
        busy_s=set(); busy_f=set(); busy_r=set()
        for n,r in enumerate(rows,2):
            if n in (source,source+1): continue
            sec=str(r[ix["Section"]] or "").strip(); emp=str(r[ix["Employee Code"]] or "").strip(); day=str(r[ix["Day"]] or "").strip(); slot=str(r[ix["Time Slot"]] or "").strip(); rm=str(r[ix["Room No."]] or "").strip()
            if sec==section: busy_s.add((day,slot))
            if emp==faculty: busy_f.add((day,slot))
            if rm==room: busy_r.add((day,slot))
        print("\n",section,course,"faculty",faculty,"room",room)
        for day in DAYS:
            for i in range(len(SLOTS)-1):
                if i==3: continue
                pair=SLOTS[i:i+2]
                if any((day,s) in busy_s or (day,s) in busy_f or (day,s) in busy_r for s in pair): continue
                print(day,pair[0],pair[1])

if __name__=="__main__":main()
