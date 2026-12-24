# API notes for the faculty app

Base URL: `EXPO_PUBLIC_API_URL` (includes `/api`). Auth is SimpleJWT: access token lifetime 1 day, refresh token 7 days,
refresh tokens rotate (`ROTATE_REFRESH_TOKENS`, old one blacklisted), so the app stores the new refresh token on every refresh.

| Use | Method and path | Notes |
|---|---|---|
| Sign in | `POST /auth/login/` `{email, password}` | returns `{access, refresh, user}`. 401 for a wrong password or an inactive account. |
| Refresh | `POST /auth/refresh/` `{refresh}` | returns `{access, refresh}` |
| Who am I | `GET /auth/me/` | `{id, email, first_name, last_name, role, must_change_password, faculty_id, display_name, faculty{id,name,employee_code,initials}}` |
| First login | `POST /auth/change-password/` `{current_password, new_password}` | required while `must_change_password` is true |
| My timetable, workload, signatures | `GET /faculty-timetable-page/me/` | The one source for Home, Week and Workload. Same data as the web dashboard and the PDF. Faculty role only sees the published (Live) version. 404 `FACULTY_PROFILE_NOT_LINKED` if the account has no faculty record. |
| My timetable PDF | `GET /faculty-timetable-page/me/pdf/` | binary PDF, `Content-Disposition` has the file name, `Cache-Control: no-store` |
| Temporary and training schedules for me | `GET /faculty-timetable-page/me/temporary/` | Added in Milestone 2 (read only), see below |

## `GET /faculty-timetable-page/me/` response (page model)

```
headings[]                       report heading lines
faculty { id, name, employee_code ("-" if none), department }
slots[] { id, is_break, short ("09 to 10"), full ("9:00 AM - 10:00 AM"), start ("09:00"), end ("10:00") }   start/end added in Milestone 2 for countdowns
rows[]  { day ("Mon"), day_full ("Monday"), free (bool),
          cells[] { slot_index, span, kind ("break"|"class"|"empty"), letter,
                    items[] { marker ("L/CD" or "P/CD"), detail, section, room, code, subject, type, periods } } }
totals  { total, theory, practical, free_days[] }
subjects[] { code, name, kind ("Theory"|"Practical"), hours, sections }
has_classes, signoff { heads[], dean }, footer, version, colors { yellow, grey }
```

The web Faculty Workload page, the PDF and this endpoint are built from the same model, so numbers match.

## `GET /faculty-timetable-page/me/temporary/` (added in Milestone 2)

`GET /faculty-timetable-page/me/temporary/`, read only.

- Who: the logged in FACULTY user, own data only. Other roles get the same answer as the other `faculty-timetable-page/me/` endpoints. Not signed in: 401.
- What: only PUBLISHED temporary and training plans that change this faculty's classes, or classes of the sections this faculty teaches. Never draft plans, never another faculty's plans.
- Shape:

```
{ today, version { id, label },
  plans: [{ id, title, event_type, start_date, end_date,
            changes: [{ date, day, section, course_code, course_name, reason,
                        kind ("cancelled" | "new"), cancelled,
                        original: { time ("9:00 AM - 10:00 AM"), start, end, room } | null,   // my regular class it replaces
                        new:      { time, start, end, room } | null }] }] }               // a session I take myself
```
Only upcoming dates (today onwards, at most 120 days) are listed. It reuses the same overlay rules as the effective
timetable reports (`temporary_schedules.resolved_objects`). Code: `backend/scheduling/faculty_page_views.py`,
tests: `backend/scheduling/tests/test_faculty_temporary.py` (6).

- Tests: own plans visible, another faculty's plan hidden, drafts hidden, manager and non faculty behave like the other faculty page endpoints, unauthenticated 401.
- No existing endpoint or auth rule changes.
