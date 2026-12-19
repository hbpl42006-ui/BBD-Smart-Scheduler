from pathlib import Path
import openpyxl

ROOT=Path(r"F:\BBD Smart Scheduler")
SOURCE=ROOT/"artifacts"/"BBDU_Timetable_24_Corrected_Weekly_Off_Draft.xlsx"
OUTPUT=ROOT/"artifacts"/"BBDU_Timetable_24_Practical_Mapping_Fixes_Draft.xlsx"

def main():
    wb=openpyxl.load_workbook(SOURCE); ws=wb["Timetable Import"]
    cols={c.value:c.column for c in ws[1]}
    edits=[
        (580,{"Course Code":"NCS4303","Employee Code":"9643141501","Faculty Name":"Mr. Vivek Kumar Singh","Credit":3,"Room No.":"UGF013"},"Official CS2F Monday 10-11: L/DLD/VS/UGF013; employee matches DLD faculty"),
        (881,{"Course Code":"NCS4503","Employee Code":"9889099364","Faculty Name":"Ms. Anshu Khare","Credit":3,"Room No.":"Lab515"},"Official CS3B Thursday 14-15: L/CN/AK/LAB515; employee matches CN faculty"),
    ]
    audit=wb.create_sheet("Verified Row Corrections")
    audit.append(["Row","Section","Old Course","New Course","Old Faculty","New Faculty","Day","Time","Room","Evidence"])
    for row,changes,evidence in edits:
        old=[ws.cell(row,cols[k]).value for k in ("Section","Course Code","Faculty Name","Day","Time Slot","Room No.")]
        for key,value in changes.items(): ws.cell(row,cols[key]).value=value
        audit.append([row,old[0],old[1],changes["Course Code"],old[2],changes["Faculty Name"],old[3],old[4],changes["Room No."],evidence])
    wb.save(OUTPUT)
    print(f"OUTPUT={OUTPUT}")
    print(f"DATA_ROWS={ws.max_row-1}")
    print("CORRECTED_ROWS=2")

if __name__=="__main__":main()
