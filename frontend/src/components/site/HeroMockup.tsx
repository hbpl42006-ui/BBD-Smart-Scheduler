import { CalendarCheck, Download } from 'lucide-react';

// Dummy data only: nothing on this card is a real faculty member, course or room.
const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri'];
const TIMES = ['9 to 10', '10 to 11', '11 to 12', '12 to 1', '2 to 3'];
const CLASSES: Record<string, { tag: string; room: string } | undefined> = {
  '0-0': { tag: 'L / Course 101', room: 'Room 201' }, '0-3': { tag: 'L / Course 102', room: 'Room 204' },
  '1-1': { tag: 'P / Course 103', room: 'Lab 2' }, '1-2': { tag: 'P / Course 103', room: 'Lab 2' },
  '3-0': { tag: 'L / Course 101', room: 'Room 201' }, '3-4': { tag: 'L / Course 104', room: 'Room 210' },
  '4-2': { tag: 'L / Course 102', room: 'Room 204' },
};

export function HeroMockup() {
  return (
    <div className="relative mx-auto w-full max-w-[560px]" aria-hidden="true">
      <div className="rounded-2xl border border-white/15 bg-white p-4 shadow-[0_30px_80px_-20px_rgba(0,0,0,0.55)] sm:p-5">
        <div className="mb-3 flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2 text-xs font-semibold text-ink">
          <span>Dr. A. Sharma</span><span className="text-muted">Weekly timetable</span>
        </div>
        <div className="grid grid-cols-[30px_repeat(5,minmax(0,1fr))] gap-1 text-[10px] sm:grid-cols-[40px_repeat(5,minmax(0,1fr))] sm:text-[11px]">
          <span />
          {TIMES.map(time => <span key={time} className="truncate rounded bg-navy px-0.5 py-1.5 text-center font-semibold text-white">{time}</span>)}
          {DAYS.map((day, row) => (
            <div key={day} className="contents">
              <span className="flex items-center font-semibold text-ink">{day}</span>
              {TIMES.map((time, column) => {
                const free = day === 'Wed';
                const item = CLASSES[`${row}-${column}`];
                if (free) return <span key={time} className={`flex h-9 items-center justify-center rounded bg-slate-100 text-[9px] font-semibold tracking-wide text-slate-600 sm:h-11 ${column === 2 ? '' : 'text-transparent'}`}>{column === 2 ? 'FREE DAY' : '.'}</span>;
                return item
                  ? <span key={time} className="flex h-9 flex-col justify-center rounded border-l-2 border-crimson bg-red-50 px-1 leading-tight sm:h-11"><b className="truncate text-[9px] text-ink sm:text-[10px]">{item.tag}</b><span className="truncate text-[8px] text-muted sm:text-[9px]">{item.room}</span></span>
                  : <span key={time} className="h-9 rounded border border-slate-100 sm:h-11" />;
              })}
            </div>
          ))}
        </div>
      </div>
      <div className="site-float absolute -left-3 -top-5 flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs shadow-lg sm:-left-8">
        <CalendarCheck className="size-4 text-navy" /><span className="font-semibold text-ink">Weekly hours 15</span>
      </div>
      <div className="site-float-2 absolute -bottom-5 -left-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs shadow-lg sm:-left-8">
        <span className="text-muted">Free day</span> <span className="font-semibold text-ink">Wednesday</span>
      </div>
      <div className="site-float absolute -bottom-4 -right-2 flex items-center gap-2 rounded-xl bg-crimson px-3 py-2 text-xs font-semibold text-white shadow-lg sm:-right-6">
        <Download className="size-4" />PDF ready
      </div>
    </div>
  );
}
