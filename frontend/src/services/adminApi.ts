import { UserRole } from '../config/constants';
import { authFetch } from './apiClient';

export interface BackendUserRecord {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  department?: string | null;
  avatar_url?: string | null;
  created_at?: string | null;
}

export async function fetchAllUsersFromApi(): Promise<BackendUserRecord[]> {
  const response = await authFetch('/admin/users');
  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(data.detail || 'שגיאה בטעינת רשימת המשתמשים מהשרת');
  }

  return data.users || [];
}

export async function updateUserRoleInApi(
  userId: string,
  role: UserRole
): Promise<BackendUserRecord> {
  const response = await authFetch(`/admin/users/${encodeURIComponent(userId)}/role`, {
    method: 'PATCH',
    body: JSON.stringify({ role }),
  });

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(data.detail || 'שגיאה בעדכון תפקיד המשתמש בשרת');
  }

  return data.user;
}

export interface ApprovedUserRecord {
  email: string;
  full_name: string;
  role: 'student' | 'lecturer' | 'admin' | string;
  course_codes?: string[] | string | null;
}

export type ApprovedUserRole = 'student' | 'lecturer' | 'admin';

export interface AddApprovedUserPayload {
  email: string;
  full_name: string;
  role: ApprovedUserRole;
  course_codes?: string[];
}

export interface CsvRowError {
  row?: number | string;
  line?: number | string;
  message?: string;
  error?: string;
  detail?: string;
}

export async function fetchApprovedUsersFromApi(): Promise<ApprovedUserRecord[]> {
  const response = await authFetch('/admin/approved-users');
  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(data.detail || 'שגיאה בטעינת הרשימה המאושרת מהשרת');
  }

  return data.approved_users || [];
}

export async function addApprovedUserToApi(
  payload: AddApprovedUserPayload
): Promise<ApprovedUserRecord | undefined> {
  const normalizedPayload = {
    email: payload.email.trim().toLowerCase(),
    full_name: payload.full_name.trim(),
    role: payload.role,
    course_codes: (payload.course_codes || [])
      .map((code) => code.trim().toUpperCase())
      .filter(Boolean),
  };

  const response = await authFetch('/admin/approved-users', {
    method: 'POST',
    body: JSON.stringify(normalizedPayload),
  });

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(
      typeof data?.detail === 'string'
        ? data.detail
        : data?.detail?.message || data?.message || 'שגיאה בהוספת המשתמש לרשימה המאושרת'
    );
  }

  return data.approved_user || data.user;
}

export async function importApprovedUsersCsvInApi(csvContent: string): Promise<any> {
  const response = await authFetch('/admin/approved-users/import', {
    method: 'POST',
    body: JSON.stringify({ csv: csvContent }),
  });

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    if (response.status === 400 && data?.detail?.errors) {
      const err: any = new Error(data?.detail?.message || 'שגיאות בקובץ ה-CSV');
      err.rowErrors = data.detail.errors;
      throw err;
    }
    throw new Error(
      typeof data?.detail === 'string'
        ? data.detail
        : data?.detail?.message || 'שגיאה בייבוא קובץ ה-CSV'
    );
  }

  return data;
}

export async function deleteApprovedUserFromApi(email: string): Promise<void> {
  const response = await authFetch(`/admin/approved-users/${encodeURIComponent(email)}`, {
    method: 'DELETE',
  });

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(data.detail || 'שגיאה במחיקת המשתמש מהרשימה המאושרת');
  }
}