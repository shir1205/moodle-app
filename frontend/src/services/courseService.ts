/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 *
 * CourseService for CampuScope
 * Keeps synchronous local methods for legacy screens while exposing async API methods.
 */

import { Course, LearningUnit } from '../types';
import { StorageService } from './storage';
import { SEED_COURSES } from '../data/seedData';
import { FILE_UPLOAD_LIMITS, ROLES, THEME_COLORS } from '../config/constants';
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
  private static init(): void {
    if (!localStorage.getItem(StorageService.keys.COURSES)) {
      StorageService.set(StorageService.keys.COURSES, SEED_COURSES);
    }
  }

  // --- Async API methods (used by CoursesPage & real backend screens) ---

  static async fetchMyCoursesFromApi(signal?: AbortSignal): Promise<Course[]> {
    const courses = await fetchMyCourses(signal);
    return courses.map(mapRealCourseToCourse);
  }

  static async fetchCourseByIdFromApi(
    id: string,
    signal?: AbortSignal
  ): Promise<Course | undefined> {
    const courses = await this.fetchMyCoursesFromApi(signal);
    return courses.find((c) => c.id === id);
  }

  // --- Synchronous methods (preserved for all existing screens) ---

  static getCourses(): Course[] {
    this.init();
    return StorageService.get<Course[]>(StorageService.keys.COURSES, SEED_COURSES);
  }

  static getCourseById(id: string): Course | undefined {
    this.init();
    const all = this.getCourses();
    return all.find((c) => c.id === id);
  }

  static getCoursesForUser(
    userId: string,
    role: string,
    assignedCourseIds: string[] = []
  ): Course[] {
    const all = this.getCourses();
    if (role === ROLES.ADMIN) return all;
    if (role === ROLES.LECTURER) {
      return all.filter((c) => c.lecturerId === userId);
    }
    if (role === ROLES.TA) {
      if (assignedCourseIds.length > 0) {
        return all.filter((c) => assignedCourseIds.includes(c.id));
      }
      return all;
    }
    return all.filter((c) => c.enrolledStudentIds.includes(userId));
  }

  static createCourse(params: {
    code: string;
    title: string;
    description: string;
    lecturerId: string;
    lecturerName: string;
    semester: string;
    department: string;
    accentColor?: string;
  }): Course {
    this.init();
    const all = this.getCourses();

    const newCourse: Course = {
      id: `course-${Date.now()}`,
      code: params.code.trim().toUpperCase(),
      title: params.title.trim(),
      description: params.description.trim(),
      lecturerId: params.lecturerId,
      lecturerName: params.lecturerName,
      accentColor: params.accentColor || THEME_COLORS.PRIMARY,
      coverImage:
        'https://images.unsplash.com/photo-1516321318423-f06f85e504b3?auto=format&fit=crop&w=1200&q=80',
      fallbackGradient: 'linear-gradient(135deg, #1E1B4B 0%, #4338CA 100%)',
      semester: params.semester,
      department: params.department,
      enrolledStudentIds: ['usr-student-1'],
      units: [],
      createdAt: new Date().toISOString(),
    };

    all.push(newCourse);
    StorageService.set(StorageService.keys.COURSES, all);
    return newCourse;
  }

  static addLearningUnit(
    courseId: string,
    params: { title: string; description?: string; weekNumber?: number; [key: string]: any }
  ): LearningUnit | undefined {
    this.init();
    const all = this.getCourses();
    const index = all.findIndex((c) => c.id === courseId);
    if (index === -1) return undefined;

    const newUnit: any = {
      id: `unit-${Date.now()}`,
      courseId,
      title: params.title.trim(),
      description: (params.description || '').trim(),
      weekNumber: params.weekNumber ?? all[index].units.length + 1,
      materials: [],
    };

    all[index].units.push(newUnit);
    StorageService.set(StorageService.keys.COURSES, all);
    return newUnit;
  }

  static async uploadMaterial(
    courseId: string,
    unitId: string,
    fileOrParams: any,
    titleOrProgress?: any,
    onProgress?: (progress: number) => void
  ): Promise<any> {
    this.init();
    const all = this.getCourses();
    const cIdx = all.findIndex((c) => c.id === courseId);
    if (cIdx === -1) return undefined;

    const uIdx = all[cIdx].units.findIndex((u) => u.id === unitId);
    if (uIdx === -1) return undefined;

    const progressCb =
      typeof titleOrProgress === 'function' ? titleOrProgress : onProgress;
    if (progressCb) {
      progressCb(50);
      progressCb(100);
    }

    const isFile = typeof File !== 'undefined' && fileOrParams instanceof File;
    const fileName = isFile ? fileOrParams.name : fileOrParams?.fileName || 'material.pdf';
    const title =
      typeof titleOrProgress === 'string'
        ? titleOrProgress
        : fileOrParams?.title || fileName;

    const newMat: any = {
      id: `mat-${Date.now()}`,
      unitId,
      title,
      fileName,
      fileType: fileName.split('.').pop()?.toLowerCase() || 'pdf',
      fileUrl: '#',
      uploadedAt: new Date().toISOString(),
      ...(typeof fileOrParams === 'object' && !isFile ? fileOrParams : {}),
    };

    all[cIdx].units[uIdx].materials.push(newMat);
    StorageService.set(StorageService.keys.COURSES, all);
    return newMat;
  }

  static editMaterial(
    courseId: string,
    unitId: string,
    materialId: string,
    updates: Record<string, any>
  ): boolean {
    this.init();
    const all = this.getCourses();
    const cIdx = all.findIndex((c) => c.id === courseId);
    if (cIdx === -1) return false;

    const uIdx = all[cIdx].units.findIndex((u) => u.id === unitId);
    if (uIdx === -1) return false;

    const mIdx = all[cIdx].units[uIdx].materials.findIndex((m: any) => m.id === materialId);
    if (mIdx === -1) return false;

    all[cIdx].units[uIdx].materials[mIdx] = {
      ...all[cIdx].units[uIdx].materials[mIdx],
      ...updates,
    };
    StorageService.set(StorageService.keys.COURSES, all);
    return true;
  }

  static deleteMaterial(
    courseId: string,
    unitId: string,
    materialId: string
  ): boolean {
    this.init();
    const all = this.getCourses();
    const cIdx = all.findIndex((c) => c.id === courseId);
    if (cIdx === -1) return false;

    const uIdx = all[cIdx].units.findIndex((u) => u.id === unitId);
    if (uIdx === -1) return false;

    all[cIdx].units[uIdx].materials = all[cIdx].units[uIdx].materials.filter(
      (m: any) => m.id !== materialId
    );
    StorageService.set(StorageService.keys.COURSES, all);
    return true;
  }

  static addMaterial(
    courseId: string,
    unitId: string,
    material: any
  ): { success: boolean; material?: any; error?: string } {
    this.init();
    const all = this.getCourses();
    const cIdx = all.findIndex((c) => c.id === courseId);
    if (cIdx === -1) return { success: false, error: 'הקורס לא נמצא' };

    const uIdx = all[cIdx].units.findIndex((u) => u.id === unitId);
    if (uIdx === -1) return { success: false, error: 'יחידת הלימוד לא נמצאה' };

    const newMat = {
      ...material,
      id: `mat-${Date.now()}`,
      unitId,
      uploadedAt: new Date().toISOString(),
    };

    all[cIdx].units[uIdx].materials.push(newMat);
    StorageService.set(StorageService.keys.COURSES, all);
    return { success: true, material: newMat };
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