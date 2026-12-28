# CivicTrack — User Manual

CivicTrack lets citizens report public infrastructure problems with a map
location and photographs, routes each complaint to the responsible
municipal department, and tracks it through assignment, field work, and
citizen verification. This manual has one section per role. Sign-in is
**Google only** — there is no password and no registration form. The
three Google emails configured in `backend/.env` sign in as admin,
officer, and worker; any other Google email becomes a citizen. Setup is
in `START_HERE.md`.

Common to every role: sign in with Google from the landing page, use the sidebar to
navigate, and watch the **notification bell** — it polls every 30 seconds,
shows an unread badge, and clicking a notification opens the complaint.
The **Notifications** page lists everything with an unread filter.

## Citizen

- **Sign in with Google.** A new Google email automatically creates a
  Citizen account. Officer/worker/admin come from the configured role
  emails or an admin-created account with that email.
- **Report a complaint** (dashboard → *Report a complaint*): enter
  category, title, and description; drop the map pin (or use *Use my
  location*), add an address/landmark, and attach 1–5 BEFORE photos
  (JPEG/PNG/WebP, max 5 MB each).
- **Possible duplicates:** if a same-category open complaint exists within
  50 m, you are shown it on a map before submitting. You may **link** your
  report to it (it then follows the original and needs no separate work)
  or **submit separately**.
- **Track:** *My complaints* filters by status and searches by text; the
  detail page shows the map, landmark, photos, SLA deadline, an Overdue
  marker if applicable, and the full timeline of status changes and work
  notes.
- **Verify or reopen:** when the worker submits AFTER photos, compare
  BEFORE/AFTER side by side. **Verify** (optionally with a 1–5 star rating
  and comments) closes the complaint. **Reopen** with a reason (and
  optional new photos) sends it back to the officer with a fresh SLA
  period. Closed complaints cannot be reopened.
- **Feedback:** give it during verification, or once afterwards with
  *Add feedback* on a closed complaint.
- **Dashboard:** your counts by status, complaints awaiting your
  verification, charts, and average resolution time — your data only.

## Department Officer

- **Queues:** *Incoming* (submitted), *Active* (assigned/in progress),
  *Reopened* (with reason and “Reopened ×N” badge), *Escalated*, and
  *All department*. Linked duplicate reports do not appear as separate
  work; the parent shows a linked-count badge.
- **Assign / reassign:** open a complaint, pick an active worker from your
  department, add an optional note. The worker and citizen are notified;
  on reassignment the previous worker is notified too.
- **Reject:** only with a reason (minimum 10 characters), which the citizen
  sees. Rejecting a parent frees its linked reports back into the queue.
- **Escalations:** complaints past their SLA deadline appear under
  *Escalated complaints* and carry a red Overdue badge and an escalation
  banner on the detail page.
- **Dashboard:** department counts, overdue/escalated totals, status and
  category charts, 30-day trend, worker performance, and a complaint map
  — your department only. You see the reporter's name on details, never
  their email or phone.

## Field Worker

- **My tasks:** *Assigned*, *In progress*, and *Completed* tabs — only
  complaints currently assigned to you can be acted on. If a complaint is
  reassigned away, you can still view it but not act.
- **Task detail:** description, landmark, BEFORE photos, read-only map,
  and an *Open in OpenStreetMap* link for navigation.
- **Start work** when you begin (citizen and officer are notified), **Add
  note** for progress updates (visible in the timeline), and **Submit
  resolution** with resolution notes and 1–5 AFTER photos.
- You never see the reporter's name, email, or phone.
- **Dashboard:** your task counts, overdue tasks, and scoped charts.

## Administrator

- **All complaints** (filters/search) and the **Review queue**: complaints
  whose category has no department mapping wait here; route them with the
  department dropdown (audited, officers notified).
- **Users:** create accounts of any role (officers/workers require a
  department), change role/department, activate/deactivate. A worker with
  open assignments cannot be deactivated, moved, or re-roled; you cannot
  deactivate/demote yourself or the last active admin. Deactivation blocks
  Google sign-in and existing tokens immediately. Created users have no
  password — they sign in with Google using that email.
- **Departments** and **Categories & SLA:** create/edit/activate/deactivate.
  Category department mapping and SLA hours affect **future** complaints
  only; existing complaints keep their department and deadline. A category
  with no department sends complaints to the review queue.
- **Escalation dashboard:** all departments, active/resolved toggle,
  department filter.
- **Audit log:** every user/department/category change and routing fix
  with actor and old → new values.
- **Dashboard:** system-wide totals, department/category/status charts,
  30-day trend, worker performance, complaint map, feedback rating.

## Public (not logged in)

The landing page shows aggregate “CivicTrack in numbers” statistics
(totals, per-category counts, average resolution time and rating) with no
personal data, plus "Continue with Google" sign-in.
