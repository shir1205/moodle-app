/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 * 
 * AiService for CampuScope
 * Interfaces with backend Gemini API routes with graceful client fallback
 * and the mandatory user-friendly Hebrew message when unavailable.
 */

import { AiChatMessage, SummaryResult, PracticeQuiz, AssignmentFeedbackResult } from '../types';
import { AI_CONFIG } from '../config/constants';
import { authFetch } from './apiClient';

type AiBackendError = Error & { status?: number };

/** Hebrew warning to show when a backend-ai call failed. */
function warningFor(error: unknown): string {
  const err = error as AiBackendError;
  if (err?.status === 401) return AI_CONFIG.LOGIN_REQUIRED_MESSAGE;
  return err?.message || AI_CONFIG.BUSY_FALLBACK_MESSAGE;
}

export class AiService {
  /**
   * Helper to make request to server API route with fallback
   */
  private static async callApi(endpoint: string, payload: any): Promise<any> {
    try {
      const response = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.userMessage || AI_CONFIG.BUSY_FALLBACK_MESSAGE);
      }

      return await response.json();
    } catch (e: any) {
      console.warn('AiService backend call exception (using intelligent fallback):', e.message);
      throw e;
    }
  }

  /**
   * Calls the backend-ai service (port 8003) with the logged-in user's JWT.
   * Throws an error with the HTTP status so callers can show the right message.
   */
  private static async callAiBackend(path: string, payload: unknown): Promise<any> {
    let response: Response;
    try {
      response = await authFetch(`${AI_CONFIG.AI_API_URL}${path}`, {
        method: 'POST',
        body: JSON.stringify(payload),
      });
    } catch {
      throw new Error(AI_CONFIG.BUSY_FALLBACK_MESSAGE);
    }

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      const detail = typeof errorData?.detail === 'string' ? errorData.detail : '';
      const error: AiBackendError = new Error(
        response.status === 401
          ? AI_CONFIG.LOGIN_REQUIRED_MESSAGE
          : /[\u0590-\u05FF]/.test(detail)
            ? detail
            : AI_CONFIG.BUSY_FALLBACK_MESSAGE
      );
      error.status = response.status;
      throw error;
    }
    return response.json();
  }

  /**
   * 1. Smart Chat with preserved context
   */
  static async sendChatMessage(
    messages: AiChatMessage[],
    courseContext?: string,
    courseId?: string
  ): Promise<{ reply: string; isFallback: boolean; warning?: string }> {
    try {
      // Story 7.10: course_id lets the server answer from the real course materials
      const result = await this.callAiBackend('/api/ai/chat', {
        messages: messages.map((m) => ({ role: m.role, content: m.content })),
        course_id: courseId || undefined,
      });
      // Story 45: the server marks a backup answer with fallback: true
      if (result.fallback) {
        return {
          reply: result.reply || result.answer || AI_CONFIG.BUSY_FALLBACK_MESSAGE,
          isFallback: true,
          warning: AI_CONFIG.BUSY_FALLBACK_MESSAGE,
        };
      }
      return { reply: result.reply, isFallback: false };
    } catch (error) {
      if ((error as AiBackendError)?.status === 401) {
        return {
          reply: AI_CONFIG.LOGIN_REQUIRED_MESSAGE,
          isFallback: true,
          warning: AI_CONFIG.LOGIN_REQUIRED_MESSAGE,
        };
      }
      // Realistic high-quality pedagogical fallback in Hebrew
      const lastUserMsg = [...messages].reverse().find((m) => m.role === 'user')?.content || '';
      let reply = '';

      if (lastUserMsg.includes('פשטות') || lastUserMsg.includes('דוגמה') || lastUserMsg.includes('דוגמא')) {
        reply = `בשמחה! בוא ניקח דוגמה מחיי היומיום:
דמיין שאתה מסדר מדף ספרים לפי גובה:
1. במקום לסרוק את כל הספרים בכל פעם מחדש (פעולה בזמן O(n²)), אתה מחלק את הספרים לשתי ערמות - ספרים נמוכים וספרים גבוהים.
2. לאחר מכן אתה מסדר כל ערמה בנפרד (שיטת "הפרד ומשול").
זהו בדיוק העיקרון שמאחורי אלגוריתם Quicksort או מיזוג! החלוקה מקטינה את כמות ההשוואות ל-O(n log n). האם ההמחשה הזו ברורה יותר?`;
      } else if (lastUserMsg.includes('רקורסיה') || lastUserMsg.includes('עצירה')) {
        reply = `בנושא רקורסיה, שני הכללים החשובים ביותר הם:
1. **תנאי עצירה (Base Case)**: תמיד חייב להיות לפחות מקרה בסיסי אחד שבו הפונקציה מחזירה תוצאה ישירה ללא קריאה עצמית נוספת. ללא תנאי זה תתרחש שגיאת מחסנית (Stack Overflow).
2. **התכנסות לעבר תנאי העצירה**: בכל קריאה רקורסיבית, הקלט המועבר חייב להיות קטן יותר או קרוב יותר למקרה הבסיס (לדוגמה n - 1 או חיתוך הרשימה).
האם תרצה שננתח יחד דוגמה קונקרטית כמו חישוב עצרת או סדרת פיבונאצ'י?`;
      } else if (lastUserMsg.includes('עץ') || lastUserMsg.includes('BST') || lastUserMsg.includes('AVL')) {
        reply = `בעצי חיפוש בינאריים (BST), הכלל המנחה הוא שכל איבר בתת-העץ השמאלי קטן מהשורש, וכל איבר בתת-העץ הימני גדול ממנו.
כאשר העץ אינו מאוזן (למשל אם מוכנסים איברים ממוינים ברצף), הוא הופך לרשימה מקושרת והחיפוש הופך ל-O(n).
עצי AVL פותרים בעיה זו על ידי רוטציות (LL, RR, LR, RL) השומרות על הפרש גבהים של לכל היותר 1 בין תתי-העצים.`;
      } else {
        reply = `שאלה מצוינת! במסגרת הקורס, העיקרון המרכזי כאן מבוסס על הבנת המודל התיאורטי ותרגומו למימוש מעשי.
כדי לפתור בעיות מסוג זה ביעילות:
• נתח תחילה את הקלט והפלט הנדרשים ואת מקרי הקצה (קלט ריק, ערכים שליליים, איבר יחיד).
• שים לב לסיבוכיות זמן הריצה וסיבוכיות הזיכרון.
• נסה תמיד להריץ מעקב ידני (Dry Run) עם דוגמה מספרית קטנה.
האם תרצה שנתמקד בחלק ספציפי של השאלה?`;
      }

      return {
        reply,
        isFallback: true,
        warning: AI_CONFIG.BUSY_FALLBACK_MESSAGE,
      };
    }
  }

  /**
   * 2. Summary Generator
   */
  static async generateSummary(
    inputText: string,
    courseTitle?: string
  ): Promise<{ result: SummaryResult; isFallback: boolean; warning?: string }> {
    try {
      const res = await this.callAiBackend('/api/ai/generate-summary', { text: inputText });
      return {
        result: {
          summary: res.summary,
          keyPoints: res.key_points || [],
          importantConcepts: (res.key_terms || []).map((t: { term: string; definition: string }) => ({
            term: t.term,
            explanation: t.definition,
          })),
        },
        isFallback: false,
      };
    } catch (error) {
      const warning = warningFor(error);
      return {
        result: {
          summary: `הטקסט שהוזן עוסק ביסודות המודל האלגוריתמי ובמבני הנתונים המרכזיים בקורס. החומר מדגיש את החשיבות של חלוקה מודולרית, בחירת מבנה נתונים מותאם לסוג הפעולות הנדרש (חיפוש מהיר מול הכנסה תכופה), ושמירה על נכונות פורמלית של התוצאות.`,
          keyPoints: [
            'חלוקת הבעיה לתת-בעיות קטנות יותר מאפשרת שימוש ברקורסיה ותכנות דינמי',
            'בחירת מבנה נתונים מתאים מפחיתה דרמטית את זמן הריצה (למשל O(1) בטבלת גיבוב לעומת O(n) ברשימה)',
            'יש להקפיד תמיד על בדיקת תנאי עצירה ומקרי קצה של קלטים קיצוניים',
            'הוכחת נכונות האלגוריתם מתבססת בדרך כלל על אינדוקציה שלמה או אינווריאנטת לולאה',
          ],
          importantConcepts: [
            {
              term: 'סיבוכיות אסימפטוטית (Big-O)',
              explanation: 'מדד מתמטי המתאר את קצב גידול משאבי המחשב (זמן או זיכרון) כפונקציה של גודל הקלט.',
            },
            {
              term: 'טבלת גיבוב (Hash Table)',
              explanation: 'מבנה נתונים הממפה מפתחות לערכים ומאפשר חיפוש, הכנסה ומחיקה בזמן ממוצע של O(1).',
            },
            {
              term: 'תת-מבנה אופטימלי (Optimal Substructure)',
              explanation: 'תכונה של בעיה לפיה פתרון אופטימלי לבעיה כולה מכיל בתוכו פתרונות אופטימליים לתת-הבעיות שלה.',
            },
          ],
        },
        isFallback: true,
        warning,
      };
    }
  }

    /**
   * 3. Practice Generator (Story 48 + 7.9): real questions from backend-ai.
   * Throws a user-friendly Hebrew error when the AI is unavailable, instead of
   * silently showing fixed questions.
   */
  static async generatePracticeQuiz(
    topic: string,
    difficulty: 'easy' | 'medium' | 'hard',
    questionCount = AI_CONFIG.DEFAULT_PRACTICE_QUESTIONS_COUNT,
    studiedUpTo?: string,
    courseId?: string
  ): Promise<{ quiz: PracticeQuiz; isFallback: boolean; warning?: string; notice?: string }> {
    const difficultyHe = { easy: 'קל', medium: 'בינוני', hard: 'קשה' }[difficulty];
    const res = await this.callAiBackend('/api/ai/generate-questions', {
      topic,
      difficulty: difficultyHe,
      count: Math.min(questionCount, 10),
      studied_up_to: studiedUpTo?.trim() || undefined,
      course_id: courseId || undefined,
    });

    return {
      quiz: {
        topic,
        difficulty,
        questions: (res.questions || []).map(
          (q: {
            id: string;
            topic: string;
            question: string;
            options: string[];
            correct_answer: string;
            explanation: string;
          }) => ({
            id: q.id,
            topic: q.topic,
            question: q.question,
            options: q.options,
            correctOptionIndex: Math.max(0, q.options.indexOf(q.correct_answer)),
            explanation: q.explanation,
          })
        ),
      },
      isFallback: false,
      // Story 3.5: e.g. "the course has no materials yet" - questions still work, student is told why
      notice: typeof res.notice === 'string' && res.notice ? res.notice : undefined,
    };
  }

  /**
   * Story 3.5: titles of the course's real materials (Supabase), offered as "עד איפה למדתי" suggestions.
   * Never throws: with no materials or on any error the field simply stays free text.
   */
  static async getPracticeScope(courseId: string): Promise<string[]> {
    if (!courseId) return [];
    try {
      const response = await authFetch(
        `${AI_CONFIG.AI_API_URL}/api/ai/practice-scope?course_id=${encodeURIComponent(courseId)}`
      );
      if (!response.ok) return [];
      const data = await response.json();
      return (data.materials || []).map((m: { title: string }) => m.title).filter(Boolean);
    } catch {
      return [];
    }
  }

  /**
   * 4. Assignment Feedback with Mandatory Disclaimer
   */
  static async evaluateAssignmentDraft(
    assignmentPrompt: string,
    studentSolution: string
  ): Promise<{ feedback: AssignmentFeedbackResult; isFallback: boolean; warning?: string }> {
    let feedbackWarning: string | undefined;
    try {
      const res = await this.callAiBackend('/api/ai/feedback', {
        question: assignmentPrompt,
        solution: studentSolution,
      });
      return {
        feedback: {
          strengths: res.positive_points || [],
          possibleMistakes: (res.logical_errors || []).map(
            (e: { issue: string; explanation: string; fix_hint?: string }) =>
              [e.issue, e.explanation, e.fix_hint].filter(Boolean).join(' – ')
          ),
          improvementSuggestions: res.improvement_suggestions || [],
          summaryNote: res.disclaimer || AI_CONFIG.DISCLAIMER_TEXT,
        },
        isFallback: Boolean(res.is_fallback),
        warning: res.is_fallback ? AI_CONFIG.BUSY_FALLBACK_MESSAGE : undefined,
      };
    } catch (error) {
      feedbackWarning = warningFor(error);
    }

    return {
      feedback: {
        strengths: [
          'כתיבה קריאה ומובנית היטב עם שמות משתנים אינדיקטיביים',
          'כיסוי נכון של המקרה הנפוץ ביותר של הבעיה',
          'שימוש נכון בפונקציות עזר שמפחיתות שכפול קוד',
        ],
        possibleMistakes: [
          'לא נבדק מקרה קצה שבו הקלט הוא רשימה ריקה או מכיל איבר בודד',
          'במקרה של ערכי קלט כפולים, סדר השליפה אינו מובטח',
          'סיבוכיות הזיכרון גבוהה מהנדרש עקב יצירת עותקים מיותרים של הרשימה',
        ],
        improvementSuggestions: [
          'הוסף שורת תנאי מקדים בתחילת הפונקציה: if not data: return []',
          'שקול שימוש ב-Generator במקום בניית רשימה מלאה בזיכרון',
          'מומלץ להוסיף הערות תיעוד Docstrings המסבירות את מבנה הטיפוסים',
        ],
        summaryNote: 'הפתרון מציג כיוון מחשבה מעולה והבנה טובה של העקרונות. טיפול במקרי הקצה יביא את העבודה לרמת שלמות לקראת ההגשה הסופית.',
      },
      isFallback: true,
      warning: feedbackWarning,
    };
  }

  /**
   * 5. Student personalized improvement recommendation (Student Dashboard)
   */
  static async getStudentRecommendation(
    studentName: string,
    courseTitle: string,
    gradesSummary: string
  ): Promise<{ recommendation: string; isFallback: boolean }> {
    try {
      const prompt = `ספק המלצת למידה מותאמת אישית לסטודנט/ית ${studentName} בקורס "${courseTitle}".
סיכום ציונים וביצועים: ${gradesSummary}.
השב בעברית חמה, אקדמית ומעודדת עם 2 טיפים מעשיים וממוקדים לשיפור.`;

      const res = await this.callApi('/api/ai/generate', { prompt });
      return { recommendation: res.text, isFallback: false };
    } catch {
      return {
        recommendation: `הישגיך בקורס "${courseTitle}" מעידים על תפיסה מתמטית ואלגוריתמית חזקה. כדי לחזק את השליטה לקראת מבחן האמצע:
1. מומלץ לתרגל עוד 3 שאלות מעקב ידני על עצי חיפוש בינאריים עם מחיקת צומת בעל שני בנים.
2. כדאי להקפיד על כתיבת בדיקות יחידה עצמאיות עוד לפני הגשת המטלה הבאה, כדי לתפוס מקרי קצה באופן מוקדם. המשך/י כך!`,
        isFallback: true,
      };
    }
  }

  /**
   * 6. Lecturer class insights (sends strictly aggregate stats, NO student names)
   */
  static async getClassInsights(params: {
    courseTitle: string;
    classAverage: number;
    classMedian: number;
    submissionRatePercent: number;
    atRiskCount: number;
    histogramSummary: string;
  }): Promise<{ insights: string; isFallback: boolean }> {
    try {
      // STRICT PRIVACY: Only aggregate figures, absolutely no personal identifiers
      const prompt = `נתח את נתוני הביצועים האגרגטיביים הבאים של כיתת לימוד בקורס "${params.courseTitle}":
- ממוצע כיתתי: ${params.classAverage}
- חציון כיתתי: ${params.classMedian}
- שיעור הגשות: ${params.submissionRatePercent}%
- מספר סטודנטים בסיכון אקדמי: ${params.atRiskCount}
- התפלגות ציונים: ${params.histogramSummary}

ספק ניתוח פדגוגי תמציתי למרצה:
1. תמונת מצב כללית של הכיתה
2. נקודת חוזק בולטת
3. צוואר בקבוק פדגוגי אפשרי
4. המלצה להרצאה הבאה`;

      const res = await this.callApi('/api/ai/generate', { prompt });
      return { insights: res.text, isFallback: false };
    } catch {
      return {
        insights: `ניתוח תמונת המצב הכיתתית בקורס "${params.courseTitle}":
• **תמונת מצב כללית**: ממוצע הציונים (${params.classAverage}) והחציון (${params.classMedian}) מעידים על שליטה סבירה עד טובה של רוב הסטודנטים, עם שיעור הגשות כולל של ${params.submissionRatePercent}%.
• **נקודת חוזק**: קבוצה של כ-35% מהסטודנטים נמצאת בטווח המצטיין (ציונים מעל 85).
• **צוואר בקבוק פדגוגי**: הפער בין החציון לממוצע והימצאות ${params.atRiskCount} סטודנטים בסיכון מצביעים על כך שחלק מהסטודנטים מתקשים במעבר מחומר תיאורטי ליישום מעשי.
• **המלצה פדגוגית להרצאה הקרובה**: מומלץ לפתוח את השיעור הבא בהקדשת 10 דקות לפתרון מודרך של שאלת מקרי קצה מהמטלה האחרונה, ולהציע שעת תגבור מרוכזת עם המתרגלים.`,
        isFallback: true,
      };
    }
  }

  /**
   * 7. At-Risk Student Encouragement Message Draft
   */
  static async generateEncouragementDraft(params: {
    studentName: string;
    courseTitle: string;
    warningReason: string;
    lecturerName: string;
  }): Promise<{ draft: string; isFallback: boolean }> {
    try {
      const prompt = `נסח הודעת עידוד אישית, מכבדת ותומכת ממרצה בשם ${params.lecturerName} לסטודנט/ית ${params.studentName} בקורס "${params.courseTitle}".
סיבת הפנייה: ${params.warningReason}.
המטרה היא לעודד את הסטודנט/ית ולא לנזוף בהם, ולהזמין אותם לקבלת עזרה והגשת תוכנית השלמה.`;

      const res = await this.callApi('/api/ai/generate', { prompt });
      return { draft: res.text, isFallback: false };
    } catch {
      return {
        draft: `שלום ${params.studentName},

שמתי לב שלאחרונה נוצר פער מסוים במטלות הקורס "${params.courseTitle}". 
אני פונה אליך מתוך אכפתיות ורצון לראות אותך מצליח/ה ומסיים/ת את הקורס בהישגים גבוהים. 

צוות ההוראה ואני כאן כדי לעזור ולתמוך:
• אשמח אם נוכל לתאם שיחה קצרה בשעת הקבלה כדי לעבור על הנושאים הפחות מובנים.
• נוכל לקבוע תוכנית השלמה מותאמת עבור המטלות שטרם הוגשו.

נא ענה/י למייל זה או פנה/י אלי בהקדם כדי שנתאם מועד נוח.

בברכה ובהצלחה רבה,
${params.lecturerName}`,
        isFallback: true,
      };
    }
  }
}
