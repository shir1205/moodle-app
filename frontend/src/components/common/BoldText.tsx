/**
 * מציג טקסט שה-AI החזיר: קטעים בין ** ** מוצגים כהדגשה (<strong>) ולא ככוכביות.
 * ללא HTML גולמי — React מטפל בטקסט כטקסט רגיל, ולכן זה בטוח.
 */
export function BoldText({ text }: { text: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return (
    <>
      {parts.map((part, i) =>
        part.length > 4 && part.startsWith('**') && part.endsWith('**') ? (
          <strong key={i} className="font-bold">
            {part.slice(2, -2)}
          </strong>
        ) : (
          part
        ),
      )}
    </>
  );
}
