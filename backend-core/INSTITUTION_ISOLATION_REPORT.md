@"
# דוח בדיקת הפרדה בין מוסדות (Multi-Tenant Isolation)

## תוצאה מסכמת
המערכת פועלת כרגע במודל **Single-Tenant**. לא מיושמת הפרדת מוסדות בפועל ב-`backend-core` או בסינון השאילתות ב-`backend-courses`.

## ממצאים ב-`backend-core`
1. **Authentication / JWT (`auth_middleware.py`):** `decode_bearer_token` מחזירה `user_id`, `email` ו-`role` בלבד — ללא `institution_id`.
2. **סכימת DB (`sql/003_approved_users.sql`):** לטבלת `approved_users` אין עמודת `institution_id` (רק `email`, `full_name`, `role`, `course_codes`, `created_at`).
3. **ניהול משתמשים (`admin_router.py`, `main.py`):**
   - `GET /admin/users` ו-`GET /users` שולפים משתמשים ללא סינון מוסד.
   - `PATCH /admin/users/{user_id}/role` ו-`PATCH /users/{user_id}/role` מעדכנים לפי `user_id` בלבד.
4. **אנליטיקה (`analytics_router.py`):** `GET /at-risk` ו-`GET /course/{course_id}` שולפות `users`, `assignments`, `submissions` ו-`submission_grades` ללא סינון מוסד.
5. **התראות (`assignment_notifications_router.py`):** שאילתות על `courses`, `enrollments`, `users` ו-`notification_preferences` רצות ללא סינון מוסד.

## ממצאים ב-`backend-courses`
- בטבלת `courses` קיימת עמודת `institution_id TEXT NOT NULL` עם אינדקס (`idx_courses_institution_id`) וברירת מחדל `'default-institution'`.
- `backend-courses/main.py` משתמש ב-`_resolve_institution_id` בעת יצירת קורס, אך לא מבצע סינון לפי `institution_id` בשאילתות הקריאה.

## המלצה להמשך (Cross-Team)
1. הוספת `institution_id` לטבלאות `users` ו-`approved_users` ב-Supabase.
2. הוספת `institution_id` כ-claim ב-JWT ב-`auth_middleware.py`.
3. הוספת סינון `.eq("institution_id", ...)` בכל שאילתות הקריאה/עדכון ב-`backend-core` וב-`backend-courses`.
4. הוספת טסטים אוטומטיים לאי-זליגת מידע בין מוסד A למוסד B לאחר השלמת השינוי.
"@ | Set-Content -Path backend-core/INSTITUTION_ISOLATION_REPORT.md -Encoding UTF8