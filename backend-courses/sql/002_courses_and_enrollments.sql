BEGIN;

-- 7.4: טבלת קורסים אמיתית
CREATE TABLE IF NOT EXISTS public.courses (
    id TEXT PRIMARY KEY,
    institution_id TEXT NOT NULL,
    code TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL CHECK (char_length(trim(title)) >= 2),
    lecturer_id TEXT NOT NULL,
    semester TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    department TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_courses_code ON public.courses (code);
CREATE INDEX IF NOT EXISTS idx_courses_lecturer_id ON public.courses (lecturer_id);
CREATE INDEX IF NOT EXISTS idx_courses_institution_id ON public.courses (institution_id);

ALTER TABLE public.courses ENABLE ROW LEVEL SECURITY;

-- הבטחת קיום רשומות עבור course_id שכבר קיימים בטבלאות הילדים לפני הוספת FK
INSERT INTO public.courses (id, institution_id, code, title, lecturer_id, semester, description, department)
SELECT DISTINCT
    src.course_id,
    'default-institution',
    upper(regexp_replace(src.course_id, '[^a-zA-Z0-9_-]+', '-', 'g')),
    src.course_id,
    'lecturer-michal',
    'סמסטר א׳ תשפ״ו',
    'קורס שנוצר אוטומטית עבור נתונים קיימים',
    'כללי'
FROM (
    SELECT course_id FROM public.learning_units WHERE course_id IS NOT NULL
    UNION
    SELECT course_id FROM public.course_materials WHERE course_id IS NOT NULL
    UNION
    SELECT course_id FROM public.assignments WHERE course_id IS NOT NULL
) AS src
WHERE NOT EXISTS (
    SELECT 1 FROM public.courses c WHERE c.id = src.course_id
);

-- 7.5: טבלת רישום לקורסים (enrollments)
CREATE TABLE IF NOT EXISTS public.enrollments (
    id BIGSERIAL PRIMARY KEY,
    course_id TEXT NOT NULL REFERENCES public.courses(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (lower(role) IN ('student', 'lecturer', 'ta', 'admin')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (course_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_enrollments_user_id ON public.enrollments (user_id);
CREATE INDEX IF NOT EXISTS idx_enrollments_course_id ON public.enrollments (course_id);

ALTER TABLE public.enrollments ENABLE ROW LEVEL SECURITY;

-- קישור course_id לטבלאות קיימות אם אינו קיים
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'fk_learning_units_course'
    ) AND to_regclass('public.learning_units') IS NOT NULL THEN
        ALTER TABLE public.learning_units
            ADD CONSTRAINT fk_learning_units_course
            FOREIGN KEY (course_id) REFERENCES public.courses(id) ON DELETE CASCADE;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'fk_course_materials_course'
    ) AND to_regclass('public.course_materials') IS NOT NULL THEN
        ALTER TABLE public.course_materials
            ADD CONSTRAINT fk_course_materials_course
            FOREIGN KEY (course_id) REFERENCES public.courses(id) ON DELETE CASCADE;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'fk_assignments_course'
    ) AND to_regclass('public.assignments') IS NOT NULL THEN
        ALTER TABLE public.assignments
            ADD CONSTRAINT fk_assignments_course
            FOREIGN KEY (course_id) REFERENCES public.courses(id) ON DELETE CASCADE;
    END IF;
END $$;

COMMIT;