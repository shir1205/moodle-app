/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import {
  NotificationService,
  formatEmbeddedIsoDates,
  formatNotificationDateTime,
} from '../services/notificationService';
import { getAuthToken } from '../services/apiClient';
import { CourseService } from '../services/courseService';
import { ROLES } from '../config/constants';
import { Notification, NotificationPreference, NotificationType } from '../types';
import { EmptyState } from '../components/common/EmptyState';
import {
  Bell,
  CheckCheck,
  Award,
  Sparkles,
  FileCheck,
  Clock,
  MessageSquare,
  AlertTriangle,
  Mail,
  Sliders,
  CheckCircle2,
  Loader2,
  RefreshCw,
} from 'lucide-react';

const courseIdOf = (link?: string) => link?.match(/^\/courses\/([^/?#]+)/)?.[1];

export const NotificationsPage: React.FC = () => {
  const { currentUser, refreshUnreadCount } = useAuth();
  const { showToast } = useToast();
  const navigate = useNavigate();

  const [activeTab, setActiveTab] = useState<'center' | 'preferences'>('center');
  const [filterType, setFilterType] = useState<'all' | 'unread'>('all');

  // Notifications state (never fall back to SEED_NOTIFICATIONS)
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [unreadNotifications, setUnreadNotifications] = useState<Notification[] | null>(null);
  const [isLoadingNotifications, setIsLoadingNotifications] = useState<boolean>(() =>
    Boolean(currentUser && getAuthToken())
  );
  const [notificationsError, setNotificationsError] = useState<string | null>(null);
  const [isMarkingAll, setIsMarkingAll] = useState(false);

  const [courseFilter, setCourseFilter] = useState('all');
  const [courseNames, setCourseNames] = useState<Record<string, string>>({});
  const isStaff = currentUser?.role === ROLES.LECTURER;

  useEffect(() => {
    if (!getAuthToken()) return;
    CourseService.fetchMyCoursesFromApi()
      .then((list) =>
        setCourseNames(Object.fromEntries(list.map((c) => [c.id, `${c.code} - ${c.title}`])))
      )
      .catch(() => setCourseNames({}));
  }, [currentUser?.id]);

  // Preferences state
  const [prefs, setPrefs] = useState<NotificationPreference>(() => ({
    userId: currentUser?.id ?? '',
    gradeInApp: true,
    gradeEmail: true,
    aiFeedbackInApp: true,
    aiFeedbackEmail: false,
    newAssignmentInApp: true,
    newAssignmentEmail: true,
    reminderInApp: true,
    reminderEmail: true,
    lecturerMessageInApp: true,
    lecturerMessageEmail: true,
  }));
  const [isLoadingPrefs, setIsLoadingPrefs] = useState<boolean>(() =>
    Boolean(currentUser && getAuthToken())
  );
  const [prefsError, setPrefsError] = useState<string | null>(null);
  const [isSavingPrefs, setIsSavingPrefs] = useState(false);

  const loadNotifications = useCallback(async () => {
    if (!currentUser) return;
    if (!getAuthToken()) {
      setNotifications([]);
      setUnreadNotifications(null);
      setNotificationsError(null);
      setIsLoadingNotifications(false);
      return;
    }
    setIsLoadingNotifications(true);
    setNotificationsError(null);
    try {
      const fetched = await NotificationService.fetchNotifications(currentUser.id);
      setNotifications(fetched);
      if (filterType === 'unread') {
        const unreadOnly = await NotificationService.fetchNotifications(currentUser.id, false);
        setUnreadNotifications(unreadOnly);
      } else {
        setUnreadNotifications(null);
      }
      refreshUnreadCount();
    } catch (err) {
      const message =
        err instanceof Error && err.message
          ? err.message
          : 'לא ניתן לטעון את ההתראות מהשרת כרגע';
      setNotificationsError(message);
      setNotifications([]);
      setUnreadNotifications(null);
    } finally {
      setIsLoadingNotifications(false);
    }
  }, [currentUser, filterType, refreshUnreadCount]);

  const loadPreferences = useCallback(async () => {
    if (!currentUser) return;
    if (!getAuthToken()) {
      setPrefsError(null);
      setIsLoadingPrefs(false);
      return;
    }
    setIsLoadingPrefs(true);
    setPrefsError(null);
    try {
      const fetchedPrefs = await NotificationService.fetchPreferences(currentUser.id);
      setPrefs(fetchedPrefs);
    } catch (err) {
      const message =
        err instanceof Error && err.message
          ? err.message
          : 'לא ניתן לטעון את העדפות ההתראה מהשרת כרגע';
      setPrefsError(message);
    } finally {
      setIsLoadingPrefs(false);
    }
  }, [currentUser]);

  // Sync notifications and preferences from backend-core (Supabase) on mount or user switch
  useEffect(() => {
    if (!currentUser) return;
    loadNotifications();
  }, [currentUser?.id, filterType, loadNotifications]);

  useEffect(() => {
    if (!currentUser) return;
    loadPreferences();
  }, [currentUser?.id, loadPreferences]);

  const byStatus =
    filterType === 'unread'
      ? (unreadNotifications ?? notifications.filter((n) => !n.isRead))
      : notifications;
  const filteredNotifications =
    courseFilter === 'all'
      ? byStatus
      : byStatus.filter((n) => courseIdOf(n.link) === courseFilter);

  const handleMarkAllAsRead = async () => {
    if (!currentUser || isMarkingAll) return;
    setIsMarkingAll(true);
    try {
      await NotificationService.markAllAsRead(currentUser.id);
      setNotifications((prev) => prev.map((n) => ({ ...n, isRead: true })));
      setUnreadNotifications([]);
      refreshUnreadCount();
      showToast('כל ההתראות סומנו כנקראו', 'success');
    } catch (err) {
      const message =
        err instanceof Error && err.message ? err.message : 'שגיאה בסימון ההתראות כנקראו';
      showToast(message, 'error');
    } finally {
      setIsMarkingAll(false);
    }
  };

  const handleNotificationClick = async (n: Notification) => {
    if (!n.isRead) {
      try {
        await NotificationService.markAsRead(n.id);
        setNotifications((prev) =>
          prev.map((item) => (item.id === n.id ? { ...item, isRead: true } : item))
        );
        setUnreadNotifications((prev) => (prev ? prev.filter((item) => item.id !== n.id) : prev));
        refreshUnreadCount();
      } catch (err) {
        const message =
          err instanceof Error && err.message ? err.message : 'שגיאה בעדכון סטטוס ההתראה';
        showToast(message, 'error');
        return;
      }
    }

    if (n.link) {
      navigate(n.link);
    }
  };

  const handleSavePreferences = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentUser) return;
    setIsSavingPrefs(true);
    try {
      const saved = await NotificationService.savePreferences({
        ...prefs,
        userId: currentUser.id,
      });
      setPrefs(saved);
      showToast('העדפות ההתראה נשמרו בהצלחה!', 'success');
    } catch (err) {
      console.error('Failed to save preferences:', err);
      const message =
        err instanceof Error && err.message ? err.message : 'שגיאה בשמירת העדפות ההתראה';
      showToast(message, 'error');
    } finally {
      setIsSavingPrefs(false);
    }
  };

  const getNotificationIcon = (type: NotificationType) => {
    switch (type) {
      case 'grade':
        return <Award className="w-5 h-5 text-emerald-600" />;
      case 'ai_feedback':
        return <Sparkles className="w-5 h-5 text-indigo-600" />;
      case 'assignment':
        return <FileCheck className="w-5 h-5 text-teal-600" />;
      case 'reminder':
        return <Clock className="w-5 h-5 text-amber-600" />;
      case 'lecturer_message':
      case 'at_risk':
        return <MessageSquare className="w-5 h-5 text-rose-600" />;
      default:
        return <Bell className="w-5 h-5 text-indigo-600" />;
    }
  };

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-slate-200 dark:border-slate-800">
        <div>
          <h1 className="text-2xl font-extrabold text-slate-900 dark:text-white flex items-center gap-2">
            <Bell className="w-6 h-6 text-indigo-600" />
            <span>מרכז התראות והודעות מערכת</span>
          </h1>
          <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400 mt-1">
            מעקב אחר פרסום ציונים, מטלות חדשות, תזכורות הגשה והתאמת ערוצי שליחה (באתר ובדוא״ל)
          </p>
        </div>

        {/* Action button if in Center tab */}
        {activeTab === 'center' && !notificationsError && notifications.some((n) => !n.isRead) && (
          <button
            onClick={handleMarkAllAsRead}
            disabled={isMarkingAll}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-bold rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-300 transition-colors shadow-sm shrink-0 disabled:opacity-50"
          >
            <CheckCheck className="w-4 h-4 text-indigo-600" />
            <span>{isMarkingAll ? 'מסמן...' : 'סמן הכל כנקרא'}</span>
          </button>
        )}
      </div>

      {/* Tabs: Center vs Preferences */}
      <div className="flex border-b border-slate-200 dark:border-slate-800 gap-4 overflow-x-auto">
        <button
          onClick={() => setActiveTab('center')}
          className={`pb-3 text-sm font-bold border-b-2 transition-colors whitespace-nowrap shrink-0 ${
            activeTab === 'center'
              ? 'border-indigo-600 text-indigo-600 dark:text-indigo-400'
              : 'border-transparent text-slate-500 hover:text-slate-800'
          }`}
        >
          מרכז ההתראות
        </button>
        <button
          onClick={() => setActiveTab('preferences')}
          className={`pb-3 text-sm font-bold border-b-2 transition-colors flex items-center gap-1.5 whitespace-nowrap shrink-0 ${
            activeTab === 'preferences'
              ? 'border-indigo-600 text-indigo-600 dark:text-indigo-400'
              : 'border-transparent text-slate-500 hover:text-slate-800'
          }`}
        >
          <Sliders className="w-4 h-4" />
          <span>העדפות התראה</span>
        </button>
      </div>

      {/* S4-T1: NOTIFICATION CENTER */}
      {activeTab === 'center' && (
        <div className="space-y-4">
          {/* Filters: All vs Unread */}
          <div className="flex items-center gap-2">
            <button
              onClick={() => setFilterType('all')}
              className={`px-3 py-1.5 rounded-xl text-xs font-semibold transition-colors ${
                filterType === 'all'
                  ? 'bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900'
                  : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 hover:bg-slate-200'
              }`}
            >
              הכל ({notifications.length})
            </button>
            <button
              onClick={() => setFilterType('unread')}
              className={`px-3 py-1.5 rounded-xl text-xs font-semibold transition-colors ${
                filterType === 'unread'
                  ? 'bg-indigo-600 text-white'
                  : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 hover:bg-slate-200'
              }`}
            >
              לא נקראו ({notifications.filter((n) => !n.isRead).length})
            </button>
            <select
              data-testid="course-filter"
              aria-label="סינון לפי קורס"
              value={courseFilter}
              onChange={(e) => setCourseFilter(e.target.value)}
              className="ms-auto px-3 py-1.5 rounded-xl text-xs font-semibold border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900"
            >
              <option value="all">כל הקורסים</option>
              {Object.entries(courseNames).map(([id, name]) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
            </select>
          </div>

          {/* Notifications List */}
          {isLoadingNotifications ? (
            <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-12 text-center space-y-3">
              <Loader2 className="w-7 h-7 animate-spin text-indigo-600 mx-auto" />
              <p className="text-sm font-medium text-slate-600 dark:text-slate-300">
                טוען התראות מהשרת...
              </p>
            </div>
          ) : notificationsError ? (
            <div className="p-8 rounded-2xl bg-rose-50/70 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 text-center space-y-3">
              <AlertTriangle className="w-8 h-8 text-rose-600 mx-auto" />
              <div className="space-y-1">
                <h3 className="text-base font-bold text-rose-900 dark:text-rose-100">
                  שגיאה בטעינת ההתראות
                </h3>
                <p className="text-xs text-rose-700 dark:text-rose-300">{notificationsError}</p>
              </div>
              <button
                type="button"
                onClick={loadNotifications}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold transition-colors"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                <span>נסה שוב</span>
              </button>
            </div>
          ) : filteredNotifications.length === 0 ? (
            <EmptyState
              icon={Bell}
              title={filterType === 'unread' ? 'אין התראות שלא נקראו' : 'אין התראות במערכת'}
              description="התראות על ציונים, מטלות ומשוב יופיעו כאן בזמן אמת."
            />
          ) : (
            <div className="divide-y divide-slate-100 dark:divide-slate-800 bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden">
              {filteredNotifications.map((notif) => (
                <div
                  key={notif.id}
                  onClick={() => handleNotificationClick(notif)}
                  className={`p-4 sm:p-5 flex items-start gap-4 transition-colors cursor-pointer ${
                    !notif.isRead
                      ? 'bg-indigo-50/40 dark:bg-indigo-950/20 hover:bg-indigo-50/70'
                      : 'hover:bg-slate-50 dark:hover:bg-slate-800/40'
                  }`}
                >
                  {/* Icon */}
                  <div className="p-2.5 rounded-xl bg-slate-100 dark:bg-slate-800 shrink-0 mt-0.5">
                    {getNotificationIcon(notif.type)}
                  </div>

                  {/* Content */}
                  <div className="flex-1 min-w-0">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3
                        className={`text-sm break-words min-w-0 ${
                          !notif.isRead
                            ? 'font-bold text-slate-900 dark:text-white'
                            : 'font-semibold text-slate-700 dark:text-slate-300'
                        }`}
                      >
                        {notif.title}
                      </h3>
                      <div className="flex items-center gap-2 shrink-0">
                        <span className="text-[11px] text-slate-400 tabular-nums">
                          {formatNotificationDateTime(notif.createdAt)}
                        </span>
                        {/* Blue dot for unread status */}
                        {!notif.isRead && (
                          <span
                            className="w-2.5 h-2.5 rounded-full bg-indigo-600 shrink-0"
                            title="לא נקרא"
                          />
                        )}
                      </div>
                    </div>
                    <p className="text-xs text-slate-600 dark:text-slate-400 mt-1 leading-relaxed">
                      {formatEmbeddedIsoDates(notif.content)}
                    </p>

                    {/* Delivery channel badge */}
                    <div className="flex items-center gap-2 mt-2 text-[10px] text-slate-400">
                      {notif.channel === 'both' ? (
                        <span className="flex items-center gap-1">
                          <Mail className="w-3 h-3 text-slate-400" />
                          <span>נשלח גם בדוא״ל</span>
                          {notif.emailStatus === 'failed' && (
                            <span className="text-rose-500 font-bold">(נכשלה שליחה במייל)</span>
                          )}
                        </span>
                      ) : (
                        <span>התראה במערכת</span>
                      )}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* S4-T2: NOTIFICATION PREFERENCES TABLE */}
      {activeTab === 'preferences' && isLoadingPrefs && (
        <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-12 text-center space-y-3">
          <Loader2 className="w-7 h-7 animate-spin text-indigo-600 mx-auto" />
          <p className="text-sm font-medium text-slate-600 dark:text-slate-300">
            טוען העדפות התראה...
          </p>
        </div>
      )}

      {activeTab === 'preferences' && !isLoadingPrefs && prefsError && (
        <div className="p-8 rounded-2xl bg-rose-50/70 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 text-center space-y-3">
          <AlertTriangle className="w-8 h-8 text-rose-600 mx-auto" />
          <div className="space-y-1">
            <h3 className="text-base font-bold text-rose-900 dark:text-rose-100">
              שגיאה בטעינת העדפות ההתראה
            </h3>
            <p className="text-xs text-rose-700 dark:text-rose-300">{prefsError}</p>
          </div>
          <button
            type="button"
            onClick={loadPreferences}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold transition-colors"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>נסה שוב</span>
          </button>
        </div>
      )}

      {activeTab === 'preferences' && !isLoadingPrefs && !prefsError && (
        <form onSubmit={handleSavePreferences} className="space-y-6">
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-6 sm:p-8 shadow-sm space-y-4">
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white">
                הגדרת ערוצי קבלת התראות
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                בחר/י עבור כל סוג אירוע האם לקבל התראה באתר, בדוא״ל או בשניהם יחד.
              </p>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-start text-xs border-collapse">
                <thead>
                  <tr className="border-b border-slate-200 dark:border-slate-800 text-slate-400">
                    <th className="py-3 px-4 font-semibold text-start">סוג אירוע</th>
                    <th className="py-3 px-4 font-semibold text-center">התראה באתר (בפעמון)</th>
                    <th className="py-3 px-4 font-semibold text-center">הודעת דוא״ל</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {isStaff ? (
                    <tr>
                      <td className="py-3.5 px-4 font-bold text-slate-900 dark:text-white">
                        הגשה חדשה של סטודנט
                      </td>
                      <td className="py-3.5 px-4 text-center">
                        <input
                          type="checkbox"
                          data-testid="pref-submission"
                          checked={prefs.submissionInApp !== false}
                          onChange={(e) => setPrefs({ ...prefs, submissionInApp: e.target.checked })}
                          className="rounded text-indigo-600 focus:ring-indigo-500"
                        />
                      </td>
                      <td className="py-3.5 px-4 text-center text-slate-400">—</td>
                    </tr>
                  ) : (
                    <>
                  {/* Event 1: Grade published */}
                  <tr>
                    <td className="py-3.5 px-4 font-bold text-slate-900 dark:text-white">
                      ציון חדש במטלה
                    </td>
                    <td className="py-3.5 px-4 text-center">
                      <input
                        type="checkbox"
                        checked={prefs.gradeInApp}
                        onChange={(e) => setPrefs({ ...prefs, gradeInApp: e.target.checked })}
                        className="rounded text-indigo-600 focus:ring-indigo-500"
                      />
                    </td>
                    <td className="py-3.5 px-4 text-center">
                      <input
                        type="checkbox"
                        checked={prefs.gradeEmail}
                        onChange={(e) => setPrefs({ ...prefs, gradeEmail: e.target.checked })}
                        className="rounded text-indigo-600 focus:ring-indigo-500"
                      />
                    </td>
                  </tr>

                  {/* Event 2: AI feedback */}
                  <tr>
                    <td className="py-3.5 px-4 font-bold text-slate-900 dark:text-white">
                      משוב AI והמלצות למידה
                    </td>
                    <td className="py-3.5 px-4 text-center">
                      <input
                        type="checkbox"
                        checked={prefs.aiFeedbackInApp}
                        onChange={(e) => setPrefs({ ...prefs, aiFeedbackInApp: e.target.checked })}
                        className="rounded text-indigo-600 focus:ring-indigo-500"
                      />
                    </td>
                    <td className="py-3.5 px-4 text-center">
                      <input
                        type="checkbox"
                        checked={prefs.aiFeedbackEmail}
                        onChange={(e) => setPrefs({ ...prefs, aiFeedbackEmail: e.target.checked })}
                        className="rounded text-indigo-600 focus:ring-indigo-500"
                      />
                    </td>
                  </tr>

                  {/* Event 3: New Assignment */}
                  <tr>
                    <td className="py-3.5 px-4 font-bold text-slate-900 dark:text-white">
                      פרסום מטלה חדשה
                    </td>
                    <td className="py-3.5 px-4 text-center">
                      <input
                        type="checkbox"
                        checked={prefs.newAssignmentInApp}
                        onChange={(e) =>
                          setPrefs({ ...prefs, newAssignmentInApp: e.target.checked })
                        }
                        className="rounded text-indigo-600 focus:ring-indigo-500"
                      />
                    </td>
                    <td className="py-3.5 px-4 text-center">
                      <input
                        type="checkbox"
                        checked={prefs.newAssignmentEmail}
                        onChange={(e) =>
                          setPrefs({ ...prefs, newAssignmentEmail: e.target.checked })
                        }
                        className="rounded text-indigo-600 focus:ring-indigo-500"
                      />
                    </td>
                  </tr>

                  {/* Event 4: Submission reminder */}
                  <tr>
                    <td className="py-3.5 px-4 font-bold text-slate-900 dark:text-white">
                      תזכורת לקראת מועד הגשה
                    </td>
                    <td className="py-3.5 px-4 text-center">
                      <input
                        type="checkbox"
                        checked={prefs.reminderInApp}
                        onChange={(e) => setPrefs({ ...prefs, reminderInApp: e.target.checked })}
                        className="rounded text-indigo-600 focus:ring-indigo-500"
                      />
                    </td>
                    <td className="py-3.5 px-4 text-center">
                      <input
                        type="checkbox"
                        checked={prefs.reminderEmail}
                        onChange={(e) => setPrefs({ ...prefs, reminderEmail: e.target.checked })}
                        className="rounded text-indigo-600 focus:ring-indigo-500"
                      />
                    </td>
                  </tr>

                  {/* Event 5: Lecturer message / At-risk encouragement */}
                  <tr>
                    <td className="py-3.5 px-4 font-bold text-slate-900 dark:text-white">
                      הודעת מרצה / התראת עידוד אקדמית
                    </td>
                    <td className="py-3.5 px-4 text-center">
                      <input
                        type="checkbox"
                        checked={prefs.lecturerMessageInApp}
                        onChange={(e) =>
                          setPrefs({ ...prefs, lecturerMessageInApp: e.target.checked })
                        }
                        className="rounded text-indigo-600 focus:ring-indigo-500"
                      />
                    </td>
                    <td className="py-3.5 px-4 text-center">
                      <input
                        type="checkbox"
                        checked={prefs.lecturerMessageEmail}
                        onChange={(e) =>
                          setPrefs({ ...prefs, lecturerMessageEmail: e.target.checked })
                        }
                        className="rounded text-indigo-600 focus:ring-indigo-500"
                      />
                    </td>
                  </tr>
                    </>
                  )}
                </tbody>
              </table>
            </div>

            <div className="pt-4 border-t border-slate-100 dark:border-slate-800 flex justify-end">
              <button
                type="submit"
                disabled={isSavingPrefs}
                className="px-6 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 text-white text-xs font-bold transition-colors shadow-sm flex items-center gap-1.5"
              >
                <CheckCircle2 className="w-4 h-4" />
                <span>{isSavingPrefs ? 'שומר...' : 'שמירת העדפות'}</span>
              </button>
            </div>
          </div>
        </form>
      )}
    </div>
  );
};