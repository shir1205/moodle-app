import { authFetch } from "./apiClient";
import { downloadFile } from "./downloadFile";

// @ts-ignore
const API_BASE = (import.meta as any).env?.VITE_COURSES_API_URL || 'http://localhost:8002';

export type UserRole = 'LECTURER' | 'STUDENT' | 'ADMIN';

export interface AuthContext {
  userId: string;
  role: UserRole;
  token?: string; // מוכן למיזוג ה-JWT של צוות 1
}


async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'שגיאת שרת לא צפויה' }));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  return res.json();
}

// --- Story 19: Learning Units ---
export async function fetchUnits(courseId: string) {
  const res = await authFetch(`${API_BASE}/api/courses/${courseId}/units`);
  return handleResponse<any[]>(res);
}

export async function createUnit(
  auth: AuthContext,
  data: { course_id: string; title: string; description: string; order_index: number }
) {
  const res = await authFetch(`${API_BASE}/api/units`, {
    method: 'POST',
    body: JSON.stringify(data),
  });
  return handleResponse(res);
}

// --- Story 20: Course Materials ---
export async function fetchMaterials(courseId: string) {
  const res = await authFetch(`${API_BASE}/api/courses/${encodeURIComponent(courseId)}/materials`);
  return handleResponse<any[]>(res);
}

export async function uploadMaterial(
  auth: AuthContext,
  courseId: string,
  formData: FormData
) {
  const res = await authFetch(`${API_BASE}/api/courses/${courseId}/materials`, {
    method: 'POST',
    body: formData,
  });
  return handleResponse(res);
}

// --- Stories 22 & 25: Assignments (Draft / Published) ---
export async function fetchAssignments(auth: AuthContext, courseId: string) {
  const res = await authFetch(`${API_BASE}/api/courses/${courseId}/assignments`, {
  });
  return handleResponse<any[]>(res);
}

export async function createAssignment(
  auth: AuthContext,
  data: {
    course_id: string;
    unit_id?: string | null;
    title: string;
    instructions: string;
    due_date: string;
    max_grade: number;
    status: 'draft' | 'published';
  }
) {
  const res = await authFetch(`${API_BASE}/api/assignments`, {
    method: 'POST',
    body: JSON.stringify(data),
  });
  return handleResponse(res);
}

export async function publishAssignment(auth: AuthContext, assignmentId: string) {
  const res = await authFetch(`${API_BASE}/api/assignments/${assignmentId}/publish`, {
    method: 'PATCH',
  });
  return handleResponse(res);
}

// --- Story 26: Student Submissions ---
export async function submitSolution(
  auth: AuthContext,
  assignmentId: string,
  file: File
) {
  const formData = new FormData();
  formData.append('file', file);

  const res = await authFetch(
    `${API_BASE}/api/assignments/${assignmentId}/submit`,
    {
      method: 'POST',
      body: formData,
    }
  );
  return handleResponse(res);
}

export async function fetchStudentSubmission(
  assignmentId: string,
  studentId: string
) {
  const res = await authFetch(
    `${API_BASE}/api/assignments/${encodeURIComponent(assignmentId)}/submissions?student_id=${encodeURIComponent(studentId)}`
  );
  return handleResponse<any[]>(res);
}

export interface PublishedGrade {
  grade: number;
  feedback: string;
  published_at: string;
}

export async function fetchMyAssignmentGrade(
  assignmentId: string,
  signal?: AbortSignal
): Promise<PublishedGrade | null> {
  const response = await authFetch(
    `${API_BASE}/api/assignments/${encodeURIComponent(assignmentId)}/my-grade`,
    { signal }
  );

  if (response.status === 404) {
    return null;
  }

  return handleResponse<PublishedGrade>(response);
}

export interface MySubmission {
  id: string;
  assignment_id: string | null;
  file_name: string;
  submitted_at: string | null;
  assignment_title?: string | null;
  course_id?: string | null;
  course_code?: string | null;
  course_title?: string | null;
  grade?: number | null;
  feedback?: string | null;
}

export async function fetchMySubmissions(
  signal?: AbortSignal
): Promise<MySubmission[]> {
  const response = await authFetch(`${API_BASE}/api/me/submissions`, { signal });
  return handleResponse<MySubmission[]>(response);
}
export interface GradeDraftInput {
  grade: number;
  feedback: string;
}

export interface GradingGrade extends GradeDraftInput {
  published_at: string | null;
}

export interface GradingSubmissionsResponse {
  assignment: {
    course_id: string;
    title: string;
    max_grade: number;
    due_date?: string;
  };
  submissions: {
    id: string;
    file_name: string;
    submitted_at: string | null;
    submission_grades: GradingGrade | null;
  }[];
}

export async function fetchGradingSubmissions(
  assignmentId: string,
  signal?: AbortSignal
): Promise<GradingSubmissionsResponse> {
  const url = `${API_BASE}/api/assignments/${encodeURIComponent(assignmentId)}/grading-submissions`;
  return handleResponse<GradingSubmissionsResponse>(await authFetch(url, { signal }));
}

export async function saveGradeDraft(
  submissionId: string,
  draft: GradeDraftInput
): Promise<GradingGrade> {
  const url = `${API_BASE}/api/submissions/${encodeURIComponent(submissionId)}/grade`;
  const response = await authFetch(url, {
    method: 'PUT',
    body: JSON.stringify(draft),
  });
  return handleResponse<GradingGrade>(response);
}

export async function publishSubmissionGrade(
  submissionId: string
): Promise<GradingGrade> {
  const url = `${API_BASE}/api/submissions/${encodeURIComponent(submissionId)}/grade/publish`;
  const response = await authFetch(url, { method: 'POST' });
  return handleResponse<GradingGrade>(response);
}

export async function updateCourseMaterial(
  courseId: string,
  materialId: string,
  changes: { title: string; description: string }
): Promise<void> {
  const response = await authFetch(
    `${API_BASE}/api/courses/${encodeURIComponent(courseId)}/materials/${encodeURIComponent(materialId)}`,
    { method: 'PATCH', body: JSON.stringify(changes) }
  );

  if (!response.ok) await handleResponse(response);
}

export async function deleteCourseMaterial(
  courseId: string,
  materialId: string
): Promise<void> {
  const response = await authFetch(
    `${API_BASE}/api/courses/${encodeURIComponent(courseId)}/materials/${encodeURIComponent(materialId)}`,
    { method: 'DELETE' }
  );

  if (!response.ok) await handleResponse(response);
}

export interface RealCourse {
  id: string;
  institution_id: string;
  code: string;
  title: string;
  lecturer_id: string;
  semester: string;
  description?: string;
  department?: string;
  lecturer_name?: string;
  units_count?: number;
  materials_count?: number;
  progress_percent?: number;
}

export async function fetchMyCourses(signal?: AbortSignal): Promise<RealCourse[]> {
  const res = await authFetch(`${API_BASE}/api/courses`, { signal });
  return handleResponse<RealCourse[]>(res);
}

export async function createRealCourse(payload: {
  institution_id?: string;
  code: string;
  title: string;
  semester: string;
  lecturer_id?: string;
  description?: string;
  department?: string;
}): Promise<RealCourse> {
  const res = await authFetch(`${API_BASE}/api/courses`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  return handleResponse<RealCourse>(res);
}

export async function enrollStudentInCourse(
  courseId: string,
  userId?: string,
  email?: string
): Promise<any> {
  const res = await authFetch(
    `${API_BASE}/api/courses/${encodeURIComponent(courseId)}/enrollments`,
    {
      method: 'POST',
      body: JSON.stringify({ user_id: userId, email, role: 'student' }),
    }
  );
  return handleResponse(res);
}

export async function unenrollStudentFromCourse(courseId: string, studentUserId: string): Promise<void> {
  const res = await authFetch(
    `${API_BASE}/api/courses/${encodeURIComponent(courseId)}/enrollments/${encodeURIComponent(studentUserId)}`,
    { method: 'DELETE' }
  );
  if (!res.ok) await handleResponse(res);
}

// --- Course edit / students / single assignment (Team 2 main-route sync) ---
export async function updateRealCourse(
  courseId: string,
  changes: {
    title?: string;
    code?: string;
    semester?: string;
    description?: string;
    department?: string;
    lecturer_id?: string;
  }
): Promise<RealCourse> {
  const res = await authFetch(`${API_BASE}/api/courses/${encodeURIComponent(courseId)}`, {
    method: 'PATCH',
    body: JSON.stringify(changes),
  });
  return handleResponse<RealCourse>(res);
}

export interface CourseStudent {
  id: string;
  email: string;
  full_name: string;
}

export async function fetchCourseStudents(
  courseId: string,
  signal?: AbortSignal
): Promise<CourseStudent[]> {
  const res = await authFetch(
    `${API_BASE}/api/courses/${encodeURIComponent(courseId)}/students`,
    { signal }
  );
  return handleResponse<CourseStudent[]>(res);
}

export async function fetchAssignmentById(
  assignmentId: string,
  signal?: AbortSignal
): Promise<any> {
  const res = await authFetch(
    `${API_BASE}/api/assignments/${encodeURIComponent(assignmentId)}`,
    { signal }
  );
  return handleResponse<any>(res);
}

export async function updateAssignmentOnApi(
  assignmentId: string,
  changes: {
    unit_id?: string | null;
    title?: string;
    instructions?: string;
    due_date?: string;
    max_grade?: number;
    allowed_formats?: string[];
    status?: 'draft' | 'published';
  }
): Promise<any> {
  const res = await authFetch(
    `${API_BASE}/api/assignments/${encodeURIComponent(assignmentId)}`,
    { method: 'PATCH', body: JSON.stringify(changes) }
  );
  return handleResponse<any>(res);
}

export async function deleteAssignmentOnApi(assignmentId: string): Promise<void> {
  const res = await authFetch(
    `${API_BASE}/api/assignments/${encodeURIComponent(assignmentId)}`,
    { method: 'DELETE' }
  );
  if (!res.ok) await handleResponse(res);
}

export async function deleteUnit(unitId: string): Promise<void> {
  const res = await authFetch(`${API_BASE}/api/units/${encodeURIComponent(unitId)}`, {
    method: 'DELETE',
  });
  if (!res.ok) await handleResponse(res);
}

export interface UserCourseAssignments {
  student_course_ids: string[];
  lecturer_course_ids: string[];
}

/** לאדמין: הקורסים שהמשתמש רשום אליהם כסטודנט / משויך אליהם כמרצה */
export async function fetchUserCourseAssignments(userId: string): Promise<UserCourseAssignments> {
  const res = await authFetch(`${API_BASE}/api/users/${encodeURIComponent(userId)}/courses`);
  return handleResponse<UserCourseAssignments>(res);
}

/** ליקוי 5: קישור חתום וזמני להגשה (השרת בודק הרשאה) והורדה בשם המקורי. */
export async function downloadSubmission(submissionId: string): Promise<void> {
  const res = await authFetch(
    `${API_BASE}/api/submissions/${encodeURIComponent(submissionId)}/download`
  );
  const link = await handleResponse<{ url: string; file_name: string }>(res);
  await downloadFile(link.url, link.file_name);
}