'use client';
import { Check, ChevronDown, X } from 'lucide-react';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { useAllFaculty } from '@/hooks/useAllFaculty';
import { facultyLabel, filterFaculty } from '@/lib/facultyOptions';

type Props = {
  value: string; onChange: (id: string) => void;
  department?: string;          // limit the list to one department id
  allLabel?: string;            // shows an "All Faculty" style first option (value '')
  placeholder?: string; disabled?: boolean; className?: string; label?: string;
};

/** Searchable faculty combobox over the full list: type a name or employee code, arrows to move, Enter to pick, Esc to close. */
export function FacultySelect({ value, onChange, department = '', allLabel, placeholder = 'Search faculty by name or code', disabled, className = '', label = 'Faculty' }: Props) {
  const { items, loading, error, retry } = useAllFaculty();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const id = useId();

  const filtered = useMemo(() => filterFaculty(items, query, department), [items, query, department]);
  const options = useMemo(() => [...(allLabel ? [{ id: '', text: allLabel }] : []), ...filtered.map(item => ({ id: item.id, text: facultyLabel(item) }))], [allLabel, filtered]);
  const chosen = items.find(item => item.id === value);
  const inDepartment = filterFaculty(items, '', department).length;

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => { if (!box.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, [open]);
  useEffect(() => { list.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)?.scrollIntoView({ block: 'nearest' }); }, [active, open]);

  function pick(next: string) { onChange(next); setOpen(false); setQuery(''); }
  function keys(event: React.KeyboardEvent) {
    if (event.key === 'ArrowDown') { event.preventDefault(); setOpen(true); setActive(i => Math.min(i + 1, options.length - 1)); }
    else if (event.key === 'ArrowUp') { event.preventDefault(); setActive(i => Math.max(i - 1, 0)); }
    else if (event.key === 'Enter' && open && options[active]) { event.preventDefault(); pick(options[active].id); }
    else if (event.key === 'Escape') { setOpen(false); setQuery(''); }
  }

  return (
    <div ref={box} className={`relative ${className}`}>
      <div className="flex items-center rounded border bg-white focus-within:ring-2 focus-within:ring-blue-900/30">
        <input
          role="combobox" aria-expanded={open} aria-controls={`${id}-list`} aria-autocomplete="list" aria-label={label}
          aria-activedescendant={open && options[active] ? `${id}-opt-${active}` : undefined}
          disabled={disabled || loading}
          className="h-9 min-w-56 flex-1 rounded bg-transparent px-2 text-sm outline-none disabled:cursor-not-allowed disabled:text-slate-400"
          placeholder={loading ? 'Loading faculty…' : open ? placeholder : chosen ? facultyLabel(chosen) : allLabel ?? placeholder}
          value={open ? query : chosen ? facultyLabel(chosen) : ''}
          onFocus={() => { setOpen(true); setActive(0); }}
          onChange={event => { setQuery(event.target.value); setOpen(true); setActive(0); }}
          onKeyDown={keys}
        />
        {value && !disabled && <button type="button" aria-label="Clear faculty" className="px-1 text-slate-400 hover:text-slate-700" onClick={() => pick('')}><X className="size-4" /></button>}
        <ChevronDown aria-hidden className="mr-2 size-4 text-slate-400" />
      </div>
      {error && <p role="alert" className="mt-1 text-xs text-red-700">{error} <button type="button" className="underline" onClick={retry}>Try again</button></p>}
      {open && !loading && !error && (
        <ul ref={list} id={`${id}-list`} role="listbox" aria-label={`${label} list`}
          className="absolute z-30 mt-1 max-h-72 w-full min-w-72 overflow-auto rounded-md border bg-white py-1 text-sm shadow-lg">
          {options.length === 0 && <li className="px-3 py-2 text-slate-500">No faculty match “{query}”.</li>}
          {options.map((option, index) => (
            <li key={option.id || 'all'} id={`${id}-opt-${index}`} data-index={index} role="option" aria-selected={option.id === value}
              className={`flex cursor-pointer items-center justify-between gap-2 px-3 py-2 ${index === active ? 'bg-blue-50' : ''}`}
              onMouseEnter={() => setActive(index)} onMouseDown={event => { event.preventDefault(); pick(option.id); }}>
              <span>{option.text}</span>{option.id === value && <Check aria-hidden className="size-4 text-blue-900" />}
            </li>
          ))}
        </ul>
      )}
      {!loading && !error && <p className="mt-1 text-xs text-slate-500">{inDepartment} faculty{department ? ' in this department' : ''}</p>}
    </div>
  );
}
