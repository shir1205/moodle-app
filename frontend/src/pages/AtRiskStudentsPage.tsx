/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { CourseService } from '../services/courseService';
import { AnalyticsService } from '../services/analyticsService';
import { AiService } from '../services/aiService';
import { NotificationService } from '../services/notificationService';
import { AtRiskStudent, Course } from '../types';
import { Modal } from '../components/common/Modal';
import {
  AlertTriangle,
  Sparkles,
  Send,
  BookOpen,
  User,
  Loader2,
} from 'lucide-react';

export const AtRiskStudentsPage: React.FC = () => {
  const { currentUser, role } = useAuth();
  const { showToast } = useToast();

  const [courses, setCourses] = useState<Course[]>([]);
  const [selectedCourseId, setSelectedCourseId] = useState<string>('all');
  const [atRiskStudents, setAtRiskStudents] = useState<AtRiskStudent[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  // AI Encouragement draft modal state
  const [showDraftModal, setShowDraftModal] = useState(false);
  const [draftContent, setDraftContent] = useState('');
  const [draftSubject, setDraftSubject] = useState('');
  const [targetStudent, setTargetStudent] = useState<AtRiskStudent | null>(null);
  const [isDrafting, setIsDrafting] = useState(false);
  const [aiDraftNotice, setAiDraftNotice] = useState<string | null>(null);
  const [isSending, setIsSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    CourseService.fetchMyCoursesFromApi(controller.signal)
      .then((fetched) => {
        if (active) {
          setCourses(fetched);
        }
      })
      .catch((err: any) => {
        if (active && err?.name !== 'AbortError') {
          setCourses([]);
        }
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [currentUser?.id, role]);

  const coursesByKey = useMemo(() => {
    const map = new Map<string, Course>();
    courses.forEach((c) => {
      map.set(c.id, c);
      map.set(c.id.toLowerCase(), c);
      if (c.code) {
        map.set(c.code, c);
        map.set(c.code.toLowerCase(), c);
      }
    });
    return map;
  }, [courses]);

  const resolveCourseLabel = useCallback(
    (courseId: string, fallbackTitle?: string): string => {
      const normalized = (courseId || '').trim();
      const matched =
        coursesByKey.get(normalized) ||
        coursesByKey.get(normalized.toLowerCase());
      if (matched) {
        return `${matched.code} - ${matched.title}`;
      }
      const localCourse = CourseService.getCourseById(normalized);
      if (localCourse) {
        return `${localCourse.code} - ${localCourse.title}`;
      }
      return fallbackTitle || normalized || 'קורס לא משויך';
    },
    [coursesByKey]
  );

  const loadAtRiskStudents = useCallback(async () => {
    setIsLoading(true);
    setLoadError(null);
    try {
      const data = await AnalyticsService.fetchAtRiskStudents(
        selectedCourseId === 'all' ? undefined : selectedCourseId
      );
      setAtRiskStudents(data);
    } catch (error) {
      const message =
        error instanceof Error && error.message
          ? error.message
          : 'לא ניתן לטעון את רשימת הסטודנטים בסיכון';
      setLoadError(message);
      setAtRiskStudents([]);
    } finally {
      setIsLoading(false);
    }
  }, [selectedCourseId]);

  useEffect(() => {
    loadAtRiskStudents();
  }, [loadAtRiskStudents]);

  const handleOpenDraftForStudent = async (student: AtRiskStudent) => {
    const resolvedCourseTitle = resolveCourseLabel(student.courseId, student.courseTitle);
    setTargetStudent(student);
    setSendError(null);
    setAiDraftNotice(null);
    setDraftContent('');
    setShowDraftModal(true);
    setIsDrafting(true);
    setDraftSubject(`פנייה אישית ממרצה הקורס - ${resolvedCourseTitle}`);

    try {
      const res = await AiService.generateEncouragementDraft({
        studentName: student.studentName,
        courseTitle: resolvedCourseTitle,
        warningReason: student.warningReason,
        lecturerName: currentUser?.name || 'מרצה הקורס',
      });
      if (res.isFallback) {
        setAiDraftNotice(
          'שירות ה-AI אינו זמין כרגע ליצירת טיוטה אוטומטית — ניתן לכתוב ולערוך את הודעת העידוד ידנית למטה.'
        );
        setDraftContent('');
      } else {
        setDraftContent(res.draft);
      }
    } catch {
      setAiDraftNotice(
        'שירות ה-AI אינו זמין כרגע ליצירת טיוטה אוטומטית — ניתן לכתוב ולערוך את הודעת העידוד ידנית למטה.'
      );
      setDraftContent('');
    } finally {
      setIsDrafting(false);
    }
  };

  const handleSendNotification = async () => {
    if (!targetStudent || !draftContent.trim() || isSending) return;

    setIsSending(true);
    setSendError(null);

    const resolvedCourseTitle = resolveCourseLabel(
      targetStudent.courseId,
      targetStudent.courseTitle
    );

    try {
      await NotificationService.sendEncouragementNotification({
        studentId: targetStudent.studentId,
        title: draftSubject.trim() || `הודעת מרצה: ${resolvedCourseTitle}`,
        message: draftContent.trim(),
        courseId: targetStudent.courseId,
        link: `/courses/${targetStudent.courseId}`,
      });

      setShowDraftModal(false);
      showToast(`הודעת העידוד נשלחה בהצלחה ל-${targetStudent.studentName}`, 'success');
    } catch (error) {
      const errorMessage =
        error instanceof Error && error.message
          ? error.message
          : 'אירעה שגיאה בשליחת הודעת העידוד';
      setSendError(errorMessage);
      showToast(`שליחת הודעת העידוד נכשלה: ${errorMessage}`, 'error');
    } finally {
      setIsSending(false);
    }
  };

  return (
    <div className="space-y-6 max-w-5xl mx-auto">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-slate-200 dark:border-slate-800">
        <div>
          <h1 className="text-2xl font-extrabold text-slate-900 dark:text-white flex items-center gap-2">
            <AlertTriangle className="w-6 h-6 text-rose-600" />
            <span>מוקד מעקב סטודנטים בסיכון אקדמי</span>
          </h1>
          <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400 mt-1">
            אלגוריתם זיהוי אוטומטי לסטודנטים עם ממוצע מתחת לסף או צבירת 2+ מטלות חסרות, וניסוח מודרך של הודעות עידוד
          </p>
        </div>

        {/* Filter by course */}
        <div className="flex items-center gap-2 shrink-0">
          <BookOpen className="w-4 h-4 text-indigo-500" />
          <select
            value={selectedCourseId}
            onChange={(e) => setSelectedCourseId(e.target.value)}
            className="py-1.5 px-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-bold text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            <option value="all">כל הקורסים בהוראתי</option>
            {courses.map((c) => (
              <option key={c.id} value={c.id}>
                {c.code} - {c.title}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Loading, Error, Zero-State or At-Risk Table */}
      {isLoading ? (
        <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-12 text-center space-y-3">
          <Loader2 className="w-8 h-8 animate-spin text-indigo-600 mx-auto" />
          <p className="text-sm font-semibold text-slate-600 dark:text-slate-300">
            מנתח נתוני ציונים והגשות ומזהה סטודנטים בסיכון...
          </p>
        </div>
      ) : loadError ? (
        <div className="p-8 rounded-2xl bg-rose-50/70 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 text-center space-y-3">
          <AlertTriangle className="w-8 h-8 text-rose-600 mx-auto" />
          <div className="space-y-1">
            <h3 className="text-base font-bold text-rose-900 dark:text-rose-100">
              שגיאה בטעינת רשימת הסטודנטים בסיכון
            </h3>
            <p className="text-xs text-rose-700 dark:text-rose-300">{loadError}</p>
          </div>
          <button
            type="button"
            onClick={loadAtRiskStudents}
            className="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold transition-colors"
          >
            נסה שוב
          </button>
        </div>
      ) : atRiskStudents.length === 0 ? (
        /* Zero At-Risk Celebration Card (Mandatory Requirement) */
        <div className="p-8 sm:p-12 rounded-2xl bg-emerald-50/70 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-center space-y-4">
          <div className="w-16 h-16 rounded-full bg-emerald-100 dark:bg-emerald-900/60 text-emerald-600 dark:text-emerald-300 font-black text-3xl flex items-center justify-center mx-auto shadow-sm">
            0
          </div>
          <div>
            <h3 className="text-lg font-bold text-emerald-950 dark:text-emerald-100">
              מצוין! כלל הסטודנטים בקורס עומדים כעת ביעדים האקדמיים
            </h3>
            <p className="text-xs text-emerald-800/80 dark:text-emerald-300/80 mt-1 max-w-md mx-auto">
              אין סטודנטים עם ממוצע מתחת לסף המעבר או עם שתי מטלות חסרות שמועדן חלף.
            </p>
          </div>
        </div>
      ) : (
        <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden space-y-4 p-6">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-slate-100 dark:border-slate-800">
            <div>
              <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                זוהו {atRiskStudents.length} סטודנטים הדורשים התערבות לימודית
              </h2>
              <p className="text-xs text-slate-400">
                ניתן לבחור סטודנט ולנסח עבורו מכתב עידוד אישי בעזרת בינה מלאכותית
              </p>
            </div>

            <div className="text-xs text-slate-500">
              סף ציון מעבר נוכחי במערכת: <strong>60</strong> · סף מטלות חסרות: <strong>2</strong>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-start text-xs border-collapse">
              <thead>
                <tr className="border-b border-slate-200 dark:border-slate-800 text-slate-400">
                  <th className="py-2.5 px-3 font-semibold text-start whitespace-nowrap">שם הסטודנט</th>
                  <th className="py-2.5 px-3 font-semibold text-start whitespace-nowrap">קורס</th>
                  <th className="py-2.5 px-3 font-semibold text-start whitespace-nowrap">ממוצע ציונים</th>
                  <th className="py-2.5 px-3 font-semibold text-start whitespace-nowrap">מטלות שלא הוגשו</th>
                  <th className="py-2.5 px-3 font-semibold text-start min-w-[180px]">סיבת התראה</th>
                  <th className="py-2.5 px-3 font-semibold text-start whitespace-nowrap">רמת חומרה</th>
                  <th className="py-2.5 px-3 font-semibold text-end whitespace-nowrap">פעולות</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {atRiskStudents.map((student) => (
                  <tr
                    key={`${student.courseId}-${student.studentId}`}
                    className="hover:bg-slate-50 dark:hover:bg-slate-800/40"
                  >
                    <td className="py-3 px-3 font-bold text-slate-900 dark:text-white whitespace-nowrap">
                      <div className="flex items-center gap-2">
                        <User className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                        <span>{student.studentName}</span>
                      </div>
                    </td>
                    <td className="py-3 px-3 text-slate-600 dark:text-slate-300 whitespace-nowrap">
                      {resolveCourseLabel(student.courseId, student.courseTitle)}
                    </td>
                    <td className="py-3 px-3 font-bold tabular-nums text-rose-600 whitespace-nowrap">
                      {student.currentAverage > 0 ? student.currentAverage : 'טרם נבדק'}
                    </td>
                    <td className="py-3 px-3 tabular-nums font-bold text-rose-700 whitespace-nowrap">
                      {student.missedSubmissionsCount} מטלות
                    </td>
                    <td className="py-3 px-3 text-slate-600 dark:text-slate-300 break-words">
                      {student.warningReason}
                    </td>
                    <td className="py-3 px-3 whitespace-nowrap">
                      {student.severity === 'high' ? (
                        <span className="inline-block px-2.5 py-1 rounded-lg text-[11px] font-bold bg-rose-50 text-rose-800 dark:bg-rose-950/60 dark:text-rose-200 border border-rose-200 dark:border-rose-800 shadow-xs whitespace-nowrap">
                          רמת סיכון: גבוהה
                        </span>
                      ) : (
                        <span className="inline-block px-2.5 py-1 rounded-lg text-[11px] font-bold bg-yellow-50 text-yellow-800 dark:bg-yellow-950/60 dark:text-yellow-200 border border-yellow-200 dark:border-yellow-800 shadow-xs whitespace-nowrap">
                          רמת סיכון: בינונית
                        </span>
                      )}
                    </td>
                    <td className="py-3 px-3 text-end whitespace-nowrap">
                      <button
                        onClick={() => handleOpenDraftForStudent(student)}
                        className="px-3 py-1.5 rounded-xl bg-gradient-to-r from-indigo-600 to-indigo-500 hover:from-indigo-700 text-white text-[11px] font-bold transition-all shadow-sm inline-flex items-center gap-1.5 whitespace-nowrap ms-auto"
                      >
                        <Sparkles className="w-3 h-3 shrink-0" />
                        <span>שלח הודעת עידוד</span>
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Modal: AI Encouragement Draft Editor */}
      <Modal
        isOpen={showDraftModal}
        onClose={() => {
          if (!isSending) {
            setShowDraftModal(false);
            setSendError(null);
          }
        }}
        title={`שליחת הודעת עידוד אישית עבור ${targetStudent?.studentName}`}
        maxWidth="xl"
      >
        <div className="space-y-4">
          {sendError && (
            <div className="p-3 rounded-xl bg-rose-50 dark:bg-rose-950/50 border border-rose-200 dark:border-rose-800 text-xs text-rose-700 dark:text-rose-200 font-medium">
              {sendError}
            </div>
          )}
          {aiDraftNotice && (
            <div className="p-3 rounded-xl bg-amber-50 dark:bg-amber-950/50 border border-amber-200 dark:border-amber-800 text-xs text-amber-800 dark:text-amber-200 font-medium flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
              <span>{aiDraftNotice}</span>
            </div>
          )}
          <div className="p-3.5 rounded-xl bg-indigo-50 dark:bg-indigo-950/40 border border-indigo-200 dark:border-indigo-800 text-xs text-indigo-900 dark:text-indigo-200 space-y-1">
            <div>
              קורס:{' '}
              <strong>
                {targetStudent
                  ? resolveCourseLabel(targetStudent.courseId, targetStudent.courseTitle)
                  : ''}
              </strong>
            </div>
            <div>
              סיבת ההתראה: <strong>{targetStudent?.warningReason}</strong>
            </div>
          </div>

          <div>
            <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
              נושא ההודעה
            </label>
            <input
              type="text"
              value={draftSubject}
              onChange={(e) => setDraftSubject(e.target.value)}
              className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white"
            />
          </div>

          <div>
            <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
              תוכן ההודעה (ניתן לעריכה חופשית לפני שליחה)
            </label>
            {isDrafting ? (
              <div className="h-44 flex items-center justify-center border rounded-xl border-dashed text-xs text-slate-400 gap-2">
                <Loader2 className="w-4 h-4 animate-spin text-indigo-600" />
                <span>מנסח מכתב עידוד תומך בעזרת AI...</span>
              </div>
            ) : (
              <textarea
                rows={8}
                value={draftContent}
                onChange={(e) => setDraftContent(e.target.value)}
                className="w-full p-3.5 text-xs sm:text-sm rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white font-sans leading-relaxed"
              />
            )}
          </div>

          <div className="flex flex-col sm:flex-row items-center justify-between gap-3 pt-2">
            <span className="text-[11px] text-slate-400">
              ההודעה תישלח כהתראת עידוד במערכת לסטודנט/ית {targetStudent?.studentName}
            </span>

            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={isSending}
                onClick={() => {
                  setShowDraftModal(false);
                  setSendError(null);
                }}
                className="px-4 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-100 rounded-xl disabled:opacity-50"
              >
                ביטול
              </button>
              <button
                type="button"
                disabled={isDrafting || isSending || !draftContent.trim()}
                onClick={handleSendNotification}
                className="px-5 py-2 rounded-xl bg-teal-600 hover:bg-teal-700 text-white text-xs font-bold transition-colors shadow-sm flex items-center gap-1.5 disabled:opacity-50"
              >
                {isSending ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
                <span>{isSending ? 'שולח...' : 'שלח הודעת עידוד'}</span>
              </button>
            </div>
          </div>
        </div>
      </Modal>
    </div>
  );
};