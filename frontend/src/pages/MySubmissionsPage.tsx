/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import {
  downloadSubmission,
  fetchMySubmissions,
  type MySubmission,
} from '../services/coursesApi';

type LoadResult = {
  studentId: string;
  rows: MySubmission[] | null;
};

export const MySubmissionsPage: React.FC = () => {
  const { currentUser } = useAuth();
  const { showToast } = useToast();
  const studentId = currentUser?.id;
  const [result, setResult] = useState<LoadResult | null>(null);
  const [courseFilter, setCourseFilter] = useState('all');

  useEffect(() => {
    if (!studentId) return;
    const controller = new AbortController();

    // קריאה אחת: השרת מחזיר גם שם מטלה, קורס וציון
    fetchMySubmissions(controller.signal)
      .then((rows) => setResult({ studentId, rows }))
      .catch(() => {
        if (!controller.signal.aborted) setResult({ studentId, rows: null });
      });

    return () => controller.abort();
  }, [studentId]);

  if (!studentId) return <p>יש להתחבר כדי לצפות בהגשות.</p>;
  if (result?.studentId !== studentId) return <p role="status">טוען הגשות…</p>;
  if (result.rows === null) return <p>לא ניתן לטעון את רשימת ההגשות.</p>;

  const courses = new Map<string, string>();
  result.rows.forEach((r) => {
    if (r.course_id) courses.set(r.course_id, r.course_title || r.course_code || r.course_id);
  });
  const rows = result.rows.filter((r) => courseFilter === 'all' || r.course_id === courseFilter);

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <h1 className="text-2xl font-extrabold">ההגשות שלי</h1>

      {result.rows.length === 0 ? (
        <p>עדיין אין הגשות. <Link to="/courses">מעבר לקורסים שלי</Link></p>
      ) : (
        <>
          <label className="flex items-center gap-2 text-sm font-semibold">
            סינון לפי קורס
            <select
              id="submissions-course-filter"
              value={courseFilter}
              onChange={(e) => setCourseFilter(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-3 py-2 dark:border-slate-800 dark:bg-slate-900"
            >
              <option value="all">כל הקורסים</option>
              {[...courses].map(([id, title]) => (
                <option key={id} value={id}>{title}</option>
              ))}
            </select>
          </label>

          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
            <table className="w-full text-start text-sm">
              <thead className="border-b border-slate-200 text-slate-500 dark:border-slate-800">
                <tr>
                  <th className="p-3 text-start">קורס</th>
                  <th className="p-3 text-start">מטלה</th>
                  <th className="p-3 text-start">קובץ שהוגש</th>
                  <th className="p-3 text-start">מועד הגשה</th>
                  <th className="p-3 text-start">ציון</th>
                  <th className="p-3 text-start">משוב מרצה</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {rows.map((row) => (
                  <tr key={row.id}>
                    <td className="p-3">{row.course_title || '—'}</td>
                    <td className="p-3 font-semibold">
                      {row.course_id && row.assignment_id ? (
                        <Link
                          className="text-indigo-600 underline"
                          to={`/courses/${row.course_id}/assignments/${row.assignment_id}`}
                        >
                          {row.assignment_title || 'מטלה'}
                        </Link>
                      ) : (
                        row.assignment_title || 'מטלה'
                      )}
                    </td>
                    <td className="p-3">
                      <button
                        type="button"
                        className="underline"
                        onClick={() =>
                          downloadSubmission(row.id).catch((err) =>
                            showToast(err?.message || 'ההורדה נכשלה', 'error')
                          )
                        }
                      >
                        {row.file_name}
                      </button>
                    </td>
                    <td className="p-3">
                      {row.submitted_at ? new Date(row.submitted_at).toLocaleString('he-IL') : '—'}
                    </td>
                    <td className="p-3">{row.grade ?? 'טרם פורסם ציון'}</td>
                    <td className="p-3">{row.feedback || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
};