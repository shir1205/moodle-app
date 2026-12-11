/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 *
 * CourseService for CampuScope
 * Fetches real user courses from backend API and provides material file validation.
 */

import { Course } from '../types';
import { FILE_UPLOAD_LIMITS, THEME_COLORS } from '../config/constants';
import { fetchMyCourses, RealCourse } from './coursesApi';

function mapRealCourseToCourse(raw: RealCourse): Course {
  return {
    id: raw.id,
    code: raw.code,
    title: raw.title,
    description: raw.description || '',
    lecturerId: raw.lecturer_id,
    lecturerName: raw.lecturer_id,
    accentColor: THEME_COLORS.PRIMARY,
    coverImage:
      'https://images.unsplash.com/photo-1516321318423-f06f85e504b3?auto=format&fit=crop&w=1200&q=80',
    fallbackGradient: 'linear-gradient(135deg, #1E1B4B 0%, #4338CA 100%)',
    semester: raw.semester,
    department: raw.department || '',
    enrolledStudentIds: [],
    units: [],
    createdAt: new Date().toISOString(),
  };
}

export class CourseService {
  static async getCourses(signal?: AbortSignal): Promise<Course[]> {
    const courses = await fetchMyCourses(signal);
    return courses.map(mapRealCourseToCourse);
  }

  static async getCourseById(id: string, signal?: AbortSignal): Promise<Course | undefined> {
    const courses = await this.getCourses(signal);
    return courses.find((c) => c.id === id);
  }

  static async getCoursesForUser(
    _userId?: string,
    _role?: string,
    _assignedCourseIds: string[] = [],
    signal?: AbortSignal
  ): Promise<Course[]> {
    return this.getCourses(signal);
  }

  static validateMaterialFile(
    file: File
  ): { isValid: boolean; error?: string; fileType?: 'pdf' | 'docx' | 'pptx' } {
    const ext = '.' + file.name.split('.').pop()?.toLowerCase();
    if (!FILE_UPLOAD_LIMITS.ALLOWED_MATERIAL_EXTENSIONS.includes(ext as any)) {
      return {
        isValid: false,
        error: `סוג קובץ לא נתמך (${ext}). ניתן להעלות קבצים בפורמט PDF, DOCX, או PPTX בלבד.`,
      };
    }

    if (file.size > FILE_UPLOAD_LIMITS.MAX_FILE_SIZE_BYTES) {
      return {
        isValid: false,
        error: `גודל הקובץ חורג מהמגבלה של ${FILE_UPLOAD_LIMITS.MAX_FILE_SIZE_MB}MB.`,
      };
    }

    let fileType: 'pdf' | 'docx' | 'pptx' = 'pdf';
    if (ext === '.docx') fileType = 'docx';
    else if (ext === '.pptx') fileType = 'pptx';

    return { isValid: true, fileType };
  }
}