-- ליקוי 13: העדפת מרצה להתראות על הגשות (להריץ פעם אחת ב-Supabase SQL Editor)
ALTER TABLE public.notification_preferences
    ADD COLUMN IF NOT EXISTS submission_in_app BOOLEAN NOT NULL DEFAULT TRUE;

-- ליקוי 12: תיקון התראות ישנות על מטלות אי אפשר לעשות אוטומטית (אין בהן מזהה מטלה)
