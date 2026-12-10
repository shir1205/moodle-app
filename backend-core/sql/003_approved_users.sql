-- רשימת משתמשים מאושרת (דרישת לקוח, 09.12.2026)
-- להריץ פעם אחת ב-Supabase: SQL Editor -> New query -> Run
create table if not exists public.approved_users (
    email        text primary key,
    full_name    text not null,
    role         text not null default 'student' check (role in ('student', 'lecturer', 'admin')),
    course_codes text[] not null default '{}',
    created_at   timestamptz not null default now()
);

-- רק השרת (service role) ניגש לטבלה – אין גישה ישירה מהדפדפן
alter table public.approved_users enable row level security;

-- דוגמה: להוסיף את עצמכן כדי שתוכלו להירשם בסביבת הפיתוח
-- insert into public.approved_users (email, full_name, role, course_codes)
-- values ('your.mail@g.jct.ac.il', 'שם מלא', 'admin', '{CS101}')
-- on conflict (email) do nothing;
