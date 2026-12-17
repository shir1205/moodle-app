/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 *
 * NotificationService for CampuScope
 * Handles in-app notifications backed by FastAPI + Supabase (backend-core),
 * with localStorage cache/fallback, mock email dispatch with preference enforcement,
 * unread badges, and delivery analytics.
 */

import { Notification, NotificationPreference, NotificationType } from '../types';
import { StorageService } from './storage';
import { SEED_NOTIFICATIONS, SEED_PREFERENCES } from '../data/seedData';
import { NOTIFICATION_CONFIG } from '../config/constants';
import { authFetch, authFetchOrThrow, extractApiErrorMessage, getAuthToken } from './apiClient';

const SEED_NOTIFICATION_IDS = new Set(SEED_NOTIFICATIONS.map((n) => n.id));

const EMBEDDED_ISO_DATETIME_REGEX =
  /\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?\b/g;

/**
 * Format an ISO / timestamp string into clean numeric 'DD/MM/YYYY HH:MM' (Israel timezone).
 * Returns '—' safely when the value is missing or invalid.
 */
export function formatNotificationDateTime(raw?: string | null): string {
  const cleaned = (raw ?? '').trim();
  if (!cleaned) return '—';
  const date = new Date(cleaned);
  if (Number.isNaN(date.getTime())) return '—';

  try {
    const parts = new Intl.DateTimeFormat('en-GB', {
      timeZone: 'Asia/Jerusalem',
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    }).formatToParts(date);
    const lookup: Record<string, string> = {};
    for (const part of parts) {
      lookup[part.type] = part.value;
    }
    const hour = lookup.hour === '24' ? '00' : lookup.hour;
    if (lookup.day && lookup.month && lookup.year && hour && lookup.minute) {
      return `${lookup.day}/${lookup.month}/${lookup.year} ${hour}:${lookup.minute}`;
    }
  } catch {
    // Fallback to local clock components if timeZone is unsupported in environment
  }

  const dd = String(date.getDate()).padStart(2, '0');
  const mm = String(date.getMonth() + 1).padStart(2, '0');
  const yyyy = date.getFullYear();
  const hh = String(date.getHours()).padStart(2, '0');
  const min = String(date.getMinutes()).padStart(2, '0');
  return `${dd}/${mm}/${yyyy} ${hh}:${min}`;
}

/**
 * Replace raw ISO-8601 timestamps embedded inside legacy notification texts
 * (e.g. '2026-12-25T21:59:00+00:00') with 'DD/MM/YYYY HH:MM'.
 */
export function formatEmbeddedIsoDates(text?: string | null): string {
  if (!text) return '';
  return text.replace(EMBEDDED_ISO_DATETIME_REGEX, (match) => {
    const formatted = formatNotificationDateTime(match);
    return formatted === '—' ? match : formatted;
  });
}

function inferBackendNotificationType(row: BackendNotification): NotificationType {
  const title = (row.title || '').trim();
  const message = (row.message || '').trim();
  if (title.includes('מטלה חדשה') || message.includes('פורסמה מטלה חדשה')) {
    return 'assignment';
  }
  if (title.includes('ציון')) {
    return 'grade';
  }
  if (title.includes('משוב AI')) {
    return 'ai_feedback';
  }
  if (title.includes('תזכורת')) {
    return 'reminder';
  }
  return 'lecturer_message';
}

interface BackendNotification {
  id: number | string;
  user_id: string;
  title: string;
  message: string;
  is_read: boolean;
  link?: string | null;
  created_at: string;
}

interface BackendNotificationPreference {
  user_id: string;
  grade_in_app: boolean;
  grade_email: boolean;
  ai_feedback_in_app: boolean;
  ai_feedback_email: boolean;
  new_assignment_in_app: boolean;
  new_assignment_email: boolean;
  reminder_in_app: boolean;
  reminder_email: boolean;
  lecturer_message_in_app: boolean;
  lecturer_message_email: boolean;
}

export class NotificationService {
  private static init(): void {
    if (!localStorage.getItem(StorageService.keys.NOTIFICATIONS)) {
      StorageService.set(StorageService.keys.NOTIFICATIONS, SEED_NOTIFICATIONS);
    }
    if (!localStorage.getItem(StorageService.keys.PREFERENCES)) {
      StorageService.set(StorageService.keys.PREFERENCES, SEED_PREFERENCES);
    }
  }

  private static mapFromBackend(row: BackendNotification): Notification {
    return {
      id: String(row.id),
      userId: row.user_id,
      type: inferBackendNotificationType(row),
      title: row.title,
      content: formatEmbeddedIsoDates(row.message),
      link: row.link ?? undefined,
      isRead: Boolean(row.is_read),
      createdAt: row.created_at,
      channel: 'in_app',
    };
  }

  private static mapPreferencesFromBackend(
    row: BackendNotificationPreference
  ): NotificationPreference {
    return {
      userId: row.user_id,
      gradeInApp: Boolean(row.grade_in_app),
      gradeEmail: Boolean(row.grade_email),
      aiFeedbackInApp: Boolean(row.ai_feedback_in_app),
      aiFeedbackEmail: Boolean(row.ai_feedback_email),
      newAssignmentInApp: Boolean(row.new_assignment_in_app),
      newAssignmentEmail: Boolean(row.new_assignment_email),
      reminderInApp: Boolean(row.reminder_in_app),
      reminderEmail: Boolean(row.reminder_email),
      lecturerMessageInApp: Boolean(row.lecturer_message_in_app),
      lecturerMessageEmail: Boolean(row.lecturer_message_email),
    };
  }

  private static mapPreferencesToBackend(pref: NotificationPreference) {
    return {
      grade_in_app: pref.gradeInApp,
      grade_email: pref.gradeEmail,
      ai_feedback_in_app: pref.aiFeedbackInApp,
      ai_feedback_email: pref.aiFeedbackEmail,
      new_assignment_in_app: pref.newAssignmentInApp,
      new_assignment_email: pref.newAssignmentEmail,
      reminder_in_app: pref.reminderInApp,
      reminder_email: pref.reminderEmail,
      lecturer_message_in_app: pref.lecturerMessageInApp,
      lecturer_message_email: pref.lecturerMessageEmail,
    };
  }

  /**
   * Fetch notifications for a user from backend-core (Supabase) and sync local cache.
   * Supports optional server-side is_read filtering.
   * When a JWT token is present, server/auth/network errors are thrown explicitly in Hebrew
   * instead of falling back silently to seedData.
   */
  static async fetchNotifications(userId: string, isRead?: boolean): Promise<Notification[]> {
    const filterLocal = (items: Notification[]) =>
      isRead === undefined ? items : items.filter((n) => n.isRead === isRead);

    if (!getAuthToken()) {
      this.init();
      return filterLocal(this.getNotifications(userId));
    }

    const endpoint =
      isRead === undefined ? '/notifications/' : `/notifications/?is_read=${isRead}`;
    const response = await authFetchOrThrow(
      endpoint,
      { method: 'GET' },
      'לא ניתן לטעון את ההתראות מהשרת כרגע — בדוק שהשרת פעיל ונסה שוב'
    );

    if (!response.ok) {
      throw new Error(
        await extractApiErrorMessage(response, 'שגיאה בטעינת ההתראות מהשרת', {
          unauthorized: 'פג תוקף ההתחברות — יש להתחבר מחדש כדי לצפות בהתראות',
          forbidden: 'אין לך הרשאה לצפות בהתראות אלו',
        })
      );
    }

    const rows: unknown = await response.json();
    if (!Array.isArray(rows)) {
      throw new Error('התקבלה תגובה לא תקינה משרת ההתראות');
    }

    const mapped = (rows as BackendNotification[]).map((row) => this.mapFromBackend(row));

    const all = StorageService.get<Notification[]>(StorageService.keys.NOTIFICATIONS, []);
    const localOnly = all.filter(
      (n) =>
        n.userId === userId &&
        !SEED_NOTIFICATION_IDS.has(n.id) &&
        !/^\d+$/.test(n.id) &&
        (isRead === undefined || n.isRead === isRead)
    );
    const mergedForUser = [...mapped, ...localOnly].sort(
      (a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime()
    );

    // Update full localStorage cache only when fetching unfiltered notifications
    if (isRead === undefined) {
      const otherUsers = all.filter((n) => n.userId !== userId && !SEED_NOTIFICATION_IDS.has(n.id));
      StorageService.set(StorageService.keys.NOTIFICATIONS, [...mergedForUser, ...otherUsers]);
    }

    return mergedForUser;
  }

  static getNotifications(userId: string): Notification[] {
    if (!getAuthToken()) {
      this.init();
    }
    const all = StorageService.get<Notification[]>(StorageService.keys.NOTIFICATIONS, []);
    return all
      .filter((n) => n.userId === userId && (!getAuthToken() || !SEED_NOTIFICATION_IDS.has(n.id)))
      .sort((a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime());
  }

  static getUnreadCount(userId: string): number {
    if (!getAuthToken()) {
      this.init();
    }
    const all = StorageService.get<Notification[]>(StorageService.keys.NOTIFICATIONS, []);
    return all.filter(
      (n) => n.userId === userId && !n.isRead && (!getAuthToken() || !SEED_NOTIFICATION_IDS.has(n.id))
    ).length;
  }

  static async markAsRead(notificationId: string): Promise<void> {
    if (getAuthToken() && /^\d+$/.test(notificationId)) {
      const response = await authFetchOrThrow(
        `/notifications/${notificationId}/read`,
        { method: 'PATCH' },
        'לא ניתן לעדכן את סטטוס ההתראה מול השרת כרגע'
      );
      if (!response.ok) {
        throw new Error(
          await extractApiErrorMessage(response, 'שגיאה בסימון ההתראה כנקראה', {
            unauthorized: 'פג תוקף ההתחברות — יש להתחבר מחדש כדי לעדכן התראה',
            forbidden: 'אין לך הרשאה לעדכן התראה זו',
          })
        );
      }
    } else if (!getAuthToken()) {
      this.init();
    }

    const all = StorageService.get<Notification[]>(StorageService.keys.NOTIFICATIONS, []);
    const updated = all.map((n) => (n.id === notificationId ? { ...n, isRead: true } : n));
    StorageService.set(StorageService.keys.NOTIFICATIONS, updated);
  }

  static async markAllAsRead(userId: string): Promise<void> {
    if (getAuthToken()) {
      const response = await authFetchOrThrow(
        '/notifications/read-all',
        { method: 'PATCH' },
        'לא ניתן לסמן את כל ההתראות כנקראו מול השרת כרגע'
      );
      if (!response.ok) {
        throw new Error(
          await extractApiErrorMessage(response, 'שגיאה בסימון כל ההתראות כנקראו', {
            unauthorized: 'פג תוקף ההתחברות — יש להתחבר מחדש כדי לעדכן התראות',
            forbidden: 'אין לך הרשאה לעדכן התראות אלו',
          })
        );
      }
    } else {
      this.init();
    }

    const all = StorageService.get<Notification[]>(StorageService.keys.NOTIFICATIONS, []);
    const updated = all.map((n) => (n.userId === userId ? { ...n, isRead: true } : n));
    StorageService.set(StorageService.keys.NOTIFICATIONS, updated);
  }

  static getPreferences(userId: string): NotificationPreference {
    this.init();
    const prefs = StorageService.get<NotificationPreference[]>(StorageService.keys.PREFERENCES, []);
    const userPref = prefs.find((p) => p.userId === userId);
    if (userPref) return userPref;

    // Default preferences
    const defaultPref: NotificationPreference = {
      userId,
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
    };
    prefs.push(defaultPref);
    StorageService.set(StorageService.keys.PREFERENCES, prefs);
    return defaultPref;
  }

  static updatePreferences(newPref: NotificationPreference): void {
    this.init();
    const prefs = StorageService.get<NotificationPreference[]>(StorageService.keys.PREFERENCES, []);
    const index = prefs.findIndex((p) => p.userId === newPref.userId);
    if (index >= 0) {
      prefs[index] = newPref;
    } else {
      prefs.push(newPref);
    }
    StorageService.set(StorageService.keys.PREFERENCES, prefs);
  }

  /**
   * Fetch notification preferences from backend-core (Supabase) and sync local cache.
   * When a JWT token is present, throws explicit Hebrew errors on 401/403/500/network failures.
   */
  static async fetchPreferences(userId: string): Promise<NotificationPreference> {
    if (!getAuthToken()) {
      this.init();
      return this.getPreferences(userId);
    }

    const response = await authFetchOrThrow(
      '/notifications/preferences',
      { method: 'GET' },
      'לא ניתן לטעון את העדפות ההתראה מהשרת כרגע'
    );
    if (!response.ok) {
      throw new Error(
        await extractApiErrorMessage(response, 'שגיאה בטעינת העדפות ההתראה מהשרת', {
          unauthorized: 'פג תוקף ההתחברות — יש להתחבר מחדש כדי לצפות בהעדפות ההתראה',
          forbidden: 'אין לך הרשאה לצפות בהעדפות התראה אלו',
        })
      );
    }
    const row = (await response.json()) as BackendNotificationPreference;
    const mapped = this.mapPreferencesFromBackend(row);
    this.updatePreferences(mapped);
    return mapped;
  }

  /**
   * Save notification preferences to backend-core (Supabase) and sync local cache.
   */
  static async savePreferences(newPref: NotificationPreference): Promise<NotificationPreference> {
    if (!getAuthToken()) {
      this.init();
      this.updatePreferences(newPref);
      return newPref;
    }

    const response = await authFetchOrThrow(
      '/notifications/preferences',
      {
        method: 'PUT',
        body: JSON.stringify(this.mapPreferencesToBackend(newPref)),
      },
      'לא ניתן לשמור את העדפות ההתראה מול השרת כרגע'
    );

    if (!response.ok) {
      throw new Error(
        await extractApiErrorMessage(response, 'שגיאה בשמירת העדפות ההתראה', {
          unauthorized: 'פג תוקף ההתחברות — יש להתחבר מחדש כדי לשמור העדפות',
          forbidden: 'אין לך הרשאה לשמור העדפות התראה אלו',
        })
      );
    }

    const row = (await response.json()) as BackendNotificationPreference;
    const mapped = this.mapPreferencesFromBackend(row);
    this.updatePreferences(mapped);
    return mapped;
  }

  /**
   * Send an encouragement notification from a lecturer/admin to an at-risk student.
   * Awaits the backend response and throws an Error on failure (never fire-and-forget).
   */
  static async sendEncouragementNotification(params: {
    studentId: string;
    title: string;
    message: string;
    courseId?: string;
    link?: string;
  }): Promise<Notification> {
    if (!getAuthToken()) {
      throw new Error('יש להתחבר לחשבון מרצה מאומת כדי לשלוח הודעת עידוד');
    }

    const response = await authFetchOrThrow(
      '/notifications/encouragement',
      {
        method: 'POST',
        body: JSON.stringify({
          student_id: params.studentId,
          title: params.title,
          message: params.message,
          course_id: params.courseId ?? null,
          link: params.link ?? null,
        }),
      },
      'לא ניתן להתחבר לשרת לצורך שליחת הודעת העידוד'
    );

    if (!response.ok) {
      throw new Error(
        await extractApiErrorMessage(response, 'שגיאה בשליחת הודעת העידוד', {
          unauthorized: 'פג תוקף ההתחברות — יש להתחבר מחדש כדי לשלוח הודעת עידוד',
          forbidden: 'אין לך הרשאה לשלוח הודעת עידוד (מיועד למרצה או מנהל בלבד)',
        })
      );
    }

    const saved = (await response.json()) as BackendNotification;
    const mapped: Notification = {
      ...this.mapFromBackend(saved),
      type: 'at_risk',
    };

    const all = StorageService.get<Notification[]>(StorageService.keys.NOTIFICATIONS, []);
    all.unshift(mapped);
    StorageService.set(StorageService.keys.NOTIFICATIONS, all);

    return mapped;
  }

  static createNotification(params: {
    userId: string;
    type: NotificationType;
    title: string;
    content: string;
    link?: string;
  }): { notification: Notification; emailSent: boolean } {
    this.init();
    const prefs = this.getPreferences(params.userId);

    // Determine if email channel should be active for this event type
    let shouldSendEmail = false;
    switch (params.type) {
      case 'grade':
        shouldSendEmail = prefs.gradeEmail;
        break;
      case 'ai_feedback':
        shouldSendEmail = prefs.aiFeedbackEmail;
        break;
      case 'assignment':
        shouldSendEmail = prefs.newAssignmentEmail;
        break;
      case 'reminder':
        shouldSendEmail = prefs.reminderEmail;
        break;
      case 'lecturer_message':
      case 'at_risk':
        shouldSendEmail = prefs.lecturerMessageEmail;
        break;
    }

    // Simulate email delivery with high success rate
    const emailSuccess =
      Math.random() * 100 <= NOTIFICATION_CONFIG.SIMULATED_EMAIL_SUCCESS_RATE_PERCENT;

    const tempId = `notif-${Date.now()}-${Math.floor(Math.random() * 1000)}`;
    const newNotification: Notification = {
      id: tempId,
      userId: params.userId,
      type: params.type,
      title: params.title,
      content: params.content,
      link: params.link,
      isRead: false,
      createdAt: new Date().toISOString(),
      channel: shouldSendEmail ? 'both' : 'in_app',
      emailStatus: shouldSendEmail ? (emailSuccess ? 'delivered' : 'failed') : undefined,
    };

    const all = StorageService.get<Notification[]>(StorageService.keys.NOTIFICATIONS, []);
    all.unshift(newNotification);
    StorageService.set(StorageService.keys.NOTIFICATIONS, all);

    // Persist to Supabase in the background and reconcile the temporary ID to prevent duplicates
    if (getAuthToken()) {
      authFetch('/notifications/', {
        method: 'POST',
        body: JSON.stringify({
          user_id: params.userId,
          title: params.title,
          message: params.content,
          link: params.link ?? null,
        }),
      })
        .then((res) => (res.ok ? res.json() : null))
        .then((saved: BackendNotification | null) => {
          if (saved && saved.id !== undefined) {
            const current = StorageService.get<Notification[]>(StorageService.keys.NOTIFICATIONS, []);
            const reconciled = current.map((n) =>
              n.id === tempId ? { ...n, id: String(saved.id) } : n
            );
            StorageService.set(StorageService.keys.NOTIFICATIONS, reconciled);
          }
        })
        .catch((err) => console.warn('Failed to persist notification to backend:', err));
    }

    // If email sent, also record to mock inbox for testing
    if (shouldSendEmail) {
      const inbox = StorageService.get<
        Array<{ id: string; toUserId: string; subject: string; body: string; sentAt: string }>
      >(StorageService.keys.MOCK_INBOX, []);
      inbox.unshift({
        id: `email-${Date.now()}`,
        toUserId: params.userId,
        subject: params.title,
        body: params.content,
        sentAt: new Date().toISOString(),
      });
      StorageService.set(StorageService.keys.MOCK_INBOX, inbox);
    }

    return { notification: newNotification, emailSent: shouldSendEmail && emailSuccess };
  }

  static getDeliveryStats(): {
    todayTotal: number;
    todayEmail: number;
    todayInApp: number;
    emailSuccessRate: number | null;
  } {
    const all = this.getAllNotificationsLog();
    const today = new Date().toISOString().slice(0, 10);
    const todayNotifs = all.filter((n) => n.createdAt.startsWith(today));

    const total = todayNotifs.length;
    const emails = todayNotifs.filter((n) => n.channel === 'both' || n.emailStatus !== undefined);
    const delivered = emails.filter((n) => n.emailStatus === 'delivered');
    const successRate =
      emails.length > 0 ? Math.round((delivered.length / emails.length) * 100) : null;

    return {
      todayTotal: total,
      todayEmail: emails.length,
      todayInApp: total,
      emailSuccessRate: successRate,
    };
  }

  static getAllNotificationsLog(): Notification[] {
    const all = StorageService.get<Notification[]>(StorageService.keys.NOTIFICATIONS, []);
    return all
      .filter((n) => !SEED_NOTIFICATION_IDS.has(n.id))
      .sort((a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime());
  }
}