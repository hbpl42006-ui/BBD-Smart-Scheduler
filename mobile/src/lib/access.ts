// Who may use the app and which tabs they see. The server decides (app_access in /auth/login/ and /auth/me/) and
// enforces every rule itself; this file only turns that answer into tabs. Older saved profiles without app_access
// fall back to the role, so the app still opens offline after an update.
export type AppAccess = {
  allowed: boolean;
  has_own_timetable: boolean;   // linked to a Faculty record: Home, Week, Workload and reminders
  can_browse: boolean;          // HOD, Dean, Timetable Coordinator, Super Admin: the read only Browse tab
  browse_scope_ready: boolean;  // false when an HOD or Dean has no departments set yet
  browse_scope: string;         // "All departments" or department names
  role_label: string;
};

export const APP_ROLES = ['FACULTY', 'HOD_OR_DEAN_APPROVER', 'TIMETABLE_COORDINATOR', 'SUPER_ADMIN'];
export const BROWSE_ROLES = ['HOD_OR_DEAN_APPROVER', 'TIMETABLE_COORDINATOR', 'SUPER_ADMIN'];
export const APP_REFUSED_MESSAGE = 'This app is for BBD University faculty and staff.';

const ROLE_LABELS: Record<string, string> = {
  FACULTY: 'Faculty', HOD_OR_DEAN_APPROVER: 'HOD or Dean', TIMETABLE_COORDINATOR: 'Timetable Coordinator', SUPER_ADMIN: 'Super Admin',
};

type WithAccess = { role: string; is_active?: boolean; faculty_id?: string | null; app_access?: AppAccess };

export function accessOf(user: WithAccess | null | undefined): AppAccess {
  if (!user) return { allowed: false, has_own_timetable: false, can_browse: false, browse_scope_ready: false, browse_scope: '', role_label: '' };
  if (user.app_access) return user.app_access;
  const browse = BROWSE_ROLES.includes(user.role);
  return {
    allowed: APP_ROLES.includes(user.role) && user.is_active !== false,
    has_own_timetable: user.role === 'FACULTY' || !!user.faculty_id,
    can_browse: browse, browse_scope_ready: browse, browse_scope: '',
    role_label: ROLE_LABELS[user.role] ?? user.role,
  };
}
