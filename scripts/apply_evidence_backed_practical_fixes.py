from pathlib import Path
import openpyxl

ROOT=Path(r"F:\BBD Smart Scheduler")
SOURCE=ROOT/"artifacts"/"BBDU_Timetable_24_Corrected_Weekly_Off_Draft.xlsx"
OUTPUT=ROOT/"artifacts"/"BBDU_Timetable_24_Practical_Fixes_Draft.xlsx"

def main():
    wb=openpyxl.load_workbook(SOURCE)
    ws=wb["Timetable Import"]
    cols={c.value:c.column for c in ws[1]}
    def set_cell(row, name, value): ws.cell(row, cols[name]).value=value
    edits=[]

    # The official CS2F sheet has NCS4303 (DLD/VS/UGF013) on Monday 10-11.
    set_cell(580,"Course Code","NCS4303"); set_cell(580,"Room No.","UGF013")
    edits.append((580,"CS 2F (LE)","NCS4353 → NCS4303; Lab506 → UGF013","Official CS2F timetable: Monday 10-11 L/DLD/VS/UGF013"))

    # The official CS3B sheet has NCS4503 lecture on Thursday 14-15 in Lab515.
    set_cell(881,"Course Code","NCS4503"); set_cell(881,"Employee Code","9889099364")
    set_cell(881,"Faculty Name","Ms. Anshu Khare")
    edits.append((881,"CS 3B","NCS4553 → NCS4503; employee/faculty corrected","Official CS3B timetable: Thursday 14-15 L/CN/AK/LAB515"))

    # The next three course offerings have official merged two-period blocks.
    for row, day, slot, room, section, course, reason in [
        (1099,"Wednesday","14:00-15:00","602","CSAI 3C","NAI4552","Official CSE(AI)3C: Wednesday 14-16 P/ANN/AV/602"),
        (1100,"Wednesday","15:00-16:00","602","CSAI 3C","NAI4552","Official CSE(AI)3C: Wednesday 14-16 P/ANN/AV/602"),
        (1415,"Wednesday","14:00-15:00","406","CS 4G","NCS4751","Official CS-4G: Wednesday 14-16 P/DS/DA; retain assigned room 406"),
        (1416,"Wednesday","15:00-16:00","406","CS 4G","NCS4751","Official CS-4G: Wednesday 14-16 P/DS/DA; retain assigned room 406"),
        (1497,"Thursday","14:00-15:00","401","CS 4K","NCS4751","Official CS4K: Thursday 14-16 P/DS/SV; use one room for the block"),
        (1498,"Thursday","15:00-16:00","401","CS 4K","NCS4751","Official CS4K: Thursday 14-16 P/DS/SV; use one room for the block"),
    ]:
        set_cell(row,"Day",day); set_cell(row,"Time Slot",slot); set_cell(row,"Room No.",room)
        edits.append((row,section,f"{course} moved to {day} {slot}, room {room}",reason))

    if "Practical Corrections Applied" in wb.sheetnames:
        del wb["Practical Corrections Applied"]
    audit=wb.create_sheet("Practical Corrections Applied")
    audit.append(["Source Row","Section","Change","Evidence"])
    for edit in edits: audit.append(edit)
    wb.save(OUTPUT)
    print(f"OUTPUT={OUTPUT}")
    print(f"ROWS={ws.max_row-1}")
    print(f"EDITED_ROWS={len(edits)}")

if __name__=="__main__":main()
