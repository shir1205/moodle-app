const API_BASE_URL =
  ((import.meta as any).env?.VITE_CORE_API_URL as string) || 'http://localhost:8001';
export function getAuthToken(): string | null {
  return localStorage.getItem('campuscope_token');
}

export function clearAuthSession(): void {
  localStorage.removeItem('campuscope_token');
  localStorage.removeItem('campuscope_user');
}

/**
 * פונקציית fetch מאובטחת המצרפת אוטומטית את ה-JWT Token לכל בקשה
 */
export async function authFetch(endpoint: string, options: RequestInit = {}): Promise<Response> {
  const token = getAuthToken();
  const headers = new Headers(options.headers || {});

  if (
    !headers.has('Content-Type') &&
    options.body &&
    !(options.body instanceof FormData)
  ) {
    headers.set('Content-Type', 'application/json');
  }

  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const url = endpoint.startsWith('http') ? endpoint : `${API_BASE_URL}${endpoint}`;
  return fetch(url, { ...options, headers });
}

const DEFAULT_REQUEST_TIMEOUT_MS = 15000;

function containsHebrew(text: string): boolean {
  return /[\u0590-\u05FF]/.test(text);
}

/**
 * מבצע בקשת authFetch עם הגבלת זמן (Timeout) ותרגום כשלי רשת לעברית ברורה.
 */
export async function authFetchOrThrow(
  endpoint: string,
  options: RequestInit = {},
  networkFallbackMessage = 'לא ניתן להתחבר לשרת כרגע — בדוק שהשרת פעיל ונסה שוב',
  timeoutMs = DEFAULT_REQUEST_TIMEOUT_MS
): Promise<Response> {
  const controller = options.signal ? null : new AbortController();
  const timer = controller ? window.setTimeout(() => controller.abort(), timeoutMs) : null;

  try {
    return await authFetch(endpoint, {
      ...options,
      signal: options.signal ?? controller?.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new Error('השרת לא הגיב בזמן (Timeout) — אנא נסה שוב בעוד רגע');
    }
    throw new Error(networkFallbackMessage);
  } finally {
    if (timer !== null) {
      window.clearTimeout(timer);
    }
  }
}

/**
 * מתרגם תגובת שגיאה מהשרת להודעה ברורה בעברית (כולל 401/403 ו-500 ללא דליפת אנגלית גולמית).
 */
export async function extractApiErrorMessage(
  response: Response,
  fallbackMessage: string,
  contextMessages?: { unauthorized?: string; forbidden?: string }
): Promise<string> {
  if (response.status === 401) {
    return (
      contextMessages?.unauthorized ||
      'פג תוקף ההתחברות או חסר אימות — יש להתחבר מחדש כדי להמשיך'
    );
  }
  if (response.status === 403) {
    return contextMessages?.forbidden || 'אין לך הרשאה לבצע פעולה זו';
  }

  try {
    const errorBody = await response.json();
    const detail = errorBody?.detail;
    if (typeof detail === 'string' && detail.trim()) {
      if (containsHebrew(detail)) {
        return detail;
      }
    } else if (Array.isArray(detail) && detail.length > 0) {
      const messages = detail
        .map((item: { msg?: string }) =>
          item?.msg && containsHebrew(item.msg) ? item.msg : 'קלט לא תקין'
        )
        .filter(Boolean);
      if (messages.length > 0) {
        return messages.join(', ');
      }
    }
  } catch {
    // Keep clean Hebrew fallback message
  }

  return response.status >= 500
    ? `${fallbackMessage} (שגיאת שרת ${response.status})`
    : `${fallbackMessage} (${response.status})`;
}