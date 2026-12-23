-- ליקויים 4 ו-5 (צוות 2). להריץ פעם אחת ב-Supabase -> SQL Editor.
-- לפני ההרצה: אפשר לראות מה יימחק:
-- SELECT course_id, lower(btrim(title)) AS title, count(*) FROM public.learning_units
-- GROUP BY 1, 2 HAVING count(*) > 1;

BEGIN;

-- מטלה צריכה להישאר גם כשמוחקים את היחידה שלה
ALTER TABLE public.assignments ALTER COLUMN unit_id DROP NOT NULL;

-- ליקוי 4: משאירים יחידה אחת מכל כותרת, ומעבירים אליה את החומרים והמטלות
CREATE TEMP TABLE unit_dups ON COMMIT DROP AS
SELECT id,
       first_value(id) OVER (
           PARTITION BY course_id, lower(btrim(title)) ORDER BY order_index, id
       ) AS keep_id
FROM public.learning_units;

UPDATE public.course_materials m SET unit_id = d.keep_id
FROM unit_dups d WHERE m.unit_id = d.id AND d.id <> d.keep_id;

UPDATE public.assignments a SET unit_id = d.keep_id
FROM unit_dups d WHERE a.unit_id = d.id AND d.id <> d.keep_id;

DELETE FROM public.learning_units u
USING unit_dups d WHERE u.id = d.id AND d.id <> d.keep_id;

CREATE UNIQUE INDEX IF NOT EXISTS learning_units_course_title_unique
    ON public.learning_units (course_id, lower(btrim(title)));

-- ליקוי 5: הגשות אינן ציבוריות; מורידים רק דרך קישור חתום מהשרת
UPDATE storage.buckets SET public = false WHERE id = 'submissions';

COMMIT;
