/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useState, useEffect } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useToast } from '../context/ToastContext';
import { CourseService } from '../services/courseService';
import { AssignmentService } from '../services/assignmentService';
import { Assignment, Course, Submission, RubricCriterion } from '../types';
import { fetchCourseStudents } from '../services/coursesApi';
import { downloadSubmission } from '../services/coursesApi';
import { Modal } from '../components/common/Modal';
import {
  FileCheck,
  Award,
  BookOpen,
  Filter,
  Download,
  User,
  CheckCircle2,
  Clock,
  Sliders,
  Check,
  AlertCircle,
  HelpCircle,
  Layers,
  ChevronDown,
  ArrowRight,
} from 'lucide-react';

// Built-in standard rubric criteria for academic assignments
const DEFAULT_RUBRICS: RubricCriterion[] = [
  {
    id: 'rubric-correctness',
    name: 'נכונות אלגוריתמית וקוד',
    maxPoints: 40,
    levels: [
      {
        levelId: 'c-40',
        title: 'מעולה (40 נק\')',
        points: 40,
        description: 'הפתרון נכון לחלוטין, עובר 100% ממבחני הקצה ומטפל בכל חריגה אפשרית.',
      },
      {
        levelId: 'c-32',
        title: 'טוב מאוד (32 נק\')',
        points: 32,
        description: 'הקוד תקין ועובר את רוב הבדיקות, קיים פגם קל בטיפול במקרה קצה בודד.',
      },
      {
        levelId: 'c-22',
        title: 'בינוני (22 נק\')',
        points: 22,
        description: 'הקוד פועל עבור קלטים בסיסיים בלבד, שגיאות זמן ריצה בקלט מורכב.',
      },
      {
        levelId: 'c-10',
        title: 'טעון שיפור (10 נק\')',
        points: 10,
        description: 'שגיאות לוגיות מהותיות במימוש האלגוריתם, אי-עמידה בדרישות הסף.',
      },
    ],
  },
  {
    id: 'rubric-complexity',
    name: 'סיבוכיות זמן וזיכרון',
    maxPoints: 20,
    levels: [
      {
        levelId: 'cmp-20',
        title: 'אופטימלי (20 נק\')',
        points: 20,
        description: 'עמידה מלאה ביעדי סיבוכיות המטלה O(N log N) או O(N) ושימוש מזערי בזיכרון עזר.',
      },
      {
        levelId: 'cmp-15',
        title: 'סביר (15 נק\')',
        points: 15,
        description: 'הפתרון עובד אך דורש אופטימיזציה נוספת (למשל שימוש בלולאה מקוננת O(N^2)).',
      },
      {
        levelId: 'cmp-8',
        title: 'לקוי (8 נק\')',
        points: 8,
        description: 'צוואר בקבוק משמעותי בזמן ריצה או הקצאת זיכרון בלתי יעילה.',
      },
    ],
  },
  {
    id: 'rubric-style',
    name: 'סגנון, מודולריות ותקן קוד',
    maxPoints: 20,
    levels: [
      {
        levelId: 's-20',
        title: 'מעולה (20 נק\')',
        points: 20,
        description: 'חלוקה מודולרית מושלמת לפונקציות קצרות, שמות אינפורמטיביים והקפדה על PEP-8.',
      },
      {
        levelId: 's-15',
        title: 'טוב (15 נק\')',
        points: 15,
        description: 'קוד קריא ומסודר ברובו, כפילות קוד קלה או שמות משתנים שניתן לשפר.',
      },
      {
        levelId: 's-8',
        title: 'לקוי (8 נק\')',
        points: 8,
        description: 'קוד ספגטי מונוליתי ללא חלוקה לפונקציות, שמות אותיות יחידות לא ברורים.',
      },
    ],
  },
  {
    id: 'rubric-docs',
    name: 'תיעוד, בדיקות קצה ו-Docstrings',
    maxPoints: 20,
    levels: [
      {
        levelId: 'd-20',
        title: 'מלא (20 נק\')',
        points: 20,
        description: 'תיעוד עשיר, הסבר טענות כניסה ויציאה וסט בדיקות יחידה (Unit Tests) מקיף.',
      },
      {
        levelId: 'd-14',
        title: 'חלקי (14 נק\')',
        points: 14,
        description: 'הערות בסיסיות על הפונקציות אך חסר פירוט על הנחות יסוד ומקרי שגיאה.',
      },
      {
        levelId: 'd-6',
        title: 'חסר (6 נק\')',
        points: 6,
        description: 'כמעט ללא הערות או תיעוד, ללא בדיקות עצמיות.',
      },
    ],
  },
];

export const CheckAssignmentsPage: React.FC = () => {
  const { showToast } = useToast();
  const [searchParams] = useSearchParams();

  const urlCourseId = searchParams.get('courseId');
  const urlAssignmentId = searchParams.get('assignmentId');

  // קורסים, מטלות והגשות נטענים מה-backend (Supabase) ולא מ-localStorage
  const [courses, setCourses] = useState<Course[]>([]);
  const [selectedCourseId, setSelectedCourseId] = useState<string>(urlCourseId || '');
  const [assignments, setAssignments] = useState<Assignment[]>([]);
  const [selectedAssignmentId, setSelectedAssignmentId] = useState<string>(urlAssignmentId || '');
  const [submissionsList, setSubmissionsList] = useState<Submission[]>([]);
  const [enrolledStudentCount, setEnrolledStudentCount] = useState(0);
  const [loadError, setLoadError] = useState('');
  const [showPendingOnly, setShowPendingOnly] = useState(false);
  const [isGrading, setIsGrading] = useState(false);

  const activeAssignment = assignments.find((a) => a.id === selectedAssignmentId);
  // ליקוי 6: אין ציון כל עוד תיבת ההגשה פתוחה (גם השרת דוחה)
  const isWindowOpen = Boolean(
    activeAssignment && AssignmentService.isSubmissionWindowOpen(activeAssignment.dueDate)
  );

  useEffect(() => {
    let active = true;
    CourseService.fetchMyCoursesFromApi()
      .then((list) => {
        if (!active) return;
        setCourses(list);
        setSelectedCourseId((current) =>
          current && list.some((c) => c.id === current) ? current : list[0]?.id || ''
        );
      })
      .catch((err: any) => active && setLoadError(err?.message || 'לא ניתן לטעון את הקורסים'));
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!selectedCourseId) return;
    let active = true;
    Promise.all([
      AssignmentService.getAssignmentsFromApi(selectedCourseId),
      fetchCourseStudents(selectedCourseId).catch(() => []),
    ])
      .then(([list, students]) => {
        if (!active) return;
        const published = list.filter((a) => a.status === 'published');
        setAssignments(published);
        setEnrolledStudentCount(students.length);
        setSelectedAssignmentId((current) =>
          current && published.some((a) => a.id === current) ? current : published[0]?.id || ''
        );
        setLoadError('');
      })
      .catch((err: any) => active && setLoadError(err?.message || 'לא ניתן לטעון את המטלות'));
    return () => {
      active = false;
    };
  }, [selectedCourseId]);

  const loadSubmissions = useCallback(async () => {
    if (!selectedAssignmentId) {
      setSubmissionsList([]);
      return;
    }
    try {
      const res = await AssignmentService.fetchSubmissionsForStaff(
        selectedAssignmentId,
        assignments.find((a) => a.id === selectedAssignmentId)?.dueDate
      );
      setSubmissionsList(res.submissions);
      setLoadError('');
    } catch (err: any) {
      setSubmissionsList([]);
      setLoadError(err?.message || 'לא ניתן לטעון את ההגשות');
    }
  }, [selectedAssignmentId, assignments]);

  useEffect(() => {
    void loadSubmissions();
  }, [loadSubmissions]);

  // Grading modal state
  const [gradingSub, setGradingSub] = useState<Submission | null>(null);
  const [inputGrade, setInputGrade] = useState<number>(85);
  const [inputFeedback, setInputFeedback] = useState<string>('');
  const [gradeError, setGradeError] = useState<string>('');
  const [activeGradingTab, setActiveGradingTab] = useState<'rubric' | 'direct'>('rubric');

  // Rubric scores tracking
  const [rubricScores, setRubricScores] = useState<Record<string, number>>({
    'rubric-correctness': 32,
    'rubric-complexity': 20,
    'rubric-style': 20,
    'rubric-docs': 14,
  });

  // Recalculate inputGrade whenever rubricScores changes in rubric tab
  const handleSelectRubricLevel = (criterionId: string, points: number) => {
    const updated = { ...rubricScores, [criterionId]: points };
    setRubricScores(updated);
    const sum = Object.values(updated).reduce((acc, curr) => acc + curr, 0);
    setInputGrade(sum);
  };

  const handleOpenGrading = (sub: Submission) => {
    setGradingSub(sub);
    setGradeError('');
    setActiveGradingTab('rubric');

    if (sub.grade !== undefined) {
      setInputGrade(sub.grade);
      setInputFeedback(sub.feedback || '');
    } else if (sub.draftGrade !== undefined) {
      setInputGrade(sub.draftGrade);
      setInputFeedback(sub.draftFeedback || '');
    } else {
      // Default to initial rubric score sum
      const sum = Object.values(rubricScores).reduce((acc, curr) => acc + curr, 0);
      setInputGrade(sum);
      setInputFeedback(
        'עבודה ראויה להערכה. הקוד עובד כנדרש. שימת לב מיוחדת להמשך בהוספת הערות לפונקציות מורכבות.'
      );
    }
  };

  const handleGradeSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!gradingSub || !activeAssignment) return;

    if (inputGrade < 0 || inputGrade > activeAssignment.maxGrade) {
      setGradeError(`הציון חייב להיות בין 0 ל-${activeAssignment.maxGrade}`);
      return;
    }

    if (isGrading) return;
    setIsGrading(true);
    try {
      // שמירת הציון ופרסומו לסטודנט (ההתראה נוצרת בצד השרת/Supabase)
      await AssignmentService.saveAndPublishGrade(
        gradingSub.id,
        Number(inputGrade),
        inputFeedback.trim()
      );
    } catch (err: any) {
      setGradeError(err?.message || 'שגיאה בשמירת הציון');
      return;
    } finally {
      setIsGrading(false);
    }

    await loadSubmissions();
    setGradingSub(null);
    showToast(`הציון ${inputGrade} פורסם בהצלחה והודעה נשלחה לסטודנט/ית!`, 'success');
  };

  const handleCourseChange = (courseId: string) => {
    setSelectedCourseId(courseId);
    setSelectedAssignmentId('');
    setSubmissionsList([]);
  };

  const handleAssignmentChange = (assignmentId: string) => {
    setSelectedAssignmentId(assignmentId);
  };

  const totalSubmissions = submissionsList.length;
  const notSubmittedCount = Math.max(0, enrolledStudentCount - totalSubmissions);
  const gradedCount = submissionsList.filter(
    (s) => s.status === 'graded' || s.grade !== undefined
  ).length;
  const pendingSubmissions = submissionsList.filter(
    (submission) => submission.status !== 'graded' && submission.grade === undefined
  );
  const pendingReviewCount = pendingSubmissions.length;
  const visibleSubmissions = showPendingOnly ? pendingSubmissions : submissionsList;
  const lateCount = submissionsList.filter((s) => s.isLate).length;

  return (
    <div className="space-y-6 max-w-6xl mx-auto">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-slate-200 dark:border-slate-800">
        <div>
          <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-md bg-teal-50 dark:bg-teal-950/60 border border-teal-200 dark:border-teal-800 text-teal-800 dark:text-teal-200 text-xs font-bold mb-1.5">
            <Sliders className="w-3.5 h-3.5" />
            <span>בדיקה מתקדמת: מחוונים (Rubrics), סיוע AI והשוואת גרסאות הגשה</span>
          </div>
          <h1 className="text-2xl font-extrabold text-slate-900 dark:text-white flex items-center gap-2">
            <FileCheck className="w-6 h-6 text-teal-600" />
            <span>בדיקות והגשות (Submissions & Grading)</span>
          </h1>
          <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400 mt-1">
            סקירת פתרונות, מתן ציונים על פי מחוון רב-קריטריונים, סיוע AI בבדיקה ומעקב גרסאות סטודנט
          </p>
        </div>

        {/* Filters */}
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex items-center gap-1.5 text-xs text-slate-500">
            <BookOpen className="w-4 h-4 text-indigo-500" />
            <select
              value={selectedCourseId}
              onChange={(e) => handleCourseChange(e.target.value)}
              className="py-1.5 px-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-bold text-slate-900 dark:text-white"
            >
              {courses.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.code} - {c.title}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center gap-1.5 text-xs text-slate-500">
            <Filter className="w-4 h-4 text-slate-400" />
            <select
              value={selectedAssignmentId}
              onChange={(e) => handleAssignmentChange(e.target.value)}
              className="py-1.5 px-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-semibold text-slate-900 dark:text-white"
            >
              {assignments.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.title}
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>

      {/* TOP 5 KPI OVERVIEW CARDS (rounded-2xl) */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3.5">
        {/* KPI 1: Total submitted out of enrolled */}
        <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm flex flex-col justify-between">
          <div className="flex items-center justify-between text-slate-400 mb-2">
            <span className="text-xs font-bold text-slate-600 dark:text-slate-300">סך ההגשות</span>
            <FileCheck className="w-4 h-4 text-indigo-600" />
          </div>
          <div className="flex items-baseline gap-1.5">
            <span className="text-2xl font-black text-slate-900 dark:text-white">
              {totalSubmissions}
            </span>
            <span className="text-xs text-slate-400 font-normal">
              / {enrolledStudentCount} רשומים
            </span>
          </div>
          <div className="text-[11px] text-slate-500 mt-1">שיעור הגשה כולל</div>
        </div>

        {/* KPI 2: Not submitted */}
        <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm flex flex-col justify-between">
          <div className="flex items-center justify-between text-slate-400 mb-2">
            <span className="text-xs font-bold text-slate-600 dark:text-slate-300">טרם הוגש</span>
            <Clock className="w-4 h-4 text-slate-400" />
          </div>
          <div className="text-2xl font-black text-slate-700 dark:text-slate-300">
            {notSubmittedCount}
          </div>
          <div className="text-[11px] text-slate-500 mt-1">סטודנטים ללא הגשה</div>
        </div>

        {/* KPI 3: Graded */}
        <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm flex flex-col justify-between">
          <div className="flex items-center justify-between text-slate-400 mb-2">
            <span className="text-xs font-bold text-slate-600 dark:text-slate-300">נבדקו</span>
            <CheckCircle2 className="w-4 h-4 text-emerald-600" />
          </div>
          <div className="text-2xl font-black text-emerald-600 dark:text-emerald-400">
            {gradedCount}
          </div>
          <div className="text-[11px] text-emerald-600/80 font-medium mt-1">הוזן ציון ומשוב</div>
        </div>

        {/* KPI 4: Pending Review - PROMINENT IN AMBER/YELLOW */}
        <div className="p-4 rounded-2xl bg-amber-50 dark:bg-amber-950/40 border-2 border-amber-300 dark:border-amber-700 shadow-sm flex flex-col justify-between ring-2 ring-amber-400/20">
          <div className="flex items-center justify-between text-amber-800 dark:text-amber-200 mb-2">
            <span className="text-xs font-black">ממתינות לבדיקה</span>
            <AlertCircle className="w-4 h-4 text-amber-600" />
          </div>
          <div className="text-2xl font-black text-amber-800 dark:text-amber-200">
            {pendingReviewCount}
          </div>
          <div className="text-[11px] font-bold text-amber-700 dark:text-amber-300 mt-1">
            דורשות מתן ציון ע״י המרצה
          </div>
        </div>

        {/* KPI 5: Late Submissions */}
        <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm flex flex-col justify-between">
          <div className="flex items-center justify-between text-slate-400 mb-2">
            <span className="text-xs font-bold text-slate-600 dark:text-slate-300">הוגשו באיחור</span>
            <Clock className="w-4 h-4 text-rose-500" />
          </div>
          <div className="text-2xl font-black text-rose-600 dark:text-rose-400">
            {lateCount}
          </div>
          <div className="text-[11px] text-rose-600/80 font-medium mt-1">לאחר תאריך היעד</div>
        </div>
      </div>

      <label className="inline-flex items-center gap-2">
        <input
          type="checkbox"
          checked={showPendingOnly}
          onChange={(event) => setShowPendingOnly(event.target.checked)}
        />
        הצג רק הגשות שממתינות לבדיקה
      </label>

      {/* Submissions List Table */}
      <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm p-6 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-3 border-b border-slate-100 dark:border-slate-800">
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-white">
              הגשות עבור: {activeAssignment ? activeAssignment.title : 'המטלה שנבחרה'}
            </h2>
            <div className="text-xs text-slate-400 mt-0.5">
              ציון מרבי: {activeAssignment ? activeAssignment.maxGrade : 100} נקודות · מועד אחרון:{' '}
              {activeAssignment && new Date(activeAssignment.dueDate).toLocaleString('he-IL')}
              {isWindowOpen && (
                <span className="block font-bold text-amber-700">
                  אפשר לתת ציון רק אחרי מועד ההגשה – תיבת ההגשה עדיין פתוחה.
                </span>
              )}
            </div>
          </div>

          <div className="flex items-center gap-3 text-xs">
            <span className="px-2.5 py-1 rounded-full bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-semibold">
              סך הכל {submissionsList.length} הגשות במערכת
            </span>
          </div>
        </div>

        {visibleSubmissions.length === 0 ? (
          <div className="py-12 text-center text-xs text-slate-400">
            {showPendingOnly
              ? 'אין הגשות הממתינות לבדיקה במטלה זו.'
              : 'אין הגשות במטלה זו.'}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-start text-xs border-collapse">
              <thead>
                <tr className="border-b border-slate-200 dark:border-slate-800 text-slate-400 font-semibold">
                  <th className="py-2.5 px-3 text-start">שם סטודנט/ית</th>
                  <th className="py-2.5 px-3 text-start">תאריך ושעת הגשה</th>
                  <th className="py-2.5 px-3 text-start">עמידה בזמנים</th>
                  <th className="py-2.5 px-3 text-start">קובץ שהוגש</th>
                  <th className="py-2.5 px-3 text-start">סטטוס בדיקה</th>
                  <th className="py-2.5 px-3 text-start">ציון נוכחי</th>
                  <th className="py-2.5 px-3 text-end">פעולות</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {visibleSubmissions.map((sub) => {
                  const isGraded = sub.status === 'graded' || sub.grade !== undefined;

                  return (
                    <tr
                      key={sub.id}
                      className="hover:bg-slate-50 dark:hover:bg-slate-800/40 transition-colors"
                    >
                      {/* 1. Student Name + Avatar */}
                      <td className="py-3 px-3 font-bold text-slate-900 dark:text-white">
                        <div className="flex items-center gap-2.5">
                          <div className="w-7 h-7 rounded-full bg-gradient-to-tr from-indigo-600 to-indigo-400 text-white font-bold text-[11px] flex items-center justify-center shrink-0">
                            {sub.studentName.slice(0, 2)}
                          </div>
                          <span>{sub.studentName}</span>
                        </div>
                      </td>

                      {/* 2. Exact Submission Date & Time */}
                      <td className="py-3 px-3 tabular-nums text-slate-600 dark:text-slate-300">
                        <div>{new Date(sub.submittedAt).toLocaleDateString('he-IL')}</div>
                        <div className="text-[11px] text-slate-400">
                          {new Date(sub.submittedAt).toLocaleTimeString('he-IL', {
                            hour: '2-digit',
                            minute: '2-digit',
                          })}
                        </div>
                      </td>

                      {/* 3. Timeliness Badge: On-time (green) / Late (red) */}
                      <td className="py-3 px-3">
                        {sub.isLate ? (
                          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-rose-50 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300 border border-rose-200 dark:border-rose-900">
                            <AlertCircle className="w-3 h-3 text-rose-600" />
                            <span>איחור</span>
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800">
                            <CheckCircle2 className="w-3 h-3 text-emerald-600" />
                            <span>הוגש בזמן</span>
                          </span>
                        )}
                      </td>

                      {/* 5. Download / View File Link */}
                      <td className="py-3 px-3">
                        <button
                          onClick={() =>
                            downloadSubmission(sub.id).catch((err) =>
                              showToast(err?.message || 'ההורדה נכשלה', 'error')
                            )
                          }
                          className="inline-flex items-center gap-1.5 text-indigo-600 dark:text-indigo-400 hover:underline font-mono text-[11px]"
                          title="הורד קובץ פתרון"
                        >
                          <Download className="w-3.5 h-3.5 shrink-0" />
                          <span className="truncate max-w-[130px]">{sub.fileName}</span>
                        </button>
                      </td>

                      {/* 6. Review Status: Pending (Amber) vs Graded (Emerald) */}
                      <td className="py-3 px-3">
                        {isGraded ? (
                          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800">
                            <CheckCircle2 className="w-3 h-3" />
                            <span>נבדק</span>
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-amber-50 text-amber-800 dark:bg-amber-950/60 dark:text-amber-200 border border-amber-300 dark:border-amber-700">
                            <Clock className="w-3 h-3 text-amber-600" />
                            <span>ממתין לבדיקה</span>
                          </span>
                        )}
                      </td>

                      {/* 7. Current Grade */}
                      <td className="py-3 px-3 font-bold tabular-nums">
                        {sub.grade !== undefined ? (
                          <span
                            className={
                              sub.grade >= 60
                                ? 'text-teal-600 dark:text-teal-400 font-extrabold'
                                : 'text-rose-600 dark:text-rose-400 font-extrabold'
                            }
                          >
                            <bdi dir="ltr">{sub.grade} / {activeAssignment?.maxGrade || 100}</bdi>
                          </span>
                        ) : (
                          <span className="text-slate-400 font-normal">טרם הוזן</span>
                        )}
                      </td>

                      {/* 8. Action Button: "בדוק הגשה" or "ערוך ציון ומשוב" */}
                      <td className="py-3 px-3 text-end">
                        <button
                          disabled={isWindowOpen}
                          title={isWindowOpen ? 'אפשר לתת ציון רק אחרי מועד ההגשה' : undefined}
                          onClick={() => handleOpenGrading(sub)}
                          className={`px-3 py-1.5 rounded-xl font-bold text-xs transition-all flex items-center gap-1.5 ms-auto shadow-xs disabled:opacity-50 disabled:cursor-not-allowed ${
                            isGraded
                              ? 'border border-slate-300 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200'
                              : 'bg-teal-600 hover:bg-teal-700 text-white shadow-teal-600/20'
                          }`}
                        >
                          <Sliders className="w-3.5 h-3.5" />
                          <span>{isGraded ? 'ערוך ציון ומשוב' : 'בדוק הגשה'}</span>
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* MODAL 1: ADVANCED GRADING WITH RUBRICS & AI AUTO-GRADING */}
      <Modal
        isOpen={!!gradingSub}
        onClose={() => setGradingSub(null)}
        title={`בדיקת פתרון והזנת מחוון: ${gradingSub?.studentName}`}
        maxWidth="3xl"
      >
        <form onSubmit={handleGradeSubmit} className="space-y-5">
          {/* Top File Summary Bar */}
          <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 flex flex-wrap items-center justify-between gap-3 text-xs">
            <div className="space-y-0.5">
              <div className="flex items-center gap-2">
                <span className="font-bold text-slate-800 dark:text-white">
                  {gradingSub?.fileName}
                </span>
                {gradingSub?.fileUrl && gradingSub.fileUrl !== '#' && (
                  <button
                    type="button"
                    onClick={() =>
                      downloadSubmission(gradingSub.id).catch((err) =>
                        showToast(err?.message || 'ההורדה נכשלה', 'error')
                      )
                    }
                    className="text-indigo-600 underline text-[11px]"
                  >
                    הורדת ההגשה
                  </button>
                )}
              </div>
              <div className="text-slate-500">
                הוגש: {gradingSub && new Date(gradingSub.submittedAt).toLocaleString('he-IL')}
              </div>
            </div>

          </div>

          {/* Grading Mode Tabs: Rubric vs Direct */}
          <div className="flex border-b border-slate-200 dark:border-slate-700 text-xs font-bold gap-4">
            <button
              type="button"
              onClick={() => setActiveGradingTab('rubric')}
              className={`pb-2.5 transition-colors border-b-2 flex items-center gap-1.5 ${
                activeGradingTab === 'rubric'
                  ? 'border-teal-600 text-teal-600 dark:text-teal-400'
                  : 'border-transparent text-slate-400 hover:text-slate-600'
              }`}
            >
              <Sliders className="w-3.5 h-3.5" />
              <span>מטריצת הערכה מובנית (Rubrics)</span>
            </button>
            <button
              type="button"
              onClick={() => setActiveGradingTab('direct')}
              className={`pb-2.5 transition-colors border-b-2 flex items-center gap-1.5 ${
                activeGradingTab === 'direct'
                  ? 'border-teal-600 text-teal-600 dark:text-teal-400'
                  : 'border-transparent text-slate-400 hover:text-slate-600'
              }`}
            >
              <Award className="w-3.5 h-3.5" />
              <span>הזנת ציון ישירה</span>
            </button>
          </div>

          {/* TAB: RUBRICS MATRIX */}
          {activeGradingTab === 'rubric' ? (
            <div className="space-y-4 max-h-[380px] overflow-y-auto pe-1">
              {DEFAULT_RUBRICS.map((criterion) => {
                const currentScore = rubricScores[criterion.id] ?? criterion.levels[0].points;

                return (
                  <div
                    key={criterion.id}
                    className="p-3.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 space-y-2.5"
                  >
                    <div className="flex items-center justify-between">
                      <div className="font-bold text-xs text-slate-900 dark:text-white flex items-center gap-1.5">
                        <span>{criterion.name}</span>
                        <span className="text-slate-400 font-normal">
                          (עד {criterion.maxPoints} נק')
                        </span>
                      </div>
                      <span className="text-xs font-bold text-teal-600 dark:text-teal-400 bg-teal-50 dark:bg-teal-950/60 px-2.5 py-0.5 rounded-full border border-teal-200 dark:border-teal-800">
                        נוקד: {currentScore} / {criterion.maxPoints}
                      </span>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2">
                      {criterion.levels.map((lvl) => {
                        const isSelected = currentScore === lvl.points;

                        return (
                          <button
                            key={lvl.levelId}
                            type="button"
                            onClick={() => handleSelectRubricLevel(criterion.id, lvl.points)}
                            className={`p-2.5 rounded-xl border text-start transition-all flex flex-col justify-between ${
                              isSelected
                                ? 'border-teal-600 bg-teal-50/70 dark:bg-teal-950/50 shadow-xs'
                                : 'border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/40 text-slate-600 dark:text-slate-400'
                            }`}
                          >
                            <div className="flex items-center justify-between mb-1">
                              <span
                                className={`text-[11px] font-bold ${
                                  isSelected
                                    ? 'text-teal-900 dark:text-teal-200'
                                    : 'text-slate-800 dark:text-slate-200'
                                }`}
                              >
                                {lvl.title}
                              </span>
                              {isSelected && <Check className="w-3.5 h-3.5 text-teal-600" />}
                            </div>
                            <p className="text-[10px] text-slate-500 leading-snug">
                              {lvl.description}
                            </p>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <div>
              <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                ציון ידני ישיר (0 - {activeAssignment?.maxGrade || 100})
              </label>
              <input
                type="number"
                min={0}
                max={activeAssignment?.maxGrade || 100}
                value={inputGrade}
                onChange={(e) => setInputGrade(Number(e.target.value))}
                className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white font-bold"
              />
            </div>
          )}

          {/* Total Grade Summary Bar */}
          <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/80 border border-slate-200 dark:border-slate-700 flex items-center justify-between">
            <span className="text-xs font-bold text-slate-700 dark:text-slate-300">
              ציון סופי מחושב במטלה:
            </span>
            <div className="flex items-center gap-2">
              <span className="text-xl font-extrabold text-teal-600 dark:text-teal-400 tabular-nums">
                {inputGrade}
              </span>
              <span className="text-xs text-slate-400">
                / {activeAssignment?.maxGrade || 100}
              </span>
            </div>
          </div>

          {/* Feedback Textarea */}
          <div>
            <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
              משוב פדגוגי והערות מילוליות לסטודנט
            </label>
            <textarea
              rows={4}
              placeholder="כתוב פירוט על נקודות חוזק, הצעות לשיפור או הערות ספציפיות על הקוד..."
              value={inputFeedback}
              onChange={(e) => setInputFeedback(e.target.value)}
              className="w-full px-3 py-2 text-xs sm:text-sm rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white font-sans leading-relaxed"
            />
          </div>

          {gradeError && (
            <div className="p-2.5 rounded-xl bg-rose-50 text-rose-700 text-xs font-medium border border-rose-200">
              {gradeError}
            </div>
          )}

          {/* Form Actions */}
          <div className="flex justify-end gap-2 pt-2 border-t border-slate-100 dark:border-slate-800">
            <button
              type="button"
              onClick={() => setGradingSub(null)}
              className="px-4 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-100 rounded-xl"
            >
              ביטול
            </button>
            <button
              type="submit"
              disabled={isGrading}
              className="px-5 py-2 text-xs font-bold text-white bg-teal-600 hover:bg-teal-700 rounded-xl shadow-sm flex items-center gap-1.5 disabled:opacity-60 disabled:cursor-not-allowed"
            >
              <CheckCircle2 className="w-4 h-4" />
              <span>{isGrading ? 'מפרסם...' : 'פרסם ציון ומשוב'}</span>
            </button>
          </div>
        </form>
      </Modal>

    </div>
  );
};