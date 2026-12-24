/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { BoldText } from '../components/common/BoldText';
import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { CourseService } from '../services/courseService';
import {
  AnalyticsService,
  CourseAnalyticsResponse,
} from '../services/analyticsService';
import { AiService } from '../services/aiService';
import { AI_CONFIG } from '../config/constants';
import { Course } from '../types';
import { EmptyState } from '../components/common/EmptyState';
import {
  BarChart,
  Bar,
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from 'recharts';
import {
  Users,
  Award,
  AlertTriangle,
  TrendingUp,
  Sparkles,
  BookOpen,
  Filter,
  Loader2,
  RefreshCw,
} from 'lucide-react';

export const LecturerDashboardPage: React.FC = () => {
  const { currentUser, role } = useAuth();

  const [courses, setCourses] = useState<Course[]>([]);
  const [coursesLoading, setCoursesLoading] = useState<boolean>(true);
  const [coursesError, setCoursesError] = useState<string | null>(null);
  const [selectedCourseId, setSelectedCourseId] = useState<string>('');
  const [selectedAssignmentId, setSelectedAssignmentId] = useState<string>('all');

  // Live course analytics from backend-core (GET /analytics/course/{course_id})
  const [analytics, setAnalytics] = useState<CourseAnalyticsResponse | null>(null);
  const [analyticsLoading, setAnalyticsLoading] = useState<boolean>(false);
  const [analyticsError, setAnalyticsError] = useState<string | null>(null);

  // Live at-risk count from backend-core (GET /analytics/at-risk)
  const [atRiskCount, setAtRiskCount] = useState<number | null>(null);
  const [atRiskLoading, setAtRiskLoading] = useState<boolean>(true);
  const [atRiskError, setAtRiskError] = useState<string | null>(null);

  // AI Class Insights State
  const [classInsights, setClassInsights] = useState<string>('');
  const [insightsError, setInsightsError] = useState<string | null>(null);
  const [insightsLoading, setInsightsLoading] = useState<boolean>(false);

  const loadCourses = useCallback(async (signal?: AbortSignal) => {
    setCoursesLoading(true);
    setCoursesError(null);
    try {
      const fetched = await CourseService.fetchMyCoursesFromApi(signal);
      setCourses(fetched);
      setSelectedCourseId((prev) => {
        if (prev && fetched.some((c) => c.id === prev)) return prev;
        return fetched.length > 0 ? fetched[0].id : '';
      });
    } catch (err: any) {
      if (err?.name !== 'AbortError') {
        setCoursesError(err?.message || 'לא ניתן לטעון את הקורסים מהשרת כרגע.');
        setCourses([]);
        setSelectedCourseId('');
      }
    } finally {
      if (!signal?.aborted) {
        setCoursesLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    loadCourses(controller.signal);
    return () => controller.abort();
  }, [currentUser?.id, role, loadCourses]);

  const loadCourseAnalytics = useCallback(async () => {
    if (coursesLoading) return;
    if (!selectedCourseId) {
      setAnalytics(null);
      setAnalyticsLoading(false);
      setAnalyticsError(null);
      return;
    }
    setAnalyticsLoading(true);
    setAnalyticsError(null);
    try {
      const data = await AnalyticsService.fetchCourseAnalytics(
        selectedCourseId,
        selectedAssignmentId
      );
      setAnalytics(data);
    } catch (err) {
      const message =
        err instanceof Error && err.message
          ? err.message
          : 'לא ניתן לטעון את נתוני האנליטיקה של הקורס מהשרת';
      setAnalyticsError(message);
      setAnalytics(null);
    } finally {
      setAnalyticsLoading(false);
    }
  }, [selectedCourseId, selectedAssignmentId, coursesLoading]);

  useEffect(() => {
    loadCourseAnalytics();
  }, [loadCourseAnalytics]);

  const loadAtRiskCount = useCallback(async () => {
    if (coursesLoading) return;
    if (!selectedCourseId) {
      setAtRiskCount(0);
      setAtRiskLoading(false);
      setAtRiskError(null);
      return;
    }
    setAtRiskLoading(true);
    setAtRiskError(null);
    try {
      const list = await AnalyticsService.fetchAtRiskStudents(selectedCourseId);
      setAtRiskCount(list.length);
    } catch (err) {
      const message =
        err instanceof Error && err.message
          ? err.message
          : 'לא ניתן לטעון נתוני סטודנטים בסיכון מהשרת';
      setAtRiskError(message);
      setAtRiskCount(null);
    } finally {
      setAtRiskLoading(false);
    }
  }, [selectedCourseId, coursesLoading]);

  useEffect(() => {
    loadAtRiskCount();
  }, [loadAtRiskCount]);

  const selectedCourse = courses.find((c) => c.id === selectedCourseId);
  const assignments = analytics?.assignments ?? [];
  const hasGradedData = Boolean(analytics?.has_graded_data);
  const hasTrendsData = (analytics?.weekly_submission_trends?.length ?? 0) > 0;

  const handleGenerateClassInsights = async () => {
    if (!selectedCourse || !analytics) return;
    setInsightsLoading(true);
    setClassInsights('');
    setInsightsError(null);

    const histogramSummary = analytics.histogram
      .map((h) => `${h.range}: ${h.count} סטודנטים`)
      .join(', ');

    try {
      const res = await AiService.getClassInsights({
        courseTitle: selectedCourse.title,
        classAverage: analytics.class_average ?? 0,
        classMedian: analytics.class_median ?? 0,
        submissionRatePercent: analytics.submission_rate_percent,
        atRiskCount: atRiskCount ?? 0,
        histogramSummary,
      });
      if (res.isFallback) {
        setInsightsError(AI_CONFIG.BUSY_FALLBACK_MESSAGE);
      } else {
        setClassInsights(res.insights);
      }
    } catch {
      setInsightsError(AI_CONFIG.BUSY_FALLBACK_MESSAGE);
    } finally {
      setInsightsLoading(false);
    }
  };

  if (coursesLoading) {
    return (
      <div className="max-w-4xl mx-auto py-12 flex flex-col items-center justify-center gap-3 text-slate-500">
        <Loader2 className="w-7 h-7 animate-spin text-indigo-600" />
        <span className="text-sm font-medium">טוען את הקורסים ונתוני הדאשבורד מהשרת...</span>
      </div>
    );
  }

  if (coursesError) {
    return (
      <div className="max-w-4xl mx-auto py-8">
        <div className="p-6 rounded-2xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 flex flex-col sm:flex-row sm:items-center justify-between gap-4 text-rose-900 dark:text-rose-200">
          <div className="flex items-center gap-3">
            <AlertTriangle className="w-5 h-5 text-rose-600 shrink-0" />
            <span className="text-sm font-medium">{coursesError}</span>
          </div>
          <button
            type="button"
            onClick={() => loadCourses()}
            className="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold flex items-center gap-1.5 shrink-0 transition-colors"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>נסה שוב</span>
          </button>
        </div>
      </div>
    );
  }

  if (courses.length === 0) {
    return (
      <div className="max-w-4xl mx-auto py-8">
        <EmptyState
          icon={BookOpen}
          title="אין קורסים משויכים להצגה"
          description="לא נמצאו קורסים בהוראתך במערכת — עם שיוך קורס יופיעו כאן מדדי הכיתה ונורות האזהרה."
        />
      </div>
    );
  }

  return (
    <div className="space-y-6 max-w-6xl mx-auto">
      {/* Header & Filters */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-slate-200 dark:border-slate-800">
        <div>
          <h1 className="text-2xl font-extrabold text-slate-900 dark:text-white flex items-center gap-2">
            <TrendingUp className="w-6 h-6 text-indigo-600 shrink-0" />
            <span>לוח מחוונים פדגוגי למרצה</span>
          </h1>
          <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400 mt-1">
            ניתוח התפלגות ציונים, מעקב שיעורי הגשה, זיהוי סטודנטים בסיכון ותובנות AI כיתתיות
          </p>
        </div>

        {/* Course & Assignment Filters */}
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex items-center gap-1.5 text-xs text-slate-500">
            <BookOpen className="w-4 h-4 text-indigo-500" />
            <select
              value={selectedCourseId}
              onChange={(e) => {
                setSelectedCourseId(e.target.value);
                setSelectedAssignmentId('all');
                setClassInsights('');
                setInsightsError(null);
              }}
              className="max-w-full py-1.5 px-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-bold text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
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
              onChange={(e) => {
                setSelectedAssignmentId(e.target.value);
                setClassInsights('');
                setInsightsError(null);
              }}
              className="max-w-full py-1.5 px-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-medium text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
            >
              <option value="all">כלל המטלות בקורס</option>
              {assignments.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.title}
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>

      {/* Analytics Error Banner */}
      {analyticsError && (
        <div className="p-4 rounded-2xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-rose-900 dark:text-rose-200">
          <div className="flex items-center gap-2.5 text-xs sm:text-sm font-medium">
            <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
            <span>{analyticsError}</span>
          </div>
          <button
            type="button"
            onClick={loadCourseAnalytics}
            className="px-3.5 py-1.5 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold flex items-center gap-1.5 shrink-0"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>נסה שוב</span>
          </button>
        </div>
      )}

      {/* 4 KPI Cards (Live from Supabase) */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {/* Class Average */}
        <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm flex items-center justify-between">
          <div>
            <div className="text-xs text-slate-500 font-semibold mb-1">ממוצע כיתתי</div>
            <div className="text-2xl font-black text-slate-900 dark:text-white tabular-nums">
              {analyticsLoading
                ? '...'
                : hasGradedData && analytics?.class_average !== null
                ? analytics?.class_average
                : '—'}
            </div>
            <div className="text-[11px] text-slate-400 mt-0.5">
              {analyticsLoading
                ? 'טוען מהשרת...'
                : hasGradedData
                ? 'סולם ציונים מתוך 100'
                : 'אין עדיין ציונים'}
            </div>
          </div>
          <div className="w-11 h-11 rounded-2xl bg-indigo-50 dark:bg-indigo-950/60 text-indigo-600 flex items-center justify-center">
            <Award className="w-5 h-5" />
          </div>
        </div>

        {/* Class Median */}
        <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm flex items-center justify-between">
          <div>
            <div className="text-xs text-slate-500 font-semibold mb-1">חציון ציונים</div>
            <div className="text-2xl font-black text-slate-900 dark:text-white tabular-nums">
              {analyticsLoading
                ? '...'
                : hasGradedData && analytics?.class_median !== null
                ? analytics?.class_median
                : '—'}
            </div>
            <div className="text-[11px] text-slate-400 mt-0.5">
              {analyticsLoading
                ? 'טוען מהשרת...'
                : hasGradedData
                ? 'מדד מיקום מרכזי'
                : 'אין עדיין ציונים'}
            </div>
          </div>
          <div className="w-11 h-11 rounded-2xl bg-teal-50 dark:bg-teal-950/60 text-teal-600 flex items-center justify-center">
            <TrendingUp className="w-5 h-5" />
          </div>
        </div>

        {/* Submission Rate */}
        <div className="p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm flex items-center justify-between">
          <div>
            <div className="text-xs text-slate-500 font-semibold mb-1">שיעור הגשות</div>
            <div className="text-2xl font-black text-slate-900 dark:text-white tabular-nums">
              {analyticsLoading
                ? '...'
                : analytics && analytics.enrolled_students_count > 0
                ? `${analytics.submission_rate_percent}%`
                : '—'}
            </div>
            <div className="text-[11px] text-slate-400 mt-0.5">
              {analyticsLoading
                ? 'טוען מהשרת...'
                : analytics && analytics.enrolled_students_count > 0
                ? `מתוך ${analytics.enrolled_students_count} רשומים`
                : 'אין סטודנטים רשומים'}
            </div>
          </div>
          <div className="w-11 h-11 rounded-2xl bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-200 flex items-center justify-center">
            <Users className="w-5 h-5" />
          </div>
        </div>

        {/* At-Risk Students Count (Live from Server) */}
        {atRiskLoading ? (
          <div className="p-5 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm flex items-center justify-between">
            <div>
              <div className="text-xs font-semibold text-slate-500 mb-1">סטודנטים בסיכון</div>
              <div className="text-xs text-slate-400">טוען נתונים מהשרת...</div>
            </div>
            <Loader2 className="w-5 h-5 animate-spin text-indigo-600 shrink-0" />
          </div>
        ) : atRiskError ? (
          <div className="p-4 rounded-2xl border border-rose-200 dark:border-rose-800 bg-rose-50/70 dark:bg-rose-950/30 shadow-sm space-y-2">
            <div className="text-xs font-bold text-rose-800 dark:text-rose-200 flex items-center gap-1.5">
              <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
              <span>שגיאה בטעינת סיכון מהשרת</span>
            </div>
            <p className="text-[11px] text-rose-700 dark:text-rose-300 line-clamp-2">{atRiskError}</p>
            <button
              type="button"
              onClick={loadAtRiskCount}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-[11px] font-bold"
            >
              <RefreshCw className="w-3 h-3" />
              <span>נסה שוב</span>
            </button>
          </div>
        ) : atRiskCount === 0 ? (
          <Link
            to="/lecturer/at-risk"
            className="p-5 rounded-2xl border transition-all duration-300 flex items-center justify-between group shadow-sm bg-emerald-50/60 dark:bg-emerald-950/20 border-emerald-200 dark:border-emerald-900/60 hover:shadow-md"
          >
            <div>
              <div className="text-xs font-bold text-emerald-800 dark:text-emerald-300 mb-1">
                סטודנטים בסיכון
              </div>
              <div className="text-2xl font-black text-emerald-600 dark:text-emerald-400 tabular-nums">
                0
              </div>
              <div className="text-[11px] text-emerald-700/80 dark:text-emerald-300/80 mt-0.5 group-hover:underline">
                אין סטודנטים בסיכון כרגע
              </div>
            </div>
            <div className="w-11 h-11 rounded-2xl bg-emerald-100 dark:bg-emerald-900/60 text-emerald-600 flex items-center justify-center shrink-0">
              <Users className="w-5 h-5" />
            </div>
          </Link>
        ) : (
          <Link
            to="/lecturer/at-risk"
            className="p-5 rounded-2xl border transition-all duration-300 flex items-center justify-between group shadow-sm bg-rose-50/70 dark:bg-rose-950/30 border-rose-300 dark:border-rose-900/70 hover:shadow-md"
          >
            <div>
              <div className="text-xs font-bold text-rose-800 dark:text-rose-300 mb-1 flex items-center gap-1.5">
                <span>סטודנטים בסיכון</span>
                <span className="text-[10px] bg-rose-200 dark:bg-rose-900 text-rose-900 dark:text-rose-100 px-1.5 rounded-full">
                  דרוש מעקב
                </span>
              </div>
              <div className="text-2xl font-black text-rose-600 dark:text-rose-400 tabular-nums">
                {atRiskCount}
              </div>
              <div className="text-[11px] text-rose-700/80 dark:text-rose-300/80 mt-0.5 group-hover:underline">
                מעבר למוקד הטיפול &larr;
              </div>
            </div>
            <div className="w-11 h-11 rounded-2xl bg-rose-100 dark:bg-rose-900/60 text-rose-600 flex items-center justify-center shrink-0">
              <AlertTriangle className="w-5 h-5" />
            </div>
          </Link>
        )}
      </div>

      {/* AI Class Insights Section */}
      <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-6 shadow-sm space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
              <Sparkles className="w-5 h-5 text-indigo-600" />
              <span>תובנות AI פדגוגיות על הכיתה</span>
            </h3>
            <p className="text-xs text-slate-500">
              פרטיות מובטחת: ל-AI נשלחים מדדים סטטיסטיים אגרגטיביים בלבד (ללא שמות או תעודות זהות)
            </p>
          </div>

          <button
            onClick={handleGenerateClassInsights}
            disabled={insightsLoading || analyticsLoading || !analytics}
            className="px-4 py-2 bg-gradient-to-r from-indigo-600 to-indigo-500 hover:from-indigo-700 hover:to-indigo-600 text-white rounded-xl text-xs font-bold transition-all shadow-sm flex items-center gap-1.5 shrink-0 disabled:opacity-50"
          >
            {insightsLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
            <span>הפק תובנות AI על הכיתה (&lt; 2 שניות)</span>
          </button>
        </div>

        {insightsError ? (
          <div className="p-4 rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 text-xs text-amber-800 dark:text-amber-200 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
            <span>{insightsError}</span>
          </div>
        ) : classInsights ? (
          <div className="p-4 rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-700 text-xs sm:text-sm text-slate-800 dark:text-slate-200 leading-relaxed whitespace-pre-wrap animate-in fade-in">
            <BoldText text={classInsights} />
          </div>
        ) : (
          <div className="text-center py-6 text-xs text-slate-400 border border-dashed rounded-xl border-slate-200 dark:border-slate-800">
            לחץ/י על הכפתור להפקת תובנות פדגוגיות מבוססות AI על התפלגות הכיתה, צווארי בקבוק ונושאים לחיזוק.
          </div>
        )}
      </div>

      {/* Visual Analytics Charts: Histogram & Submission Trend */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Grade Distribution Histogram */}
        <div className="min-w-0 bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-6 shadow-sm space-y-4">
          <h3 className="text-base font-bold text-slate-900 dark:text-white">
            היסטוגרמת התפלגות ציונים (Grade Histogram)
          </h3>
          <p className="text-xs text-slate-400">
            התפלגות תלמידי הקורס בחלוקה לטווחי ציונים (0-59, 60-69, 70-79, 80-89, 90-100)
          </p>

          {analyticsLoading ? (
            <div className="h-60 flex items-center justify-center text-xs text-slate-400 gap-2">
              <Loader2 className="w-5 h-5 animate-spin text-indigo-600" />
              <span>טוען נתוני התפלגות...</span>
            </div>
          ) : !hasGradedData || !analytics ? (
            <div className="h-60 flex items-center justify-center rounded-xl bg-slate-50 dark:bg-slate-800/40 border border-dashed border-slate-200 dark:border-slate-700 text-xs text-slate-500">
              אין עדיין ציונים להצגה בהתפלגות הקורס.
            </div>
          ) : (
            <div className="h-60 w-full pt-2">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={analytics.histogram} margin={{ top: 10, right: 10, left: 0, bottom: 10 }}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                  <XAxis dataKey="range" tick={{ fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0F172A',
                      color: '#FFFFFF',
                      borderRadius: '12px',
                      border: 'none',
                      fontSize: '12px',
                    }}
                  />
                  <Bar dataKey="count" name="מספר סטודנטים" fill="#4F46E5" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>

        {/* Submission Trends Across Assignments */}
        <div className="min-w-0 bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-6 shadow-sm space-y-4">
          <h3 className="text-base font-bold text-slate-900 dark:text-white">
            מגמת הגשות לאורך מטלות הקורס (Submission Trends)
          </h3>
          <p className="text-xs text-slate-400">
            מעקב אחר כמות ההגשות בפועל בכל מטלה שפורסמה בקורס
          </p>

          {analyticsLoading ? (
            <div className="h-60 flex items-center justify-center text-xs text-slate-400 gap-2">
              <Loader2 className="w-5 h-5 animate-spin text-indigo-600" />
              <span>טוען מגמת הגשות...</span>
            </div>
          ) : !hasTrendsData || !analytics ? (
            <div className="h-60 flex items-center justify-center rounded-xl bg-slate-50 dark:bg-slate-800/40 border border-dashed border-slate-200 dark:border-slate-700 text-xs text-slate-500 text-center px-4">
              אין עדיין הגשות להצגה במגמת הקורס.
            </div>
          ) : (
            <div className="h-60 w-full pt-2">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={analytics.weekly_submission_trends} margin={{ top: 10, right: 10, left: 0, bottom: 10 }}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                  <XAxis dataKey="week" tick={{ fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0F172A',
                      color: '#FFFFFF',
                      borderRadius: '12px',
                      border: 'none',
                      fontSize: '12px',
                    }}
                  />
                  <Line
                    type="monotone"
                    dataKey="count"
                    name="הגשות בפועל"
                    stroke="#14B8A6"
                    strokeWidth={3}
                    dot={{ r: 5 }}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};