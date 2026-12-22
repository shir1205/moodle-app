/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */
import React, { useState, useEffect } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { AuthService } from '../services/authService';
import { CourseService } from '../services/courseService';
import { AnalyticsService } from '../services/analyticsService';
import { NotificationService } from '../services/notificationService';
import {
  fetchAllUsersFromApi,
  updateUserRoleInApi,
  fetchApprovedUsersFromApi,
  addApprovedUserToApi,
  importApprovedUsersCsvInApi,
  deleteApprovedUserFromApi,
  BackendUserRecord,
  ApprovedUserRecord,
  ApprovedUserRole,
} from '../services/adminApi';
import { User, AuditLogEntry, SystemSettings, Course } from '../types';
import {
  enrollStudentInCourse,
  fetchUserCourseAssignments,
  unenrollStudentFromCourse,
} from '../services/coursesApi';
import { Modal } from '../components/common/Modal';
import { ROLES, ROLE_LABELS, UserRole } from '../config/constants';
import {
  Shield,
  Users,
  Settings,
  History,
  Activity,
  Mail,
  AlertTriangle,
  Search,
  RefreshCw,
  Server,
  Plus,
  BookOpen,
  Edit2,
} from 'lucide-react';

export const AdminControlPage: React.FC = () => {
  const { currentUser, refreshUsers } = useAuth();
  const { showToast } = useToast();

  // ספרינט 4 (ליקוי 16): הלשונית נקבעת לפי הכתובת, כך שכל קישור בתפריט פותח את הלשונית שלו,
  // גם אחרי רענון. לחיצה על לשונית מעדכנת את הכתובת.
  type AdminTab = 'control' | 'users' | 'audit';
  const location = useLocation();
  const navigate = useNavigate();
  const tabFromPath = (path: string): AdminTab =>
    path.startsWith('/admin/users') ? 'users' : path.startsWith('/admin/audit') ? 'audit' : 'control';
  const TAB_PATHS: Record<AdminTab, string> = {
    control: '/admin/control',
    users: '/admin/users',
    audit: '/admin/audit',
  };
  const activeTab = tabFromPath(location.pathname);
  const setActiveTab = (tab: AdminTab) => {
    if (tab !== activeTab) navigate(TAB_PATHS[tab]);
  };

  // ספרינט 4 (ליקוי 15): אישור לפני מחיקה מהרשימה המאושרת
  const [pendingDeleteApproved, setPendingDeleteApproved] = useState<{ email: string; name: string } | null>(null);
  const [deletingApproved, setDeletingApproved] = useState(false);

  // System Settings state
  const [settings, setSettings] = useState<SystemSettings>(() =>
    AnalyticsService.getSystemSettings()
  );
  const [minGrade, setMinGrade] = useState<number>(settings.minGradeThreshold);
  const [missedThreshold, setMissedThreshold] = useState<number>(
    settings.missedSubmissionsThreshold
  );

  // Notification stats
  const [deliveryStats, setDeliveryStats] = useState(() =>
    NotificationService.getDeliveryStats()
  );
  const [notificationsLog, setNotificationsLog] = useState(() =>
    NotificationService.getAllNotificationsLog()
  );

  // User Management state
  const [usersList, setUsersList] = useState<User[]>([]);
  const [loadingUsers, setLoadingUsers] = useState<boolean>(false);
  const [usersError, setUsersError] = useState<string | null>(null);
  const [savingRole, setSavingRole] = useState(false);
  const [userSearch, setUserSearch] = useState('');
  const [editingUser, setEditingUser] = useState<User | null>(null);
  const [targetRole, setTargetRole] = useState<UserRole>(ROLES.STUDENT);
  const [targetCourseIds, setTargetCourseIds] = useState<string[]>([]);
  // שיוכי הקורסים הקיימים של המשתמש בפועל (מ-Supabase), כדי להציג אותם מסומנים ולא ליצור רישום כפול
  const [currentAssignments, setCurrentAssignments] = useState<{
    student: string[];
    lecturer: string[];
  }>({ student: [], lecturer: [] });
  const [loadingAssignments, setLoadingAssignments] = useState(false);
  const [showRoleConfirmModal, setShowRoleConfirmModal] = useState(false);

  // Approved Users & CSV Import state
  const [approvedUsers, setApprovedUsers] = useState<ApprovedUserRecord[]>([]);
  const [approvedSearch, setApprovedSearch] = useState('');
  const [csvText, setCsvText] = useState('');
  const [csvRowErrors, setCsvRowErrors] = useState<any[]>([]);
  const [importingCsv, setImportingCsv] = useState(false);

  // Single Approved User form state (Story 1.5)
  const [singleEmail, setSingleEmail] = useState('');
  const [singleFullName, setSingleFullName] = useState('');
  const [singleRole, setSingleRole] = useState<ApprovedUserRole>('student');
  const [singleCourseCodes, setSingleCourseCodes] = useState('');
  const [addingSingleUser, setAddingSingleUser] = useState(false);
  const [singleUserError, setSingleUserError] = useState('');

  // Audit Log state
  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>(() =>
    AuthService.getAuditLogs()
  );

  // כל קורסי המוסד נטענים מה-backend (אדמין מקבל את כולם)
  const [courses, setCourses] = useState<Course[]>([]);
  const [coursesError, setCoursesError] = useState('');
  const [editingCourse, setEditingCourse] = useState<Course | null>(null);
  const [courseForm, setCourseForm] = useState({
    title: '',
    code: '',
    semester: '',
    department: '',
    lecturerId: '',
  });
  const [savingCourse, setSavingCourse] = useState(false);

  const loadCourses = async () => {
    try {
      setCourses(await CourseService.fetchMyCoursesFromApi());
      setCoursesError('');
    } catch (err: any) {
      setCoursesError(err?.message || 'לא ניתן לטעון את רשימת הקורסים מהשרת');
    }
  };

  const lecturersList = usersList.filter((u) => u.role === ROLES.LECTURER);

  const handleOpenEditCourse = (course: Course) => {
    setEditingCourse(course);
    setCourseForm({
      title: course.title,
      code: course.code,
      semester: course.semester,
      department: course.department,
      lecturerId: course.lecturerId,
    });
  };

  const handleSaveCourse = async () => {
    if (!editingCourse) return;
    setSavingCourse(true);
    try {
      await CourseService.updateCourseOnServer(editingCourse.id, {
        title: courseForm.title,
        code: courseForm.code,
        semester: courseForm.semester,
        department: courseForm.department,
        lecturerId: courseForm.lecturerId || undefined,
      });
      await loadCourses();
      setEditingCourse(null);
      showToast('פרטי הקורס והמרצה האחראי עודכנו בהצלחה', 'success');
    } catch (err: any) {
      showToast(err?.message || 'עדכון הקורס נכשל', 'error');
    } finally {
      setSavingCourse(false);
    }
  };

  const mapBackendUser = (u: BackendUserRecord): User => ({
    id: u.id,
    name: u.full_name || u.email.split('@')[0],
    email: u.email,
    role: (u.role as UserRole) || ROLES.STUDENT,
    department: u.department || 'לא הוגדרה מחלקה',
    avatarUrl:
      u.avatar_url ||
      `https://api.dicebear.com/7.x/initials/svg?seed=${encodeURIComponent(u.full_name || u.email)}`,
    isVerified: true,
    twoFactorEnabled: false,
    hasSetupTwoFactor: false,
    registeredAt: u.created_at || new Date().toISOString(),
    assignedCourseIds: [],
    status: 'active',
  });

  const loadUsersFromBackend = async () => {
    setLoadingUsers(true);
    setUsersError(null);
    try {
      const backendUsers = await fetchAllUsersFromApi();
      setUsersList(backendUsers.map(mapBackendUser));
    } catch (err: any) {
      console.error('Failed to load users from backend:', err);
      const rawMessage = err?.message || '';
      const isNetworkError =
        rawMessage.includes('Failed to fetch') ||
        rawMessage.includes('NetworkError') ||
        rawMessage.includes('Load failed');
      const friendlyMessage = isNetworkError
        ? 'לא ניתן להתחבר לשרת כרגע — בדוק שהשרת פעיל ונסה שוב'
        : rawMessage || 'לא ניתן לטעון את רשימת המשתמשים ממסד הנתונים';
      setUsersError(friendlyMessage);
      setUsersList([]);
      showToast(friendlyMessage, 'error');
    } finally {
      setLoadingUsers(false);
    }
  };

  const loadApprovedUsers = async () => {
    try {
      const list = await fetchApprovedUsersFromApi();
      setApprovedUsers(list);
    } catch (err: any) {
      showToast(err?.message || 'שגיאה בטעינת הרשימה המאושרת', 'error');
    }
  };

  useEffect(() => {
    loadUsersFromBackend();
    loadCourses();
    if (activeTab === 'users') {
      loadApprovedUsers();
    }
  }, [activeTab]);

  const filteredUsers = usersList.filter(
    (u) =>
      u.name.toLowerCase().includes(userSearch.toLowerCase()) ||
      u.email.toLowerCase().includes(userSearch.toLowerCase()) ||
      (u.department || '').toLowerCase().includes(userSearch.toLowerCase())
  );

  const filteredApprovedUsers = approvedUsers.filter((u) => {
    const q = approvedSearch.toLowerCase();
    const coursesStr = Array.isArray(u.course_codes)
      ? u.course_codes.join(';').toLowerCase()
      : String(u.course_codes || '').toLowerCase();
    return (
      u.email.toLowerCase().includes(q) ||
      (u.full_name || '').toLowerCase().includes(q) ||
      (u.role || '').toLowerCase().includes(q) ||
      coursesStr.includes(q)
    );
  });

  const handleAddSingleApprovedUser = async (e: React.FormEvent) => {
    e.preventDefault();
    setSingleUserError('');

    const email = singleEmail.trim().toLowerCase();
    const fullName = singleFullName.trim();
    const parts = email.split('@');
    const isValidEmail =
      Boolean(email) &&
      parts.length === 2 &&
      Boolean(parts[0]) &&
      parts[1].includes('.') &&
      !parts[1].startsWith('.') &&
      !parts[1].endsWith('.') &&
      !parts[1].includes('..') &&
      !email.includes(' ');

    if (!isValidEmail) {
      setSingleUserError('כתובת דוא״ל לא תקינה');
      return;
    }
    if (!fullName) {
      setSingleUserError('יש להזין שם מלא');
      return;
    }

    const courseCodes = Array.from(
      new Set(
        singleCourseCodes
          .split(/[;,|]/)
          .map((code) => code.trim().toUpperCase())
          .filter(Boolean)
      )
    );

    setAddingSingleUser(true);
    try {
      await addApprovedUserToApi({
        email,
        full_name: fullName,
        role: singleRole,
        course_codes: courseCodes,
      });
      setSingleEmail('');
      setSingleFullName('');
      setSingleRole('student');
      setSingleCourseCodes('');
      await loadApprovedUsers();
      showToast(`${email} נוסף/עודכן ברשימה המאושרת בהצלחה!`, 'success');
    } catch (err: any) {
      const msg = err?.message || 'שגיאה בהוספת המשתמש לרשימה המאושרת';
      setSingleUserError(msg);
      showToast(msg, 'error');
    } finally {
      setAddingSingleUser(false);
    }
  };

  const handleCsvFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    setCsvText(text);
    setCsvRowErrors([]);
  };

  const handleImportCsvSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!csvText.trim()) {
      showToast('יש לבחור קובץ CSV או להדביק תוכן CSV', 'error');
      return;
    }
    setImportingCsv(true);
    setCsvRowErrors([]);
    try {
      await importApprovedUsersCsvInApi(csvText);
      setCsvText('');
      await loadApprovedUsers();
      showToast('קובץ ה-CSV יובא והרשימה המאושרת עודכנה בהצלחה!', 'success');
    } catch (err: any) {
      if (Array.isArray(err?.rowErrors) && err.rowErrors.length > 0) {
        setCsvRowErrors(err.rowErrors);
      }
      showToast(err?.message || 'נמצאו שגיאות בייבוא ה-CSV', 'error');
    } finally {
      setImportingCsv(false);
    }
  };

  const handleDeleteApprovedUser = async (email: string) => {
    setDeletingApproved(true);
    try {
      await deleteApprovedUserFromApi(email);
      setApprovedUsers((prev) => prev.filter((item) => item.email !== email));
      showToast(`${email} הוסר מהרשימה המאושרת`, 'success');
      setPendingDeleteApproved(null);
    } catch (err: any) {
      showToast(err?.message || 'שגיאה במחיקה מהרשימה המאושרת', 'error');
    } finally {
      setDeletingApproved(false);
    }
  };

  const handleUpdateSettings = (e: React.FormEvent) => {
    e.preventDefault();
    const updated = AnalyticsService.updateSystemSettings({
      minGradeThreshold: Number(minGrade),
      missedSubmissionsThreshold: Number(missedThreshold),
    });
    setSettings(updated);
    showToast('ספי האזהרה המקומיים עודכנו בהצלחה', 'success');
  };

  const handleRefreshLogs = () => {
    setDeliveryStats(NotificationService.getDeliveryStats());
    setNotificationsLog(NotificationService.getAllNotificationsLog());
    setAuditLogs(AuthService.getAuditLogs());
    loadUsersFromBackend();
    if (activeTab === 'users') {
      loadApprovedUsers();
    }
    showToast('יומני המערכת רועננו', 'info');
  };

  const assignedIdsForRole = (
    role: UserRole,
    source: { student: string[]; lecturer: string[] } = currentAssignments
  ): string[] =>
    role === ROLES.LECTURER ? source.lecturer : role === ROLES.STUDENT ? source.student : [];

  const handleOpenEditUser = (user: User) => {
    setEditingUser(user);
    setTargetRole(user.role);
    setTargetCourseIds([]);
    setCurrentAssignments({ student: [], lecturer: [] });
    setLoadingAssignments(true);

    fetchUserCourseAssignments(user.id)
      .then((res) => {
        const loaded = { student: res.student_course_ids, lecturer: res.lecturer_course_ids };
        setCurrentAssignments(loaded);
        setTargetCourseIds(assignedIdsForRole(user.role, loaded));
      })
      .catch((err: any) => {
        showToast(err?.message || 'לא ניתן לטעון את שיוכי הקורסים הקיימים של המשתמש', 'error');
      })
      .finally(() => setLoadingAssignments(false));
  };

  const handleCourseAssignmentToggle = (courseId: string) => {
    setTargetCourseIds((prev) =>
      prev.includes(courseId) ? prev.filter((id) => id !== courseId) : [...prev, courseId]
    );
  };

  const courseLabel = (id: string) => courses.find((c) => c.id === id)?.code || id;

  // מה באמת ישתנה בשמירה (בהשוואה למצב הקיים ב-Supabase)
  const initialIds = assignedIdsForRole(targetRole);
  const addedCourseIds =
    targetRole === ROLES.ADMIN ? [] : targetCourseIds.filter((id) => !initialIds.includes(id));
  const removedCourseIds =
    targetRole === ROLES.STUDENT ? initialIds.filter((id) => !targetCourseIds.includes(id)) : [];
  const roleChanged = Boolean(editingUser && targetRole !== editingUser.role);
  const hasChanges = roleChanged || addedCourseIds.length > 0 || removedCourseIds.length > 0;

  const handleConfirmRoleChange = async () => {
    if (!editingUser || !currentUser || savingRole) return;

    setSavingRole(true);
    try {
      if (roleChanged) {
        await updateUserRoleInApi(editingUser.id, targetRole);
      }

      // רק ההפרשים: מוסיפים שיוך שלא היה, ומסירים שיוך שהוסר. לעולם לא רישום כפול לאותו קורס.
      for (const courseId of addedCourseIds) {
        if (targetRole === ROLES.LECTURER) {
          await CourseService.updateCourseOnServer(courseId, { lecturerId: editingUser.id });
        } else if (targetRole === ROLES.STUDENT) {
          await enrollStudentInCourse(courseId, editingUser.id);
        }
      }
      for (const courseId of removedCourseIds) {
        await unenrollStudentFromCourse(courseId, editingUser.id);
      }

      await loadUsersFromBackend();
      await loadCourses();

      if (roleChanged) {
        AuthService.updateUserRole(currentUser.id, editingUser.id, targetRole, targetCourseIds);
        refreshUsers();
        setAuditLogs(AuthService.getAuditLogs());
      }
      setShowRoleConfirmModal(false);
      setEditingUser(null);
      showToast(
        roleChanged
          ? `תפקידו של ${editingUser.name} עודכן בהצלחה ל-${ROLE_LABELS[targetRole]}!`
          : `שיוך הקורסים של ${editingUser.name} עודכן בהצלחה`,
        'success'
      );
    } catch (err: any) {
      showToast(err?.message || 'שגיאה בעדכון המשתמש', 'error');
    } finally {
      setSavingRole(false);
    }
  };

  const handleReset2FA = (targetUser: User) => {
    if (!currentUser) return;
    AuthService.resetLecturer2FA(targetUser.id, currentUser.id);
    refreshUsers();
    setAuditLogs(AuthService.getAuditLogs());
    showToast(`אימות דו-שלבי אופס בהצלחה עבור ${targetUser.name}`, 'success');
  };

  return (
    <div className="space-y-6 max-w-6xl mx-auto">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-slate-200 dark:border-slate-800">
        <div>
          <h1 className="text-2xl font-extrabold text-slate-900 dark:text-white flex items-center gap-2">
            <Shield className="w-6 h-6 text-indigo-600" />
            <span>בקרת מערכת ואנליטיקה אדמיניסטרטיבית (Admin Control Hub)</span>
          </h1>
          <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400 mt-1">
            ניהול משתמשים והרשאות, ניטור התראות ושרתי דוא״ל, הגדרת ספי סיכון כיתתיים ויומן ביקורת
          </p>
        </div>
        <div className="flex items-center gap-2.5 shrink-0">
          <Link
            to="/admin/create-course"
            className="px-3.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold shadow-sm flex items-center gap-1.5 transition-colors"
          >
            <Plus className="w-4 h-4" />
            <span>פתיחת קורס חדש</span>
          </Link>
          <button
            onClick={handleRefreshLogs}
            className="px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 flex items-center gap-1.5 shadow-sm"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>רענן נתונים ויומנים</span>
          </button>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex border-b border-slate-200 dark:border-slate-800 gap-4">
        <button
          onClick={() => setActiveTab('control')}
          className={`pb-3 text-sm font-bold border-b-2 transition-colors flex items-center gap-1.5 ${
            activeTab === 'control'
              ? 'border-indigo-600 text-indigo-600 dark:text-indigo-400'
              : 'border-transparent text-slate-500 hover:text-slate-800'
          }`}
        >
          <Activity className="w-4 h-4" />
          <span>בקרת אנליטיקה והתראות</span>
        </button>
        <button
          onClick={() => setActiveTab('users')}
          className={`pb-3 text-sm font-bold border-b-2 transition-colors flex items-center gap-1.5 ${
            activeTab === 'users'
              ? 'border-indigo-600 text-indigo-600 dark:text-indigo-400'
              : 'border-transparent text-slate-500 hover:text-slate-800'
          }`}
        >
          <Users className="w-4 h-4" />
          <span>ניהול משתמשים והרשאות</span>
        </button>
        <button
          onClick={() => setActiveTab('audit')}
          className={`pb-3 text-sm font-bold border-b-2 transition-colors flex items-center gap-1.5 ${
            activeTab === 'audit'
              ? 'border-indigo-600 text-indigo-600 dark:text-indigo-400'
              : 'border-transparent text-slate-500 hover:text-slate-800'
          }`}
        >
          <History className="w-4 h-4" />
          <span>יומן ביקורת (Audit Log)</span>
        </button>
      </div>

      {/* TAB 1: S4-T6 ADMIN CONTROL & MONITORING */}
      {activeTab === 'control' && (
        <div className="space-y-6">
          {/* 4 Telemetry Cards */}
          <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
            <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm">
              <div className="text-xs text-slate-500 font-semibold mb-1">התראות שנשלחו היום</div>
              <div className="text-2xl font-black text-indigo-600 dark:text-indigo-400 tabular-nums">
                {deliveryStats.todayTotal}
              </div>
              <div className="text-[11px] text-slate-400 mt-0.5">
                {deliveryStats.todayInApp} באתר · {deliveryStats.todayEmail} בדוא״ל
              </div>
            </div>
            <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm">
              <div className="text-xs text-slate-500 font-semibold mb-1">שיעור הצלחת מיילים</div>
              <div className="text-2xl font-black text-emerald-600 dark:text-emerald-400 tabular-nums">
                {deliveryStats.emailSuccessRate !== null
                  ? `${deliveryStats.emailSuccessRate}%`
                  : 'לא זמין'}
              </div>
              <div className="text-[11px] text-slate-400 mt-0.5">
                {deliveryStats.emailSuccessRate !== null
                  ? 'מתוך הודעות הדוא״ל שתועדו היום'
                  : 'אין נתוני שליחת מיילים מהשרת'}
              </div>
            </div>
            <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm">
              <div className="text-xs text-slate-500 font-semibold mb-1">זמן תגובת אנליטיקה</div>
              <div className="text-lg font-bold text-slate-500 dark:text-slate-400">לא זמין</div>
              <div className="text-[11px] text-slate-400 mt-0.5">
                מדד זמן תגובה טרם חובר לשרת (יעד: &lt; 2000ms)
              </div>
            </div>
            <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm">
              <div className="text-xs text-slate-500 font-semibold mb-1">סטטוס שרת הדואר</div>
              <div className="text-lg font-bold text-slate-500 dark:text-slate-400 flex items-center gap-2">
                <span className="w-2.5 h-2.5 rounded-full bg-slate-400" />
                <span>לא זמין בשרת</span>
              </div>
              <div className="text-[11px] text-slate-400 mt-0.5">
                ניטור SMTP בזמן אמת אינו מחובר לשרת
              </div>
            </div>
          </div>

          {/* System Settings & Thresholds Configuration */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            {/* Editable Academic Thresholds */}
            <form
              onSubmit={handleUpdateSettings}
              className="p-6 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm space-y-4"
            >
              <div className="flex items-center gap-2">
                <Settings className="w-5 h-5 text-indigo-600" />
                <h3 className="text-base font-bold text-slate-900 dark:text-white">
                  הגדרת ספי אזהרה אוטומטיים (At-Risk Thresholds)
                </h3>
              </div>
              <p className="text-xs text-slate-500">
                עדכון ספים מקומי לתצוגה; ברירת המחדל בשרת האנליטיקה היא ציון 60 ו-2 מטלות חסרות.
              </p>
              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                  סף ציון מעבר מינימלי (נקודות)
                </label>
                <input
                  type="number"
                  min={40}
                  max={80}
                  value={minGrade}
                  onChange={(e) => setMinGrade(Number(e.target.value))}
                  className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800"
                />
                <div className="text-[11px] text-slate-400 mt-0.5">ברירת מחדל: 60</div>
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                  סף מטלות שלא הוגשו (שמועדן חלף)
                </label>
                <input
                  type="number"
                  min={1}
                  max={5}
                  value={missedThreshold}
                  onChange={(e) => setMissedThreshold(Number(e.target.value))}
                  className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800"
                />
                <div className="text-[11px] text-slate-400 mt-0.5">
                  סטודנט עם כמות זו של מטלות חסרות יסומן אוטומטית בסיכון (ברירת מחדל: 2)
                </div>
              </div>
              <div className="pt-2">
                <button
                  type="submit"
                  className="w-full py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold rounded-xl transition-colors shadow-sm"
                >
                  שמור הגדרות מקומיות
                </button>
              </div>
            </form>

            {/* SMTP Diagnostics */}
            <div className="p-6 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm space-y-4">
              <div className="flex items-center gap-2">
                <Server className="w-5 h-5 text-teal-600" />
                <h3 className="text-base font-bold text-slate-900 dark:text-white">
                  בדיקת תקינות שרת דואר יוצא (SMTP Test)
                </h3>
              </div>
              <p className="text-xs text-slate-500">
                בדיקת תקשורת עם שרת ה-SMTP לשליחת הודעות אימות, ציונים והתראות עידוד לסטודנטים.
              </p>
              <div className="p-3.5 rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 text-xs text-amber-800 dark:text-amber-200 flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
                <span>נתוני SMTP ובדיקת חיבור בזמן אמת אינם זמינים כרגע מהשרת.</span>
              </div>

              <button
                type="button"
                disabled
                className="w-full py-2.5 bg-slate-200 dark:bg-slate-800 text-slate-500 dark:text-slate-400 text-xs font-bold rounded-xl flex items-center justify-center gap-2 cursor-not-allowed"
              >
                <Mail className="w-4 h-4" />
                <span>בדיקת חיבור SMTP אינה זמינה בשרת כרגע</span>
              </button>
            </div>
          </div>

          {/* Real-time Notification Dispatch Log */}
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-6 shadow-sm space-y-4">
            <h3 className="text-base font-bold text-slate-900 dark:text-white">
              יומן שליחת התראות אחרונות (Notification Log)
            </h3>
            {notificationsLog.length === 0 ? (
              <div className="py-10 text-center text-xs text-slate-500 dark:text-slate-400 border border-dashed border-slate-200 dark:border-slate-700 rounded-xl">
                אין רשומות ביומן שליחת ההתראות להצגה כרגע.
              </div>
            ) : (
              <div className="overflow-x-auto max-h-72">
                <table className="w-full text-start text-xs border-collapse">
                  <thead>
                    <tr className="border-b border-slate-200 dark:border-slate-800 text-slate-400">
                      <th className="py-2 px-3 text-start">זמן</th>
                      <th className="py-2 px-3 text-start">נמען</th>
                      <th className="py-2 px-3 text-start">סוג</th>
                      <th className="py-2 px-3 text-start">כותרת ההתראה</th>
                      <th className="py-2 px-3 text-start">ערוץ שליחה</th>
                      <th className="py-2 px-3 text-start">סטטוס דוא״ל</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {notificationsLog.slice(0, 10).map((log) => (
                      <tr key={log.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                        <td className="py-2.5 px-3 tabular-nums text-slate-400">
                          {new Date(log.createdAt).toLocaleTimeString('he-IL')}
                        </td>
                        <td className="py-2.5 px-3 font-semibold">{log.userId}</td>
                        <td className="py-2.5 px-3">{log.type}</td>
                        <td className="py-2.5 px-3 max-w-xs truncate font-medium">{log.title}</td>
                        <td className="py-2.5 px-3">
                          {log.channel === 'both' ? 'באתר + מייל' : 'באתר'}
                        </td>
                        <td className="py-2.5 px-3">
                          {log.emailStatus === 'delivered' ? (
                            <span className="text-emerald-600 font-bold">נמסר ✓</span>
                          ) : log.emailStatus === 'failed' ? (
                            <span className="text-rose-600 font-bold">נכשל ✗</span>
                          ) : (
                            <span className="text-slate-400">-</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: USER MANAGEMENT TABLE, ROLE EDITING & APPROVED USERS */}
      {activeTab === 'users' && (
        <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-6 shadow-sm space-y-6">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white">
                1. משתמשים רשומים במערכת
              </h2>
              <p className="text-xs text-slate-500">
                מי שכבר נרשם ויש לו חשבון פעיל. כאן משנים תפקיד ומשייכים לקורסים.
              </p>
            </div>
            <div className="relative w-full sm:w-64">
              <Search className="w-4 h-4 text-slate-400 absolute start-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={userSearch}
                onChange={(e) => setUserSearch(e.target.value)}
                placeholder="חיפוש משתמש לפי שם או דוא״ל..."
                className="w-full ps-9 pe-3 py-1.5 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800"
              />
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-start text-xs border-collapse">
              <thead>
                <tr className="border-b border-slate-200 dark:border-slate-800 text-slate-400">
                  <th className="py-2.5 px-3 text-start">שם המשתמש</th>
                  <th className="py-2.5 px-3 text-start">כתובת דוא״ל</th>
                  <th className="py-2.5 px-3 text-start">תפקיד</th>
                  <th className="py-2.5 px-3 text-start">אימות דו-שלבי</th>
                  <th className="py-2.5 px-3 text-start">מחלקה</th>
                  <th className="py-2.5 px-3 text-start">תאריך רישום</th>
                  <th className="py-2.5 px-3 text-end">פעולות</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {loadingUsers ? (
                  <tr>
                    <td colSpan={7} className="py-10 text-center text-xs text-slate-500 dark:text-slate-400">
                      טוען רשימת משתמשים...
                    </td>
                  </tr>
                ) : usersError ? (
                  <tr>
                    <td colSpan={7} className="py-8 px-4 text-center">
                      <div className="inline-flex flex-col items-center gap-2.5 p-4 rounded-xl bg-rose-50 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-300">
                        <div className="flex items-center gap-2 font-bold text-xs">
                          <AlertTriangle className="w-4 h-4 shrink-0" />
                          <span>{usersError}</span>
                        </div>
                        <button
                          type="button"
                          onClick={loadUsersFromBackend}
                          className="px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-[11px] font-bold flex items-center gap-1.5 transition-colors"
                        >
                          <RefreshCw className="w-3 h-3" />
                          <span>נסה שוב</span>
                        </button>
                      </div>
                    </td>
                  </tr>
                ) : filteredUsers.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="py-10 text-center text-xs text-slate-500 dark:text-slate-400">
                      {userSearch.trim()
                        ? 'לא נמצאו משתמשים התואמים לחיפוש.'
                        : 'אין משתמשים רשומים להצגה במערכת כרגע.'}
                    </td>
                  </tr>
                ) : (
                  filteredUsers.map((user) => (
                    <tr key={user.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                      <td className="py-3 px-3 font-bold text-slate-900 dark:text-white flex items-center gap-2">
                        <img
                          src={
                            user.avatarUrl ||
                            'https://images.unsplash.com/photo-1494790108377-be9c29b29330?auto=format&fit=crop&w=64&q=80'
                          }
                          alt={user.name}
                          className="w-6 h-6 rounded-full object-cover shrink-0"
                          referrerPolicy="no-referrer"
                        />
                        <span>{user.name}</span>
                      </td>
                      <td className="py-3 px-3 text-slate-600 dark:text-slate-300 font-mono">
                        {user.email}
                      </td>
                      <td className="py-3 px-3">
                        <span
                          className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                            user.role === ROLES.ADMIN
                              ? 'bg-amber-100 text-amber-800'
                              : user.role === ROLES.LECTURER
                              ? 'bg-teal-100 text-teal-800'
                              : 'bg-indigo-100 text-indigo-800'
                          }`}
                        >
                          {ROLE_LABELS[user.role] || user.role}
                        </span>
                      </td>
                      <td className="py-3 px-3">
                        {user.twoFactorEnabled ? (
                          <span className="text-teal-600 font-bold">פעיל ✓</span>
                        ) : (
                          <span className="text-slate-400">כבוי</span>
                        )}
                      </td>
                      <td className="py-3 px-3 text-slate-600 dark:text-slate-300">
                        {user.department}
                      </td>
                      <td className="py-3 px-3 text-slate-500 tabular-nums">
                        {new Date(user.registeredAt).toLocaleDateString('he-IL')}
                      </td>
                      <td className="py-3 px-3 text-end">
                        <div className="flex items-center justify-end gap-1.5 flex-wrap">
                          {user.role === ROLES.LECTURER && (
                            <button
                              onClick={() => handleReset2FA(user)}
                              className="px-2.5 py-1 rounded-lg bg-teal-50 hover:bg-teal-100 text-teal-800 dark:bg-teal-950/60 dark:text-teal-300 font-bold text-[11px] transition-colors border border-teal-200 dark:border-teal-800"
                              title="איפוס 2FA למרצה (לדמו)"
                            >
                              איפוס 2FA למרצה (לדמו)
                            </button>
                          )}
                          <button
                            onClick={() => handleOpenEditUser(user)}
                            className="px-3 py-1 rounded-lg bg-indigo-50 hover:bg-indigo-100 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300 font-bold text-[11px] transition-colors"
                          >
                            ערוך תפקיד ושיוך
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {/* Approved Users Single Entry, CSV Upload & Table */}
          <div className="pt-6 border-t border-slate-200 dark:border-slate-800 space-y-4">
            <div>
              <h3 className="text-base font-bold text-slate-900 dark:text-white">
                2. רשימה מאושרת – מי מורשה להירשם
              </h3>
              <p className="text-xs text-slate-500">
                רק כתובת שמופיעה כאן יכולה להירשם למערכת, והתפקיד והקורסים נקבעים לפי הרשימה. מי שמופיע כאן
                עדיין לא בהכרח נרשם. מחיקה מהרשימה חוסמת גם את ההתחברות של משתמש קיים.
              </p>
              <p className="text-xs text-slate-500 mt-1">
                הוספה: משתמש בודד בטופס, או קובץ CSV עם העמודות email, full_name, role (student / lecturer /
                admin), course_codes (מופרדים ב-;).
              </p>
            </div>

            {/* Single Approved User Form (Story 1.5) */}
            <form
              onSubmit={handleAddSingleApprovedUser}
              noValidate
              className="p-4 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/50 dark:bg-slate-800/40 space-y-3"
            >
              <div className="flex items-center gap-1.5 text-xs font-bold text-slate-800 dark:text-slate-100">
                <Plus className="w-4 h-4 text-indigo-600" />
                <span>הוספה / עדכון של משתמש מאושר בודד</span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 dark:text-slate-300 mb-1">
                    כתובת דוא״ל *
                  </label>
                  <input
                    type="email"
                    dir="ltr"
                    value={singleEmail}
                    onChange={(e) => setSingleEmail(e.target.value)}
                    placeholder="student@example.com"
                    className="w-full px-3 py-2 text-xs font-mono rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 dark:text-slate-300 mb-1">
                    שם מלא *
                  </label>
                  <input
                    type="text"
                    value={singleFullName}
                    onChange={(e) => setSingleFullName(e.target.value)}
                    placeholder="ישראל ישראלי"
                    className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 dark:text-slate-300 mb-1">
                    תפקיד *
                  </label>
                  <select
                    value={singleRole}
                    onChange={(e) => setSingleRole(e.target.value as ApprovedUserRole)}
                    className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900"
                  >
                    <option value="student">סטודנט (student)</option>
                    <option value="lecturer">מרצה (lecturer)</option>
                    <option value="admin">אדמין (admin)</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] font-bold text-slate-700 dark:text-slate-300 mb-1">
                    קודי קורסים (אופציונלי, מופרדים ב-;)
                  </label>
                  <input
                    type="text"
                    dir="ltr"
                    value={singleCourseCodes}
                    onChange={(e) => setSingleCourseCodes(e.target.value)}
                    placeholder="CS101;CS102"
                    className="w-full px-3 py-2 text-xs font-mono rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900"
                  />
                </div>
              </div>
              {singleUserError && (
                <div className="p-3 rounded-xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 text-xs text-rose-800 dark:text-rose-200">
                  {singleUserError}
                </div>
              )}
              <div className="flex items-center justify-between gap-3 flex-wrap">
                <span className="text-[11px] text-slate-500">
                  אם כתובת הדוא״ל כבר קיימת ברשימה, הפרטים יעודכנו.
                </span>
                <button
                  type="submit"
                  disabled={addingSingleUser}
                  className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white text-xs font-bold flex items-center gap-1.5"
                >
                  <Plus className="w-3.5 h-3.5" />
                  <span>{addingSingleUser ? 'מוסיף...' : 'הוסף / עדכן משתמש מאושר'}</span>
                </button>
              </div>
            </form>

            {/* CSV Bulk Upload */}
            <div className="space-y-3">
              <div className="text-xs font-bold text-slate-700 dark:text-slate-300">
                ייבוא מרוכז מקובץ CSV
              </div>
              <form onSubmit={handleImportCsvSubmit} className="space-y-3">
                <div className="flex flex-col sm:flex-row gap-3 items-start sm:items-center">
                  <input
                    type="file"
                    accept=".csv,text/csv"
                    onChange={handleCsvFileChange}
                    className="text-xs text-slate-600 dark:text-slate-300"
                  />
                  <button
                    type="submit"
                    disabled={importingCsv}
                    className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white text-xs font-bold"
                  >
                    {importingCsv ? 'מעלה CSV...' : 'ייבא רשימת CSV'}
                  </button>
                </div>
                <textarea
                  rows={4}
                  value={csvText}
                  onChange={(e) => setCsvText(e.target.value)}
                  placeholder={
                    'email,full_name,role,course_codes\nstudent@example.com,ישראל ישראלי,student,CS101;CS102'
                  }
                  className="w-full p-3 text-xs font-mono rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800"
                />
                {csvRowErrors.length > 0 && (
                  <div className="p-3.5 rounded-xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 text-xs text-rose-800 dark:text-rose-200 space-y-1">
                    <div className="font-bold">שגיאות שנמצאו בקובץ ה-CSV:</div>
                    <ul className="list-disc list-inside space-y-0.5">
                      {csvRowErrors.map((item, idx) => (
                        <li key={idx}>
                          {item?.row ?? item?.line ? `שורה ${item.row ?? item.line}: ` : ''}
                          {item?.message || item?.error || item?.detail || JSON.stringify(item)}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </form>
            </div>

            <div className="flex items-center justify-between gap-3 pt-2">
              <div className="text-xs font-bold text-slate-700 dark:text-slate-300">
                משתמשים מאושרים ({filteredApprovedUsers.length})
              </div>
              <input
                type="text"
                value={approvedSearch}
                onChange={(e) => setApprovedSearch(e.target.value)}
                placeholder="חיפוש לפי מייל, שם, תפקיד או קורס..."
                className="w-full sm:w-64 px-3 py-1.5 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800"
              />
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-start text-xs border-collapse">
                <thead>
                  <tr className="border-b border-slate-200 dark:border-slate-800 text-slate-400">
                    <th className="py-2 px-3 text-start">מייל</th>
                    <th className="py-2 px-3 text-start">שם מלא</th>
                    <th className="py-2 px-3 text-start">תפקיד</th>
                    <th className="py-2 px-3 text-start">קודי קורסים</th>
                    <th className="py-2 px-3 text-end">מחיקה</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {filteredApprovedUsers.map((item) => (
                    <tr key={item.email} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                      <td className="py-2 px-3 font-mono">{item.email}</td>
                      <td className="py-2 px-3">{item.full_name}</td>
                      <td className="py-2 px-3">{item.role}</td>
                      <td className="py-2 px-3 font-mono">
                        {Array.isArray(item.course_codes)
                          ? item.course_codes.join(';')
                          : item.course_codes || '-'}
                      </td>
                      <td className="py-2 px-3 text-end">
                        <button
                          type="button"
                          onClick={() => setPendingDeleteApproved({ email: item.email, name: item.full_name || item.email })}
                          className="px-2.5 py-1 rounded-lg bg-rose-50 hover:bg-rose-100 text-rose-700 font-bold text-[11px]"
                        >
                          מחק
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Institutional Courses Management Card (Admin Only) */}
          <div className="pt-6 border-t border-slate-200 dark:border-slate-800 space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <h3 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
                  <BookOpen className="w-5 h-5 text-indigo-600" />
                  <span>ניהול קורסים מוסדיים (הרשאות אדמין בלבד)</span>
                </h3>
                <p className="text-xs text-slate-500">
                  פתיחת קורסים אקדמיים חדשים, הקצאת מרצים מובילים ובקרת סילבוס
                </p>
              </div>
              <Link
                to="/admin/create-course"
                className="px-3.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white font-bold text-xs shadow-sm flex items-center gap-1.5 self-start sm:self-auto"
              >
                <Plus className="w-4 h-4" />
                <span>פתיחת קורס חדש</span>
              </Link>
            </div>
            {coursesError && (
              <div className="p-2.5 rounded-xl bg-rose-50 text-rose-700 text-xs">{coursesError}</div>
            )}
            {!coursesError && courses.length === 0 && (
              <div className="text-xs text-slate-500">אין קורסים במערכת עדיין.</div>
            )}
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
              {courses.map((course) => (
                <div
                  key={course.id}
                  className="p-3.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/50 dark:bg-slate-800/40 space-y-2"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-xs font-bold text-indigo-600 dark:text-indigo-400">
                      {course.code}
                    </span>
                    <span className="text-[10px] text-slate-400">{course.semester}</span>
                  </div>
                  <h4 className="text-xs font-bold text-slate-900 dark:text-white line-clamp-1">
                    {course.title}
                  </h4>
                  <div className="text-[11px] text-slate-500">
                    מרצה אחראי:{' '}
                    <strong className="text-slate-700 dark:text-slate-300">
                      {course.lecturerName || 'לא משויך'}
                    </strong>
                  </div>
                  <div className="flex items-center justify-between pt-1 text-[11px]">
                    <button
                      type="button"
                      onClick={() => handleOpenEditCourse(course)}
                      className="text-slate-600 dark:text-slate-300 hover:text-indigo-600 font-bold flex items-center gap-1"
                    >
                      <Edit2 className="w-3 h-3" />
                      <span>עריכה ושיוך מרצה</span>
                    </button>
                    <Link
                      to={`/courses/${course.id}`}
                      className="text-indigo-600 hover:underline font-bold"
                    >
                      צפייה בקורס &larr;
                    </Link>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* TAB 3: AUDIT LOG */}
      {activeTab === 'audit' && (
        <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-6 shadow-sm space-y-4">
          <h2 className="text-base font-bold text-slate-900 dark:text-white">
            יומן ביקורת פעולות מנהלים (Audit Log)
          </h2>
          <p className="text-xs text-slate-500">
            תיעוד קפדני ובלתי הפיך של כל שינוי הרשאות, הקצאת קורסים ועדכון ספי מערכת
          </p>
          {auditLogs.length === 0 ? (
            <div className="py-10 text-center text-xs text-slate-500 dark:text-slate-400 border border-dashed border-slate-200 dark:border-slate-700 rounded-xl">
              אין רשומות ביומן הפעולות להצגה כרגע.
            </div>
          ) : (
            <div className="divide-y divide-slate-100 dark:divide-slate-800">
              {auditLogs.map((entry) => (
                <div
                  key={entry.id}
                  className="py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs"
                >
                  <div>
                    <div className="font-bold text-slate-900 dark:text-white">{entry.action}</div>
                    {entry.details && (
                      <div className="text-slate-500 mt-0.5">{entry.details}</div>
                    )}
                  </div>
                  <div className="text-[11px] text-slate-400 tabular-nums shrink-0">
                    {entry.timestamp
                      ? new Date(entry.timestamp).toLocaleString('he-IL')
                      : ''}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Edit Course & Lecturer Modal */}
      {editingCourse && (
        <Modal
          isOpen={Boolean(editingCourse)}
          onClose={() => !savingCourse && setEditingCourse(null)}
          title={`עריכת קורס — ${editingCourse.code}`}
        >
          <div className="space-y-3 text-xs">
            {(
              [
                ['title', 'שם הקורס'],
                ['code', 'קוד קורס'],
                ['semester', 'סמסטר'],
                ['department', 'מחלקה'],
              ] as const
            ).map(([field, label]) => (
              <div key={field}>
                <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">
                  {label}
                </label>
                <input
                  value={courseForm[field]}
                  onChange={(e) => setCourseForm({ ...courseForm, [field]: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800"
                />
              </div>
            ))}
            <div>
              <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">
                מרצה אחראי
              </label>
              <select
                value={courseForm.lecturerId}
                onChange={(e) => setCourseForm({ ...courseForm, lecturerId: e.target.value })}
                className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800"
              >
                {lecturersList.map((lec) => (
                  <option key={lec.id} value={lec.id}>
                    {lec.name} ({lec.email})
                  </option>
                ))}
              </select>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                disabled={savingCourse}
                onClick={() => setEditingCourse(null)}
                className="px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 font-semibold"
              >
                ביטול
              </button>
              <button
                type="button"
                disabled={savingCourse || !courseForm.title.trim() || !courseForm.code.trim()}
                onClick={handleSaveCourse}
                className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white font-bold"
              >
                {savingCourse ? 'שומר...' : 'שמור שינויים'}
              </button>
            </div>
          </div>
        </Modal>
      )}

      {/* Edit User Role & Course Modal */}
      {editingUser && (
        <Modal
          isOpen={Boolean(editingUser)}
          onClose={() => {
            if (savingRole) return;
            setEditingUser(null);
            setShowRoleConfirmModal(false);
          }}
          title={`עריכת תפקיד ושיוך — ${editingUser.name}`}
        >
          <div className="space-y-4 text-xs">
            <div>
              <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">
                תפקיד במערכת
              </label>
              <select
                value={targetRole}
                onChange={(e) => {
                  const nextRole = e.target.value as UserRole;
                  setTargetRole(nextRole);
                  setTargetCourseIds(assignedIdsForRole(nextRole));
                }}
                className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800"
              >
                <option value={ROLES.STUDENT}>{ROLE_LABELS[ROLES.STUDENT] || 'סטודנט'}</option>
                <option value={ROLES.LECTURER}>{ROLE_LABELS[ROLES.LECTURER] || 'מרצה'}</option>
                <option value={ROLES.ADMIN}>{ROLE_LABELS[ROLES.ADMIN] || 'אדמין'}</option>
              </select>
            </div>

            {targetRole === ROLES.ADMIN ? (
              <p className="text-slate-500">למנהל מערכת אין שיוך לקורסים.</p>
            ) : (
              <div>
                <div className="font-bold text-slate-700 dark:text-slate-300 mb-1.5">
                  שיוך לקורסים
                  <span className="block font-normal text-[11px] text-slate-400">
                    {targetRole === ROLES.LECTURER
                      ? 'סימון קורס יהפוך את המשתמש למרצה האחראי שלו. כדי להסיר מרצה מקורס, יש לבחור לו מרצה אחר בעריכת הקורס.'
                      : 'קורסים מסומנים = המשתמש כבר רשום אליהם. אפשר לסמן קורס להוספה או לבטל סימון להסרה.'}
                  </span>
                </div>
                <div className="max-h-48 overflow-y-auto space-y-1.5 border border-slate-200 dark:border-slate-700 rounded-xl p-2.5">
                  {loadingAssignments && <div className="text-slate-400">טוען שיוכים קיימים...</div>}
                  {courses.map((c) => {
                    const isAssigned = initialIds.includes(c.id);
                    const lockedLecturer = targetRole === ROLES.LECTURER && isAssigned;
                    return (
                      <label
                        key={c.id}
                        className={`flex items-center gap-2 ${
                          lockedLecturer || loadingAssignments ? 'opacity-70' : 'cursor-pointer'
                        }`}
                      >
                        <input
                          type="checkbox"
                          disabled={loadingAssignments || lockedLecturer}
                          checked={targetCourseIds.includes(c.id)}
                          onChange={() => handleCourseAssignmentToggle(c.id)}
                        />
                        <span>
                          {c.code} — {c.title}
                        </span>
                        {isAssigned && (
                          <span className="text-[10px] font-bold text-emerald-600">
                            {targetRole === ROLES.LECTURER ? '· מרצה אחראי כיום' : '· רשום כיום'}
                          </span>
                        )}
                        {targetRole === ROLES.LECTURER && !isAssigned && c.lecturerName && (
                          <span className="text-[10px] text-slate-400">· מרצה נוכחי: {c.lecturerName}</span>
                        )}
                      </label>
                    );
                  })}
                </div>
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setEditingUser(null)}
                className="px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 font-semibold"
              >
                ביטול
              </button>
              <button
                type="button"
                disabled={loadingAssignments || !hasChanges}
                onClick={() => setShowRoleConfirmModal(true)}
                className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed text-white font-bold"
              >
                {hasChanges ? 'המשך לאישור' : 'אין שינויים לשמירה'}
              </button>
            </div>
          </div>
        </Modal>
      )}

      {/* Confirm Role / Course Assignment Modal */}
      {showRoleConfirmModal && editingUser && (
        <Modal
          isOpen={showRoleConfirmModal}
          onClose={() => !savingRole && setShowRoleConfirmModal(false)}
          title={roleChanged ? 'אישור שינוי תפקיד' : 'אישור עדכון שיוך לקורסים'}
        >
          <div className="space-y-4 text-xs">
            {roleChanged ? (
              <p className="text-slate-600 dark:text-slate-300">
                לשנות את התפקיד של <strong>{editingUser.name}</strong> מ-
                <strong>{ROLE_LABELS[editingUser.role] || editingUser.role}</strong> ל-
                <strong>{ROLE_LABELS[targetRole] || targetRole}</strong>?
              </p>
            ) : (
              <p className="text-slate-600 dark:text-slate-300">
                לעדכן את שיוך הקורסים של <strong>{editingUser.name}</strong>? התפקיד יישאר{' '}
                <strong>{ROLE_LABELS[targetRole] || targetRole}</strong>.
              </p>
            )}
            {(addedCourseIds.length > 0 || removedCourseIds.length > 0) && (
              <ul className="space-y-1 text-slate-600 dark:text-slate-300">
                {addedCourseIds.length > 0 && (
                  <li>
                    {targetRole === ROLES.LECTURER ? 'יהפוך למרצה אחראי של' : 'יתווסף לקורסים'}:{' '}
                    <strong>{addedCourseIds.map(courseLabel).join(', ')}</strong>
                  </li>
                )}
                {removedCourseIds.length > 0 && (
                  <li>
                    יוסר מהקורסים: <strong>{removedCourseIds.map(courseLabel).join(', ')}</strong>
                  </li>
                )}
              </ul>
            )}
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={savingRole}
                onClick={() => setShowRoleConfirmModal(false)}
                className="px-3.5 py-2 rounded-xl border border-slate-200 dark:border-slate-700 font-semibold disabled:opacity-50"
              >
                חזרה
              </button>
              <button
                type="button"
                disabled={savingRole}
                onClick={handleConfirmRoleChange}
                className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white font-bold"
              >
                {savingRole ? 'שומר...' : 'אשר ועדכן'}
              </button>
            </div>
          </div>
        </Modal>
      )}

      {/* Confirm delete from approved list (Sprint 4, #15) */}
      {pendingDeleteApproved && (
        <Modal
          isOpen={!!pendingDeleteApproved}
          onClose={() => !deletingApproved && setPendingDeleteApproved(null)}
          title="מחיקה מהרשימה המאושרת"
          maxWidth="sm"
        >
          <div className="space-y-4 text-xs">
            <p className="text-slate-700 dark:text-slate-200">
              בטוחה שברצונך למחוק את <strong>{pendingDeleteApproved.name}</strong> (
              <span className="font-mono">{pendingDeleteApproved.email}</span>) מהרשימה המאושרת?
            </p>
            <p className="text-slate-500">
              לאחר המחיקה הכתובת לא תוכל להירשם, ואם יש לה חשבון – היא לא תוכל להתחבר.
            </p>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setPendingDeleteApproved(null)}
                disabled={deletingApproved}
                className="px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 font-bold"
              >
                ביטול
              </button>
              <button
                type="button"
                onClick={() => handleDeleteApprovedUser(pendingDeleteApproved.email)}
                disabled={deletingApproved}
                className="px-3 py-1.5 rounded-xl bg-rose-600 hover:bg-rose-700 text-white font-bold disabled:opacity-60"
              >
                {deletingApproved ? 'מוחק...' : 'כן, למחוק'}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
};
