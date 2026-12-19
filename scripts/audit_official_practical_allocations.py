from pathlib import Path
import openpyxl

ROOT=Path(r"F:\BBD Smart Scheduler")
OFFICIAL=Path(r"F:\BBD Time scheduler data\original data bbd\Odd Sem TT Session (2026-27)  (1).xlsx")
PROPOSED=ROOT/"artifacts"/"BBDU_Timetable_24_Corrected_Weekly_Off_Draft.xlsx"
TARGETS=[("CSAI-1G","CS AI-1G"),("CS 2F (LE)","CS2F"),("CS 3B","CS3B"),("CS 3C","CS3C"),("CS 3G","CS3G"),("CSAI 3A","CSE(AI)3A"),("CSAI 3C","CSE(AI)3C"),("CS 4G","CS-4G"),("CS 4K","CS4K")]

def norm(value): return "".join(str(value or "").upper().split())

def main():
    ow=openpyxl.load_workbook(OFFICIAL,data_only=True)
    pw=openpyxl.load_workbook(PROPOSED,data_only=True,read_only=True)
    ps=pw["Timetable Import"]; vals=ps.iter_rows(values_only=True); heads=next(vals); ix={v:i for i,v in enumerate(heads)}
    imported={}
    for rowno,row in enumerate(vals,2):
        sec=str(row[ix["Section"]] or "").strip()
        if sec in {x[0] for x in TARGETS}:
            imported.setdefault(sec,[]).append((rowno,row))
    for section,sheetname in TARGETS:
        ws=ow[sheetname]; metadata=[]
        for r in range(13,31):
            code=str(ws.cell(r,3).value or "").strip()
            tag=str(ws.cell(r,7).value or "").strip()
            if code and tag: metadata.append((code,tag))
        merged=list(ws.merged_cells.ranges); official=[]
        for r in range(7,12):
            day=str(ws.cell(r,2).value or "").strip()
            if not day: continue
            for c in range(3,11):
                text=str(ws.cell(r,c).value or "").strip()
                if not text or text in {"L","U","N","C","H","LIB"}: continue
                tag=next((tag for code,tag in metadata if norm(text).startswith(norm(tag))),None)
                if not tag: continue
                mr=next((m for m in merged if ws.cell(r,c).coordinate in m and m.min_row==r and m.max_row==r),None)
                span=(mr.max_col-mr.min_col+1) if mr else 1
                code=next(code for code,t in metadata if t==tag)
                for offset in range(span):
                    cc=c+offset
                    official.append((code,day,str(ws.cell(6,cc).value).replace("\n"," ").strip(),text))
        print("\nSECTION",section,"official_periods",len(official),"proposed_rows",len(imported.get(section,[])))
        print("OFFICIAL")
        for x in official: print(" ",x)
        print("PROPOSED")
        for rowno,row in imported.get(section,[]):
            print(" ",rowno,row[ix["Course Code"]],row[ix["Day"]],row[ix["Time Slot"]],"room",row[ix["Room No."]],"faculty",row[ix["Faculty Name"]])

if __name__=="__main__":main()
