-- ספרינט 3, צוות 1: אכיפת הרשימה המאושרת גם בהתחברות.
-- להריץ ב-Supabase SQL Editor *לפני* מיזוג ה-PR, כדי שמשתמשים קיימים
-- (שנרשמו לפני שהרשימה הופעלה) לא ייחסמו.
-- מוסיף לרשימה כל משתמש קיים שאינו בה, עם התפקיד שלו ובלי קורסים.
-- לא משנה משתמשים שכבר ברשימה.

insert into public.approved_users (email, full_name, role, course_codes)
select lower(u.email), coalesce(u.full_name, ''), u.role, '{}'
from public.users u
where u.role in ('student', 'lecturer', 'admin')
  and u.email is not null
on conflict (email) do nothing;
