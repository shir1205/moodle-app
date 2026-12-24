/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { BoldText } from '../components/common/BoldText';
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { CourseService } from '../services/courseService';
import {
  AnalyticsService,
  StudentComparisonResponse,
  StudentProgressResponse,
} from '../services/analyticsService';
import { AiService } from '../services/aiService';
import { AI_CONFIG } from '../config/constants';
import { Course } from '../types';
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Legend,
} from 'recharts';
import {
  TrendingUp,
  Award,
  Sparkles,
  BookOpen,
  Calendar,
  CheckCircle2,
  Clock,
  Info,
  Loader2,
  AlertTriangle,
  RefreshCw,
  Users,
  ShieldCheck,
} from 'lucide-react';

const formatDate = (raw: string | null, withTime = false): string => {
  if (!raw) return '—';
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return raw;
  return withTime ? d.toLocaleString('he-IL') : d.toLocaleDateString('he-IL');
};

export const StudentDashboardPage: React.FC = () => {
  const { currentUser, role } = useAuth();

  const [apiCourses, setApiCourses] = useState<Course[]>([]);
  const [selectedCourseId, setSelectedCourseId] = useState<string>('all');
  const [chartView, setChartView] = useState<'assignments' | 'courses'>('assignments');
  const [progress, setProgress] = useState<StudentProgressResponse | null>(null);
  const [comparison, setComparison] = useState<StudentComparisonResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  // AI Recommendation State
  const [aiTip, setAiTip] = useState<string>('');
  const [aiError, setAiError] = useState<string | null>(null);
  const [aiLoading, setAiLoading] = useState<boolean>(false);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    CourseService.fetchMyCoursesFromApi(controller.signal)
      .then((fetched) => {
        if (active) {
          setApiCourses(fetched);
        }
      })
      .catch((err: any) => {
        if (active && err?.name !== 'AbortError') {
          setApiCourses([]);
        }
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [currentUser?.id, role]);

  const coursesByKey = useMemo(() => {
    const map = new Map<string, Course>();
    apiCourses.forEach((c) => {
      map.set(c.id, c);
      map.set(c.id.toLowerCase(), c);
      if (c.code) {
        map.set(c.code, c);
        map.set(c.code.toLowerCase(), c);
      }
    });
    return map;
  }, [apiCourses]);

  const resolveCourseLabel = useCallback(
    (courseId: string): string => {
      const normalized = (courseId || '').trim();
      const matched =
        coursesByKey.get(normalized) ||
        coursesByKey.get(normalized.toLowerCase());
      if (matched) {
        return `${matched.code} - ${matched.title}`;
      }
      const localCourse = CourseService.getCourseById(normalized);
      return localCourse ? `${localCourse.code} - ${localCourse.title}` : normalized;
    },
    [coursesByKey]
  );

  const loadDashboardData = useCallback(async (courseId: string) => {
    setLoading(true);
    setError(null);
    const param = courseId === 'all' ? undefined : courseId;
    try {
      const [progressData, comparisonData] = await Promise.all([
        AnalyticsService.fetchMyProgress(param),
        AnalyticsService.fetchMyComparison(param),
      ]);
      setProgress(progressData);
      setComparison(comparisonData);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'אירעה שגיאה בטעינת נתוני ההתקדמות והציונים'
      );
      setProgress(null);
      setComparison(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadDashboardData(selectedCourseId);
  }, [selectedCourseId, loadDashboardData]);

  const availableCourses = useMemo(() => {
    const backendCourses =
      progress?.available_courses ?? comparison?.available_courses ?? [];
    const ids: string[] = [];
    const seenIds = new Set<string>();
    const coveredCourseKeys = new Set<string>();

    const markCovered = (course?: Course) => {
      if (!course) return;
      coveredCourseKeys.add(course.id.toLowerCase());
      if (course.code) coveredCourseKeys.add(course.code.toLowerCase());
    };

    backendCourses.forEach((rawCid) => {
      const cid = (rawCid || '').trim();
      if (!cid || seenIds.has(cid)) return;
      seenIds.add(cid);
      ids.push(cid);
      markCovered(
        coursesByKey.get(cid) || coursesByKey.get(cid.toLowerCase())
      );
    });

    apiCourses.forEach((c) => {
      const idKey = c.id.toLowerCase();
      const codeKey = (c.code || '').toLowerCase();
      if (
        seenIds.has(c.id) ||
        coveredCourseKeys.has(idKey) ||
        (codeKey && coveredCourseKeys.has(codeKey))
      ) {
        return;
      }
      seenIds.add(c.id);
      ids.push(c.id);
      markCovered(c);
    });

    return ids;
  }, [apiCourses, progress?.available_courses, comparison?.available_courses, coursesByKey]);

  const hasGradedAssignments = Boolean(progress?.has_grades);
  const hasComparisonData = Boolean(comparison?.has_enough_data);

  // Lookup maps from anonymous comparison response
  const classAvgByAssignment = new Map<string, number | null>(
    (comparison?.assignments_comparison ?? []).map((item) => [
      item.assignment_id,
      item.class_average,
    ])
  );
  const classAvgByCourse = new Map<string, number | null>(
    (comparison?.courses_comparison ?? []).map((item) => [
      item.course_id,
      item.class_average,
    ])
  );

  // Comparison chart datasets (Story #39)
  const assignmentChartData = (comparison?.assignments_comparison ?? [])
    .filter((item) => item.student_grade !== null || item.class_average !== null)
    .map((item) => ({
      name:
        item.assignment_title.length > 20
          ? `${item.assignment_title.substring(0, 18)}...`
          : item.assignment_title,
      'הציון שלי': item.student_grade,
      'ממוצע כיתתי אנונימי': item.class_average,
    }));

  const courseChartData = (comparison?.courses_comparison ?? [])
    .filter((item) => item.student_average !== null || item.class_average !== null)
    .map((item) => {
      const label = resolveCourseLabel(item.course_id);
      return {
        name: label.length > 20 ? `${label.substring(0, 18)}...` : label,
        'הציון שלי': item.student_average,
        'ממוצע כיתתי אנונימי': item.class_average,
      };
    });

  const activeChartData =
    chartView === 'courses' ? courseChartData : assignmentChartData;

  const selectedCourseTitle =
    selectedCourseId === 'all'
      ? 'כל הקורסים'
      : resolveCourseLabel(selectedCourseId);

  const handleGenerateAiTip = async () => {
    if (!progress || !currentUser) return;
    setAiLoading(true);
    setAiTip('');
    setAiError(null);

    try {
      const classAvgText =
        comparison && comparison.has_enough_data && comparison.class_average !== null
          ? `${comparison.class_average}`
          : 'אין מספיק נתונים';
      const summaryStr = `השלמת ${progress.completion_rate_percent}% מהמטלות (${progress.completed_assignments_count}/${progress.total_assignments_count}), ממוצע נוכחי: ${progress.student_average ?? 'אין עדיין ציונים'}, ממוצע כיתתי אנונימי: ${classAvgText}. פירוט מטלות: ${progress.assignment_grades
        .map((g) => `${g.assignment_title}: ${g.student_grade ?? 'טרם פורסם ציון'}`)
        .join(', ')}`;
      const res = await AiService.getStudentRecommendation(
        currentUser.name,
        selectedCourseTitle,
        summaryStr
      );
      if (res.isFallback) {
        setAiError(AI_CONFIG.BUSY_FALLBACK_MESSAGE);
      } else {
        setAiTip(res.recommendation);
      }
    } catch {
      setAiError(AI_CONFIG.BUSY_FALLBACK_MESSAGE);
    } finally {
      setAiLoading(false);
    }
  };

  return (
    <div className="space-y-6 max-w-6xl mx-auto">
      {/* Header & Course Switcher */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-slate-200 dark:border-slate-800">
        <div>
          <h1 className="text-2xl font-extrabold text-slate-900 dark:text-white flex items-center gap-2">
            <TrendingUp className="w-6 h-6 text-indigo-600" />
            <span>לוח ביצועים והתקדמות אקדמית</span>
          </h1>
          <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400 mt-1">
            מעקב אישי בזמן אמת אחר הציונים שפורסמו, אחוז השלמת המטלות והשוואה אנונימית לממוצע הכיתה
          </p>
        </div>

        {/* Course Selector */}
        <div className="flex items-center gap-2 max-w-full">
          <BookOpen className="w-4 h-4 text-indigo-500 shrink-0" />
          <select
            value={selectedCourseId}
            onChange={(e) => {
              setSelectedCourseId(e.target.value);
              setAiTip('');
              setAiError(null);
            }}
            className="max-w-full py-2 px-3 text-xs sm:text-sm rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 font-bold text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            <option value="all">כל הקורסים</option>
            {availableCourses.map((cid) => (
              <option key={cid} value={cid}>
                {resolveCourseLabel(cid)}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Loading State */}
      {loading && (
        <div className="p-12 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 flex flex-col items-center justify-center gap-3 text-slate-500">
          <Loader2 className="w-7 h-7 animate-spin text-indigo-600" />
          <span className="text-sm font-medium">טוען נתוני התקדמות, ציונים והשוואה כיתתית...</span>
        </div>
      )}

      {/* Error State */}
      {!loading && error && (
        <div className="p-6 rounded-2xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 flex flex-col sm:flex-row sm:items-center justify-between gap-4 text-rose-900 dark:text-rose-200">
          <div className="flex items-center gap-3">
            <AlertTriangle className="w-5 h-5 text-rose-600 shrink-0" />
            <span className="text-sm font-medium">{error}</span>
          </div>
          <button
            onClick={() => loadDashboardData(selectedCourseId)}
            className="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold flex items-center gap-1.5 shrink-0 transition-colors"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>נסה שוב</span>
          </button>
        </div>
      )}

      {/* Main Content */}
      {!loading && !error && progress && (
        <>
          {/* Completion Rate Progress Bar */}
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-6 shadow-sm space-y-3">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                  התקדמות כללית: {selectedCourseTitle}
                </h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  מחושב לפי מטלות שהוגשו מתוך כלל המטלות הפעילות ({progress.completed_assignments_count} מתוך {progress.total_assignments_count} מטלות)
                </p>
              </div>
              <span className="text-2xl font-black text-indigo-600 dark:text-indigo-400 tabular-nums">
                {progress.completion_rate_percent}%
              </span>
            </div>

            <div className="w-full bg-slate-100 dark:bg-slate-800 h-3 rounded-full overflow-hidden">
              <div
                className="bg-gradient-to-l from-indigo-600 to-teal-500 h-full rounded-full transition-all duration-700"
                style={{ width: `${progress.completion_rate_percent}%` }}
              />
            </div>
          </div>

          {/* Metric KPI Cards */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            {/* Personal Average */}
            <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm flex items-center justify-between">
              <div>
                <div className="text-xs text-slate-500 font-semibold mb-1">
                  הממוצע האישי שלי
                </div>
                <div className="text-2xl font-black text-indigo-600 dark:text-indigo-400 tabular-nums">
                  {hasGradedAssignments && progress.student_average !== null
                    ? progress.student_average
                    : '—'}
                </div>
                <div className="text-[11px] text-slate-400 mt-0.5">
                  {hasGradedAssignments
                    ? `על בסיס ${progress.graded_assignments_count} ציונים שפורסמו`
                    : 'טרם פורסמו ציונים'}
                </div>
              </div>
              <div className="w-11 h-11 rounded-2xl bg-indigo-50 dark:bg-indigo-950/60 text-indigo-600 flex items-center justify-center shrink-0">
                <Award className="w-5 h-5" />
              </div>
            </div>

            {/* Anonymous Class Average (Story #39) */}
            <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm flex items-center justify-between">
              <div>
                <div className="text-xs text-slate-500 font-semibold mb-1">
                  ממוצע כיתתי (אנונימי)
                </div>
                <div className="text-2xl font-black text-teal-600 dark:text-teal-400 tabular-nums">
                  {hasComparisonData && comparison && comparison.class_average !== null
                    ? comparison.class_average
                    : '—'}
                </div>
                <div className="text-[11px] text-slate-400 mt-0.5">
                  {hasComparisonData && comparison && comparison.delta_from_class !== null
                    ? comparison.delta_from_class >= 0
                      ? `+${comparison.delta_from_class} מעל הממוצע`
                      : `${comparison.delta_from_class} מתחת לממוצע`
                    : 'אין מספיק נתונים להשוואה'}
                </div>
              </div>
              <div className="w-11 h-11 rounded-2xl bg-teal-50 dark:bg-teal-950/60 text-teal-600 flex items-center justify-center shrink-0">
                <Users className="w-5 h-5" />
              </div>
            </div>

            {/* Completion Percent */}
            <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm flex items-center justify-between">
              <div>
                <div className="text-xs text-slate-500 font-semibold mb-1">
                  אחוז השלמת פעילויות
                </div>
                <div className="text-2xl font-black text-slate-900 dark:text-white tabular-nums">
                  {progress.completion_rate_percent}%
                </div>
                <div className="text-[11px] text-slate-400 mt-0.5">
                  התקדמות בהגשת מטלות
                </div>
              </div>
              <div className="w-11 h-11 rounded-2xl bg-slate-100 dark:bg-slate-800 text-indigo-600 flex items-center justify-center shrink-0">
                <TrendingUp className="w-5 h-5" />
              </div>
            </div>

            {/* Assignments submitted */}
            <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm flex items-center justify-between">
              <div>
                <div className="text-xs text-slate-500 font-semibold mb-1">
                  מטלות שהוגשו
                </div>
                <div className="text-2xl font-black text-slate-900 dark:text-white tabular-nums">
                  <bdi dir="ltr">{progress.completed_assignments_count} / {progress.total_assignments_count}</bdi>
                </div>
                <div className="text-[11px] text-slate-400 mt-0.5">
                  מטלות פעילות
                </div>
              </div>
              <div className="w-11 h-11 rounded-2xl bg-slate-100 dark:bg-slate-800 text-emerald-600 flex items-center justify-center shrink-0">
                <CheckCircle2 className="w-5 h-5" />
              </div>
            </div>
          </div>

          {/* Empty Grades Notice (Story #37) */}
          {!hasGradedAssignments && (
            <div className="p-4 rounded-2xl bg-amber-50 dark:bg-amber-950/50 border border-amber-200 dark:border-amber-800 flex items-center gap-3 text-amber-900 dark:text-amber-200 text-xs">
              <Info className="w-5 h-5 text-amber-600 shrink-0" />
              <span>
                {progress.message ||
                  'טרם פורסמו ציונים עבורך – הנתונים יתעדכנו אוטומטית עם פרסום הציון הראשון.'}
              </span>
            </div>
          )}

          {/* Per-Course Summary Cards */}
          {progress.courses_summary.length > 0 && (
            <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-6 shadow-sm space-y-4">
              <h3 className="text-base font-bold text-slate-900 dark:text-white">
                סיכום התקדמות וציונים לפי קורס
              </h3>
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                {progress.courses_summary.map((course) => {
                  const courseClassAvg = classAvgByCourse.get(course.course_id) ?? null;
                  return (
                    <div
                      key={course.course_id}
                      className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-800/30 space-y-2"
                    >
                      <div className="text-xs font-bold text-slate-900 dark:text-white">
                        {resolveCourseLabel(course.course_id)}
                      </div>
                      <div className="flex flex-wrap items-center justify-between gap-1 text-xs text-slate-500">
                        <span>
                          התקדמות: {course.completion_rate_percent}% <bdi dir="ltr">({course.completed_assignments_count}/{course.total_assignments_count})</bdi>
                        </span>
                        <span className="font-bold text-indigo-600 dark:text-indigo-400">
                          אישי: {course.average_grade !== null ? course.average_grade : '—'}
                        </span>
                        <span className="font-bold text-teal-600 dark:text-teal-400">
                          כיתה: {courseClassAvg !== null ? courseClassAvg : '—'}
                        </span>
                      </div>
                      <div className="w-full bg-slate-200 dark:bg-slate-700 h-1.5 rounded-full overflow-hidden">
                        <div
                          className="bg-indigo-600 h-full rounded-full"
                          style={{ width: `${course.completion_rate_percent}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Comparison Chart: Student Grade vs Anonymous Class Average (Story #39) */}
          <div className="min-w-0 bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-6 shadow-sm space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div className="min-w-0">
                <h3 className="text-base font-bold text-slate-900 dark:text-white">
                  השוואת הישגים אישיים מול ממוצע הכיתה האנונימי
                </h3>
                <p className="text-xs text-slate-400 flex items-center gap-1.5 mt-0.5">
                  <ShieldCheck className="w-3.5 h-3.5 text-teal-500 shrink-0" />
                  <span>
                    פרטיות מובטחת: מוצג ממוצע כיתתי אגרגטיבי בלבד ללא שמות או ציונים אישיים של סטודנטים אחרים
                  </span>
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {/* Toggle between assignment-level and course-level comparison */}
                <div className="inline-flex rounded-xl border border-slate-200 dark:border-slate-700 p-0.5 bg-slate-50 dark:bg-slate-800 text-xs">
                  <button
                    type="button"
                    onClick={() => setChartView('assignments')}
                    className={`px-3 py-1.5 rounded-lg font-bold transition-colors ${
                      chartView === 'assignments'
                        ? 'bg-white dark:bg-slate-900 text-indigo-600 shadow-sm'
                        : 'text-slate-500 hover:text-slate-700'
                    }`}
                  >
                    לפי מטלות
                  </button>
                  <button
                    type="button"
                    onClick={() => setChartView('courses')}
                    className={`px-3 py-1.5 rounded-lg font-bold transition-colors ${
                      chartView === 'courses'
                        ? 'bg-white dark:bg-slate-900 text-indigo-600 shadow-sm'
                        : 'text-slate-500 hover:text-slate-700'
                    }`}
                  >
                    לפי קורסים
                  </button>
                </div>

                <button
                  onClick={handleGenerateAiTip}
                  disabled={aiLoading}
                  className="px-3.5 py-2 bg-gradient-to-r from-indigo-600 to-indigo-500 hover:from-indigo-700 hover:to-indigo-600 text-white rounded-xl text-xs font-bold transition-all shadow-sm flex items-center gap-1.5 shrink-0 disabled:opacity-50"
                >
                  {aiLoading ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Sparkles className="w-4 h-4" />
                  )}
                  <span>המלצת AI</span>
                </button>
              </div>
            </div>

            {aiError && (
              <div className="p-4 rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 text-xs text-amber-800 dark:text-amber-200 flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
                <span>{aiError}</span>
              </div>
            )}

            {aiTip && (
              <div className="p-4 rounded-xl bg-indigo-50/70 dark:bg-indigo-950/40 border border-indigo-200 dark:border-indigo-800 text-xs text-indigo-950 dark:text-indigo-200 leading-relaxed space-y-1.5">
                <div className="font-bold flex items-center gap-1.5 text-indigo-700 dark:text-indigo-300">
                  <Sparkles className="w-4 h-4" />
                  <span>המלצת AI מותאמת אישית:</span>
                </div>
                <p className="whitespace-pre-wrap"><BoldText text={aiTip} /></p>
              </div>
            )}

            {/* Insufficient Data Message (Story #39 Acceptance Criterion #5) */}
            {!hasComparisonData || activeChartData.length === 0 ? (
              <div className="p-6 rounded-xl bg-slate-50 dark:bg-slate-800/40 border border-slate-200 dark:border-slate-700 flex items-center justify-center gap-3 text-slate-600 dark:text-slate-300 text-xs">
                <Info className="w-5 h-5 text-indigo-500 shrink-0" />
                <span>
                  {comparison?.message ||
                    'אין עדיין מספיק נתונים להשוואה לממוצע הכיתה.'}
                </span>
              </div>
            ) : (
              <div className="h-72 w-full pt-4">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={activeChartData}
                    margin={{ top: 10, right: 10, left: 0, bottom: 28 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                    <XAxis
                      dataKey="name"
                      tick={{ fontSize: 11 }}
                      interval="preserveStartEnd"
                      minTickGap={16}
                    />
                    <YAxis domain={[0, 100]} tick={{ fontSize: 11 }} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#0F172A',
                        color: '#FFFFFF',
                        borderRadius: '12px',
                        border: 'none',
                        fontSize: '12px',
                      }}
                    />
                    <Legend wrapperStyle={{ fontSize: '12px', paddingTop: '10px' }} />
                    <Bar dataKey="הציון שלי" fill="#4F46E5" radius={[6, 6, 0, 0]} />
                    <Bar dataKey="ממוצע כיתתי אנונימי" fill="#14B8A6" radius={[6, 6, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </div>

          {/* Bottom Grid: Grades Table & Upcoming Assignments */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            {/* Grades Table */}
            <div className="min-w-0 lg:col-span-2 bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-6 shadow-sm space-y-4">
              <h3 className="text-base font-bold text-slate-900 dark:text-white">
                פירוט ציוני מטלות והשוואה לממוצע הכיתה
              </h3>

              {progress.assignment_grades.length === 0 ? (
                <div className="py-8 text-center text-xs text-slate-400">
                  אין מטלות פעילות להצגה כרגע.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-start text-xs border-collapse">
                    <thead>
                      <tr className="border-b border-slate-200 dark:border-slate-800 text-slate-400">
                        <th className="py-2.5 px-3 font-semibold text-start">שם המטלה</th>
                        <th className="py-2.5 px-3 font-semibold text-start">קורס</th>
                        <th className="py-2.5 px-3 font-semibold text-start">מועד הגשה</th>
                        <th className="py-2.5 px-3 font-semibold text-start">ציון אישי</th>
                        <th className="py-2.5 px-3 font-semibold text-start">ממוצע כיתה</th>
                        <th className="py-2.5 px-3 font-semibold text-start">משוב</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                      {progress.assignment_grades.map((g) => {
                        const aClassAvg = classAvgByAssignment.get(g.assignment_id) ?? null;
                        return (
                          <tr
                            key={g.assignment_id}
                            className="hover:bg-slate-50 dark:hover:bg-slate-800/40"
                          >
                            <td className="py-3 px-3 font-bold text-slate-900 dark:text-white">
                              {g.assignment_title}
                            </td>
                            <td className="py-3 px-3 text-slate-500">
                              {resolveCourseLabel(g.course_id)}
                            </td>
                            <td className="py-3 px-3 text-slate-500 tabular-nums">
                              {formatDate(g.due_date)}
                            </td>
                            <td className="py-3 px-3 tabular-nums font-bold">
                              {g.student_grade !== null ? (
                                <span
                                  className={
                                    g.student_grade >= 60
                                      ? 'text-indigo-600 dark:text-indigo-400'
                                      : 'text-rose-600'
                                  }
                                >
                                  <bdi dir="ltr">{g.student_grade} / {g.max_grade}</bdi>
                                </span>
                              ) : (
                                <span className="text-slate-400 font-normal">
                                  {g.status === 'not_submitted'
                                    ? 'טרם הוגש'
                                    : 'הוגש · ממתין לציון'}
                                </span>
                              )}
                            </td>
                            <td className="py-3 px-3 text-teal-600 dark:text-teal-400 tabular-nums font-semibold">
                              {aClassAvg !== null ? aClassAvg : '—'}
                            </td>
                            <td className="py-3 px-3 text-slate-500">
                              {g.feedback || '—'}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            {/* Upcoming Assignments List */}
            <div className="min-w-0 bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-6 shadow-sm space-y-4">
              <h3 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
                <Clock className="w-4 h-4 text-indigo-600" />
                <span>מטלות קרובות להגשה</span>
              </h3>

              {progress.upcoming_assignments.length === 0 ? (
                <div className="py-8 text-center text-xs text-slate-400">
                  אין מטלות פתוחות להגשה כעת.
                </div>
              ) : (
                <div className="space-y-3">
                  {progress.upcoming_assignments.map((a) => (
                    <Link
                      key={a.id}
                      to={`/courses/${a.course_id}/assignments/${a.id}`}
                      data-testid="upcoming-assignment"
                      className="block hover:border-indigo-400 transition-colors p-3.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-800/30 space-y-2"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="text-xs font-bold text-slate-900 dark:text-white line-clamp-1">
                          {a.title}
                        </div>
                        {a.is_submitted && (
                          <span className="text-[10px] px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-700 font-bold shrink-0">
                            הוגש
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] text-slate-500 flex items-center gap-1.5">
                        <Calendar className="w-3.5 h-3.5" />
                        <span>מועד יעד: {formatDate(a.due_date, true)}</span>
                      </div>
                    </Link>
                  ))}
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
};