'use client';

import { FacultyPage } from '@/lib/api/facultyTimetable';

/** The faculty timetable, drawn from the same data as the PDF: yellow bars, black borders, serif type. */
export function FacultyTimetableSheet({ page }: { page: FacultyPage }) {
  const style = { '--fts-yellow': page.colors.yellow, '--fts-grey': page.colors.grey } as React.CSSProperties;
  const slots = page.slots;
  return (
    <article className="fts-root" style={style}>
      <header className="fts-heading">
        <h1>{page.headings[0]}</h1>
        <h2>{page.headings[1]}</h2>
        <h3>{page.headings[2]}</h3>
        <h3>{page.headings[3]}</h3>
      </header>
      <div className="fts-bar fts-identity">
        <span>Faculty: {page.faculty.name}</span>
        <span>Employee Code: {page.faculty.employee_code}</span>
        <span>Department: {page.faculty.department}</span>
      </div>
      <div className="fts-scroll">
        <table className="fts-grid">
          <thead>
            <tr>
              <th className="fts-yellow fts-daycell">Time / Day</th>
              {slots.map(slot => <th key={slot.id} className={`fts-yellow ${slot.is_break ? 'fts-lunch' : ''}`} title={slot.full}>{slot.short}</th>)}
            </tr>
          </thead>
          <tbody>
            {page.rows.map(row => (
              <tr key={row.day}>
                <th className={`fts-daycell ${row.free ? 'fts-grey' : ''}`} title={row.day_full}>{row.day}</th>
                {row.cells.map((cell, position) => {
                  if (cell.kind === 'break') return <td key={cell.slot_index} className="fts-yellow fts-lunch" title="Lunch break">{cell.letter}</td>;
                  const label = cell.items.map(item => `${item.code} ${item.subject}, ${item.type}, ${item.section}, ${item.room}`).join('\n');
                  return (
                    <td key={cell.slot_index} colSpan={cell.span} className={row.free ? 'fts-grey' : ''} title={label || undefined}>
                      {position === 0 && row.free && cell.kind === 'empty' && <b className="fts-free">FREE DAY</b>}
                      {cell.items.map((item, index) => (
                        <div key={index} className="fts-item">
                          <b>{item.marker}</b>
                          <span>{item.detail}</span>
                          <small>{item.subject}</small>
                        </div>
                      ))}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="fts-bar fts-totals">
        <span>Total weekly hours: {page.totals.total} (Theory {page.totals.theory}, Practical {page.totals.practical})</span>
        <span>Free day: {page.totals.free_days.length ? page.totals.free_days.join(', ') : 'None'}</span>
      </div>
      <div className="fts-scroll">
        <table className="fts-subjects">
          <thead><tr>{['Code', 'Course Name', 'Type', 'Hours', 'Sections'].map(title => <th key={title} className="fts-yellow">{title}</th>)}</tr></thead>
          <tbody>
            {page.subjects.map(item => <tr key={item.code + item.kind}><td>{item.code}</td><td className="fts-left">{item.name}</td><td>{item.kind}</td><td>{item.hours}</td><td className="fts-left">{item.sections}</td></tr>)}
            {!page.has_classes && <tr><td colSpan={5}><b>No classes allotted in the published timetable</b></td></tr>}
          </tbody>
        </table>
      </div>
      <footer className="fts-signoff">
        <div className="fts-heads">{page.signoff.heads.map(head => <p key={head.name}><b>{head.name}</b><br /><b>{head.title}</b></p>)}</div>
        <p className="fts-dean"><b>{page.signoff.dean.name}</b><br /><b>{page.signoff.dean.title}</b></p>
      </footer>
      {page.footer && <p className="fts-source">{page.footer}</p>}
    </article>
  );
}
