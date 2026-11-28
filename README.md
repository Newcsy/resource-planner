# Design Resource Planner

A week-by-week schedule of people against jobs, shared by a team. Leads drag bookings across weeks, and the page works out capacity, leave, public holidays and utilisation.

It is one static page (`index.html`) that signs people in and stores everything in a Supabase project. There is no server to run.

**No data lives in this repository.** People, jobs, bookings and leave are in the database only. Data loads are never committed (`db/load/` is ignored).

## What is here

| Path | What it is |
|---|---|
| `index.html` | The planner page |
| `config.js` | The Supabase project address and publishable key |
| `vendor/` | The Supabase browser library, pinned (MIT licence) |
| `db/schema.sql` | Tables, permissions, change log and live updates |
| `scripts/planner_json_to_sql.py` | Turns planner data in JSON into a SQL load |
| `tests/` | Database permission checks and a browser test, both on made-up data |

## Who can do what

| Role | Can do |
|---|---|
| Admin | Everything, including people, holidays and sign-ins |
| Lead | Book people, enter leave, add and edit projects |
| Viewer | See the schedule |

The database enforces this with row-level security. The page only hides what a person cannot use.
Someone who signs in without a row in `app_users` sees nothing.

## Setting it up

1. Create a Supabase project and run `db/schema.sql` once in its SQL editor.
2. In Supabase, switch off new sign-ups (Authentication → Sign In / Providers), and set the site address to where the page is hosted.
3. Put the project address and the **publishable** key in `config.js`. The secret key never goes in this repository.
4. Add the first person in Supabase (Authentication → Users → Add user, with a password), then make them an admin in the SQL editor:

   ```sql
   insert into public.app_users (user_id, email, name, role)
   select id, email, 'Their Name', 'admin' from auth.users where email = 'them@example.com';
   ```

5. Load the starting data in the SQL editor. `scripts/planner_json_to_sql.py data.json` writes the SQL.
6. Host the repository with GitHub Pages from the `main` branch.

## Adding people who can sign in

Add the user in Supabase (Authentication → Users → Add user) with a temporary password, then add their row to `app_users` with the role `lead` or `viewer`, as in step 4. They change the password from the button with their name on it, top right.

Supabase's built-in email only reaches the project's own team, so there are no emailed links or self-service resets until an email service is connected. Until then an admin resets a forgotten password in Supabase.

## Changing the page

Edit, run the tests, and push to `main`. GitHub Pages serves the new version within a minute or two.

```
tests/run_db_tests.sh       # builds the database on a local Postgres and checks who can read and write what
python3 tests/test_page.py  # drives the page in Chrome against a stand-in for Supabase
```

The database test needs Postgres 15 or later installed locally. The browser test needs Playwright for Python and Chrome.

## Rules the page follows

- Bookings are whole weeks, starting on a Monday.
- Job and admin hours are hours per standard 40-hour week. Leave and public holidays come off automatically.
- Leave hours are actual hours off in the week. Leave is stored as hours only, with no reason.
- Public holidays are held per office and take 8 hours off that week for everyone in the office.
- Utilisation is confirmed job hours over available hours. Pencilled bookings and overhead people are left out.
