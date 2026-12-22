import React, { useCallback, useEffect, useState } from 'react';
import { authFetch, extractApiErrorMessage } from '../services/apiClient';
import { useToast } from '../context/ToastContext';

interface Status {
  provider: 'resend' | 'smtp' | 'none';
  sent: number;
  failed: number;
  notifications_today: number | null;
}

const card =
  'p-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm';

export const EmailStatusPanel: React.FC = () => {
  const { showToast } = useToast();
  const [status, setStatus] = useState<Status | null>(null);
  const [ms, setMs] = useState<number | null>(null);
  const [sending, setSending] = useState(false);

  const load = useCallback(async () => {
    const start = performance.now();
    try {
      const res = await authFetch('/admin/email-status');
      if (!res.ok) throw new Error();
      setStatus(await res.json());
      setMs(Math.round(performance.now() - start));
    } catch {
      setStatus(null);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const sendTest = async () => {
    setSending(true);
    try {
      const res = await authFetch('/admin/email-test', { method: 'POST' });
      if (!res.ok) throw new Error(await extractApiErrorMessage(res, 'שליחת מייל הבדיקה נכשלה'));
      showToast('מייל בדיקה נשלח לכתובת שלך', 'success');
    } catch (err: any) {
      showToast(err?.message || 'שליחת מייל הבדיקה נכשלה', 'error');
    } finally {
      setSending(false);
      void load();
    }
  };

  const total = status ? status.sent + status.failed : 0;
  const cards: [string, string][] = [
    ['התראות שנשלחו היום', String(status?.notifications_today ?? 'לא זמין')],
    ['שיעור הצלחת מיילים', total ? `${Math.round((status!.sent / total) * 100)}%` : 'טרם נשלחו'],
    ['זמן תגובת השרת', ms !== null ? `${ms}ms` : 'לא זמין'],
    [
      'סטטוס שירות הדואר',
      !status ? 'לא זמין' : status.provider === 'none' ? 'לא מוגדר' : `מוגדר (${status.provider})`,
    ],
  ];

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
        {cards.map(([label, value]) => (
          <div key={label} className={card}>
            <div className="text-xs text-slate-500 font-semibold mb-1">{label}</div>
            <div className="text-xl font-black text-indigo-600 dark:text-indigo-400 tabular-nums">{value}</div>
          </div>
        ))}
      </div>
      <button
        type="button"
        onClick={sendTest}
        disabled={sending || !status || status.provider === 'none'}
        className="px-4 py-2 rounded-xl bg-indigo-600 text-white text-xs font-bold disabled:opacity-50"
      >
        {sending ? 'שולח...' : 'שלח מייל בדיקה'}
      </button>
    </div>
  );
};
