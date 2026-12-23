"""Who signs the bottom of the printed timetables: the Head of the program (left) and the Dean (right).

The names and titles live in settings.TIMETABLE_SIGNOFF so they are edited in one place. There is no
"Coordinator - Academic Activities" block any more, and no "Group Coordinator" title."""
import re

from django.conf import settings

FAMILIES = ('CSE', 'CSE-AI')


def _config():
    return settings.TIMETABLE_SIGNOFF


def dean():
    return dict(_config()['dean'])


def family(section):
    """'CSE' for sections such as CS-1C or CSE-2A, otherwise 'CSE-AI' (CSAI, CSE(AI), AIBC, CCML, IOT ...)."""
    if section.program.code.upper().startswith('MTECH'):
        return 'CSE-AI'
    return 'CSE' if re.match(r'^CSE?[\s-]*\d', section.name.strip(), re.I) else 'CSE-AI'


def _tidy(title):
    return re.sub(r'\b([BM])\.\s+Tech', r'\1.Tech', title)  # the sheet has both 'B. Tech' and 'B.Tech'


def program_head(section):
    """The Head of this section's program, without any per-section wording."""
    stored = (section.signatories or {}).get('head') or {}
    if section.program.code.upper().startswith('MTECH'):
        configured = dict(_config()['heads'][family(section)])
        title = stored.get('title') or configured['title'].replace('B.Tech', 'M.Tech')
        return {'name': stored.get('name') or configured['name'], 'title': _tidy(title)}
    return dict(_config()['heads'][family(section)])


def section_signoff(section):
    """{'head': {...}, 'dean': {...}} for one section page.

    The Head's name comes from the settings. The title is the one written under the signature in the
    sheet (for example 'Head-B.Tech (CSE-AIBC-2A)') when that is a Head title; a 'Group Coordinator'
    or empty title is replaced by the program's Head title."""
    head = program_head(section)
    title = ((section.signatories or {}).get('head') or {}).get('title', '').strip()
    if re.match(r'^Head\b', title, re.I):
        head['title'] = _tidy(title)
    return {'head': head, 'dean': dean()}


def heads_for_sections(sections):
    """The distinct Heads for a list of sections, CSE first and then CSE-AI, for a faculty page."""
    found = {}
    for section in sorted(sections, key=lambda s: s.program.code.upper().startswith('MTECH')):
        head = program_head(section)
        found.setdefault(head['name'], head)  # one block per person, B.Tech title first
    order = {settings.TIMETABLE_SIGNOFF['heads'][f]['name']: i for i, f in enumerate(FAMILIES)}
    return sorted(found.values(), key=lambda h: (order.get(h['name'], 9), h['title']))


def all_heads():
    return [dict(_config()['heads'][f]) for f in FAMILIES]
