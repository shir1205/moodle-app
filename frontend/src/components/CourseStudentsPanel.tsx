import React, { useCallback, useEffect, useState } from 'react';
import { useToast } from '../context/ToastContext';
import {
  CourseStudent,
  enrollStudentInCourse,
  fetchCourseStudents,
  unenrollStudentFromCourse,
} from '../services/coursesApi';
import { Trash2, UserPlus } from 'lucide-react';

interface Props {
  courseId: string;
  canManage: boolean;
  onChanged?: () => void;
}

/** רשימת הסטודנטים הרשומים לקורס (מ-Supabase) + הוספה/הסרה לפי אימייל. */
export const CourseStudentsPanel: React.FC<Props> = ({ courseId, canManage, onChanged }) => {
  const { showToast } = useToast();
  const [students, setStudents] = useState<CourseStudent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [email, setEmail] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setStudents(await fetchCourseStudents(courseId));
      setError('');
    } catch (err: any) {
      setError(err?.message || 'לא ניתן לטעון את רשימת הסטודנטים.');
    } finally {
      setLoading(false);
    }
  }, [courseId]);

  useEffect(() => {
    setLoading(true);
    void load();
  }, [load]);

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email.trim() || busy) return;
    if (students.some((s) => s.email.toLowerCase() === email.trim().toLowerCase())) {
      showToast('הסטודנט כבר רשום לקורס הזה', 'info');
      setEmail('');
      return;
    }
    setBusy(true);
    try {
      await enrollStudentInCourse(courseId, undefined, email.trim());
      setEmail('');
      showToast('הסטודנט נוסף לקורס', 'success');
      await load();
      onChanged?.();
    } catch (err: any) {
      showToast(err?.message || 'הוספת הסטודנט נכשלה', 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleRemove = async (student: CourseStudent) => {
    if (busy || !window.confirm(`להסיר את ${student.full_name} מהקורס?`)) return;
    setBusy(true);
    try {
      await unenrollStudentFromCourse(courseId, student.id);
      showToast('הסטודנט הוסר מהקורס', 'info');
      await load();
      onChanged?.();
    } catch (err: any) {
      showToast(err?.message || 'הסרת הסטודנט נכשלה', 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      {canManage && (
        <form onSubmit={handleAdd} className="flex flex-wrap items-center gap-2">
          <input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="אימייל הסטודנט להוספה לקורס"
            className="flex-1 min-w-[220px] px-3 py-2 text-sm rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900"
          />
          <button
            type="submit"
            disabled={busy}
            className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold flex items-center gap-1.5 disabled:opacity-50"
          >
            <UserPlus className="w-4 h-4" />
            <span>{busy ? 'מוסיף...' : 'הוסף סטודנט'}</span>
          </button>
        </form>
      )}

      {loading ? (
        <p className="text-sm text-slate-500">טוען סטודנטים...</p>
      ) : error ? (
        <p className="text-sm text-rose-600">{error}</p>
      ) : students.length === 0 ? (
        <p className="text-sm text-slate-500">אין סטודנטים רשומים לקורס זה עדיין.</p>
      ) : (
        <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900">
          <table className="w-full text-start text-sm">
            <thead className="border-b border-slate-200 dark:border-slate-800 text-slate-500 text-xs">
              <tr>
                <th className="p-3 text-start">שם</th>
                <th className="p-3 text-start">אימייל</th>
                {canManage && <th className="p-3 text-start">פעולות</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {students.map((s) => (
                <tr key={s.id}>
                  <td className="p-3 font-semibold">{s.full_name}</td>
                  <td className="p-3 text-slate-500" dir="ltr">{s.email}</td>
                  {canManage && (
                    <td className="p-3">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleRemove(s)}
                        className="p-1.5 text-slate-400 hover:text-rose-600"
                        aria-label="הסר סטודנט מהקורס"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};