/**
 * הורדת קובץ למחשב של המשתמש.
 *
 * הקבצים (חומרי לימוד והגשות) נשמרים ב-Supabase Storage שהוא דומיין אחר מהאתר, ולכן התכונה
 * `download` של תג <a> מתעלמת מהשם והדפדפן רק פותח את הקובץ בלשונית חדשה.
 * כאן מורידים את הקובץ כ-Blob ושומרים אותו עם שם הקובץ המקורי.
 * אם ההורדה כ-Blob נחסמת, עוברים לפרמטר `?download=` של Supabase Storage שמחזיר את הקובץ כהורדה.
 */
function triggerBrowserDownload(href: string, fileName: string): void {
  const link = document.createElement('a');
  link.href = href;
  link.download = fileName;
  link.rel = 'noreferrer';
  document.body.appendChild(link);
  link.click();
  link.remove();
}

export async function downloadFile(url: string, fileName: string): Promise<void> {
  if (!url || url === '#') {
    throw new Error('אין קישור להורדה לקובץ זה.');
  }

  try {
    const response = await fetch(url);
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    const blob = await response.blob();
    const objectUrl = URL.createObjectURL(blob);
    triggerBrowserDownload(objectUrl, fileName);
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 10_000);
  } catch {
    const separator = url.includes('?') ? '&' : '?';
    triggerBrowserDownload(`${url}${separator}download=${encodeURIComponent(fileName)}`, fileName);
  }
}
