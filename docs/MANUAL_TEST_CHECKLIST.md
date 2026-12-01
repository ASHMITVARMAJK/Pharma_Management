# Manual test checklist, module guide and ideas for next features

How to use: work top to bottom. Tick each box only if you saw the **Expected** result. If something differs, write down
the screen, what you did, and the message shown, and report it.

---------------------------------------------------------------------------------------------------

## 0. Setup (do this once)

1. **Start the app** (two PowerShell windows):
   * Window 1: `cd C:\Users\ashmi\Desktop\Pharma\backend` → `.\.venv\Scripts\Activate.ps1` → `python seed.py` → `uvicorn app.main:app --reload`
   * Window 2: `cd C:\Users\ashmi\Desktop\Pharma\frontend` → `npm run dev`
   * Open http://localhost:5173
2. **Sign in as admin:** `admin@pharmaerp.com` / `Admin@123`.
3. **Create test employees** (Employees → Add employee). Use password `Test@12345` for all. Department can be anything.

   | Employee code | Name | Email | Role |
   |---|---|---|---|
   | T01 | Pam Procurement | pam@test.com | Procurement Manager |
   | T02 | Ian Inventory | ian@test.com | Inventory Manager |
   | T03 | Wes Warehouse | wes@test.com | Warehouse Manager |
   | T04 | Quinn QC | quinn@test.com | Quality Control Officer |
   | T05 | Amy QA | amy@test.com | Quality Assurance Manager |
   | T06 | Paul Production | paul@test.com | Production Manager |
   | T07 | Pat Production | pat@test.com | Production Manager |
   | T08 | Dina Distribution | dina@test.com | Distribution Manager |
   | T09 | Dee Documents | dee@test.com | Documentation Officer |
   | T10 | Mo Management | mo@test.com | Management / Read-only |
   | T11 | Pete Procurement | pete@test.com | Procurement Manager (second approver for POs) |

   **Why so many users?** The system forces *two-person rules* (you cannot approve your own PO, inspection, formulation,
   manufacturing order or document). The **admin bypasses those rules**, so they can only be tested with normal users.
4. To switch user: **Sign out** (bottom of the left menu) and sign in as someone else. (Or use a private/incognito window per user.)

**Check 0:** the 11 users appear in the Employees list as *Active*.  ☐

---------------------------------------------------------------------------------------------------

## 1. Login, accounts and security

**What this module is:** the front door. Every action needs a login; what you can see and do depends on your *role*, and every
important action is written to the audit trail.

| # | Do this | Expected |
|---|---|---|
| 1.1 | Sign in with a wrong password | “Incorrect email or password” |
| 1.2 | Sign in wrongly 5 times for one email, then with the right password | “Too many failed sign-in attempts…” (locked ~15 min). Other users still sign in fine |
| 1.3 | Sign in as `mo@test.com` | Menu shows only read areas (no Employees edit buttons, no “New …” buttons) |
| 1.4 | Sign in as `pam@test.com` | Menu shows Purchase Orders, Suppliers… but **not** Production or Employees |
| 1.5 | While signed in as Pam, type `http://localhost:5173/employees` in the address bar | Page is empty / “Missing permission” (the data is blocked by the server, not just hidden) |
| 1.6 | My account → change password with a weak one (`abc`) | Rejected (needs 8+ chars with a letter and a digit) |
| 1.7 | My account → change password correctly, sign out, sign in with the new one | Works; old password no longer works |
| 1.8 | Employees (as admin) → **Deactivate** Mo, then try to sign in as Mo | Sign-in refused. **Activate** him again afterwards |

---------------------------------------------------------------------------------------------------

## 2. Master data: Employees, Suppliers, Materials & Products

**What this module is:** the lists everything else uses – who works here, who sells to you, and what materials/products exist
(raw materials, APIs, excipients, packaging, finished products), with reorder levels and shelf life.

| # | Do this | Expected |
|---|---|---|
| 2.1 | Suppliers → Add supplier (code `SUP-100`, name `Acme Chemicals`) | Appears in the list |
| 2.2 | Add another supplier with the **same code** | Error about duplicate; no second row |
| 2.3 | Search “acme” in the supplier search box | Only Acme shows |
| 2.4 | Materials & Products → Add: code `API-100`, name `Test API`, category *Active Pharmaceutical Ingredient*, unit `kg`, reorder level `50`, shelf life `36` | Appears with its category |
| 2.5 | Add a **Finished Product**: code `FG-100`, name `Test Tablets`, category *Finished Product*, unit `tab`, shelf life `24` | Appears. (Choosing the category “Finished Product” makes it a finished product) |
| 2.6 | Add excipient `EXC-100` (category *Excipient*, unit `kg`, reorder level `100`) | Appears |
| 2.7 | Audit Trail (admin) | Each create above is listed with your name |

*(If you started with demo data, API-001 / EXC-001 / FG-001 already exist; the steps below use the new `-100` items.
Use whichever you prefer, but be consistent.)*

---------------------------------------------------------------------------------------------------

## 3. Procurement (Purchase Orders)

**What this module is:** buying raw materials. A purchase order (PO) moves through *draft → submitted → approved* by a second
person, then goods are received against it. Receiving creates *batches* that start in **quarantine**.

Sign in as **Pam** (procurement).

| # | Do this | Expected |
|---|---|---|
| 3.1 | Purchase Orders → New purchase order → supplier Acme; line 1 `API-100` qty `100`, price `5`; **+ Add line** `EXC-100` qty `200`, price `2`; **Create draft PO** | PO like `PO-2026-0000X`, status *draft* |
| 3.2 | Click **Submit** | Status *pending approval* |
| 3.3 | As Pam, click **Approve** on her own PO | Error “Segregation of duties: you cannot approve your own purchase order” – ☐ this is **correct** |
| 3.4 | Sign in as **Pete** (second procurement manager), click **Approve** | Status *approved* |
| 3.5 | Receiving needs inventory permission: sign in as **Ian** (inventory) → Purchase Orders → **Receive** | Receive form opens (Pam has no Receive button) |
| 3.6 | Choose warehouse *Main Warehouse*; for API: qty `150` | Error: over-receipt (only 100 outstanding) |
| 3.7 | API: qty `60`, supplier batch `S-API-1`, expiry **yesterday's date** | Error: expiry must be in the future |
| 3.8 | **Receipt 1:** API qty `60`, batch `S-API-1`, expiry one year from now, location `RM-A1`; EXC qty `200`, batch `S-EXC-1`, expiry next year; **Record receipt** | Success. PO status *partially received* |
| 3.9 | **Receipt 2:** API qty `20`, batch `S-API-2`, expiry next year | Still *partially received* |
| 3.10 | **Receipt 3:** API qty `20`, batch `S-API-3`, expiry next year | PO status *received* (three separate API lots – you need them for the quality tests) |
| 3.11 | Look for **Cancel** on the received PO | No Cancel button for received POs |

---------------------------------------------------------------------------------------------------

## 4. Inventory

**What this module is:** what you physically hold. Stock is tracked **per batch** with expiry date, status
(*quarantine → released / rejected*) and location. Every change is recorded in a ledger. Only **released, unexpired** stock counts as
*available*.

Sign in as **Ian** (inventory).

| # | Do this | Expected |
|---|---|---|
| 4.1 | Inventory → **Stock** | `API-100`: Available `0`, Quarantine `100`. `EXC-100`: Quarantine `200`. Nothing is available yet (correct) |
| 4.2 | **Batches** tab | Batches listed earliest-expiry first (FEFO). Statuses are *quarantine* |
| 4.3 | Search `S-API-1` in the box | Only that batch |
| 4.4 | Click **Adjust** on a batch, quantity `-5`, reason `Sampling loss` | Quantity drops by 5. (Adjust asks for a reason; a blank reason is refused) |
| 4.5 | Adjust by a huge negative number | Error: cannot go negative |
| 4.6 | **Alerts** tab, set the window to `400` days | Batches expiring within 400 days appear under *Near expiry* |
| 4.7 | **Warehouses** tab | Add warehouse `WH-02` “Second Warehouse”, then add location `B1` to it |
| 4.8 | Sign in as **Ian** and look for Release/Reject on batches | Not present (release only happens via Quality). Admin does see Release/Reject — that is an emergency override |

---------------------------------------------------------------------------------------------------

## 5. Quality Control & Assurance

**What this module is:** the gatekeeper. Goods and finished products stay in quarantine until a quality inspection passes.
You define *test templates* (parameters with limits). The QC officer enters results; the system flags anything out of limits;
**QA approves or rejects** – approval releases the batch. Problems become *deviations*, with *CAPA* (corrective/preventive actions).

| # | Do this | Expected |
|---|---|---|
| 5.1 | As **Quinn**, Quality → **Templates** | If you have demo data you see 4 templates. Otherwise click **New test template**: name `Incoming – Test API`, stage *Incoming material*, parameters: `Assay` numeric % min `98` max `102`; `Appearance` pass/fail → Save |
| 5.2 | Quality → Inspections: “Batches awaiting inspection” | Your received batches are listed |
| 5.3 | For `S-API-1`, choose the template, click **Inspect** | An inspection opens (`QC-2026-0000X`), status *pending* |
| 5.4 | Enter Assay `90`, Appearance *Pass*, **Save results** | Assay shows ✗ fail; inspection status *tested* |
| 5.5 | As Quinn, look for Approve/Reject | Not shown (QC officers cannot decide) |
| 5.6 | Sign in as **Amy** (QA), open the inspection, click **Approve & release** | Refused: failed parameters cannot be approved |
| 5.7 | Amy clicks **Reject** with no remarks | Refused: remarks required |
| 5.8 | As Quinn, change Assay to `99.5` → Save results | Both ✓ pass |
| 5.9 | As Amy: **Approve & release** | Inspection *approved*; the batch is now *released*. Inventory → Stock shows Available > 0 |
| 5.10 | Inspect `S-EXC-1` with an *Incoming Excipient* template (create one if you have no demo data: `Identification` pass/fail, `Loss on drying` numeric max `6`); results pass → Amy approves | Excipient batch *released* (needed for production) |
| 5.11 | Inspect `S-API-2` (Quinn), enter a failing Assay (e.g. `80`), then Amy clicks **Reject** with remarks `Failed assay` | Batch becomes *rejected*; it never counts as available. Notifications for QA/QC mention rejected stock |
| 5.12 | Two-person rule: as **Amy**, start an inspection on `S-API-3` herself, enter passing results, then click **Approve & release** | “Segregation of duties: the inspector cannot approve their own inspection”. (Have Quinn start the inspection instead and Amy approve, and it works) |
| 5.13 | **Deviations & CAPA** → Raise deviation (severity *major*) | `DEV-2026-…`, status open |
| 5.14 | Try **Close** straight away | Asks for a root cause; then refuses (major needs a CAPA, and CAPAs must be verified) |
| 5.15 | **Investigate** (enter root cause) → **Add CAPA** → **complete** it (as Quinn) → **verify** (as Amy) → **Close** | Deviation closed |

> Summary of the three API lots: `S-API-1` released (5.9), `S-API-2` rejected (5.11), `S-API-3` used for the self-approval
> test (5.12; have Quinn inspect and Amy approve afterwards if you want more released API stock). Production in section 6 needs
> released API (S-API-1 has ~55) and released excipient (S-EXC-1).

---------------------------------------------------------------------------------------------------

## 6. Production & Manufacturing

**What this module is:** making the medicine. A **formulation (BOM)** says which materials make one batch. A **manufacturing
order** (MO) uses an approved formulation: a second person *authorizes* it (the system reserves enough released stock,
earliest-expiry first), production *stages* are done in order, and *completion* consumes the materials and creates the finished
batch (in quarantine, waiting for QC).

Use **Paul** and **Pat** (two production managers).

| # | Do this | Expected |
|---|---|---|
| 6.1 | As Paul: Production → **Formulations** → New. Product `FG-100`, batch size `1000`, materials: `API-100` 10, `EXC-100` 20 | Draft formulation v1 |
| 6.2 | Paul clicks **Approve** | Refused: cannot approve your own formulation |
| 6.3 | Pat clicks **Approve** | Status *approved* |
| 6.4 | As Pat: Orders → **New manufacturing order** (approved formulation, planned qty `500`) | `MO-2026-…` status *planned*. “Materials required”: API 5, EXC 10 and an availability line (“ok (… free)” or “short”) |
| 6.5 | Pat clicks **Authorize & reserve materials** | Refused (own order) |
| 6.6 | As Paul: open the MO → **Authorize & reserve materials** | Status *authorized*; “Allocated batches (FEFO)” shows which batches are reserved |
| 6.7 | Inventory → Stock | “Available” dropped by the reserved amount (reserved stock isn't available to others) |
| 6.8 | Create a huge order (planned qty `10000000`) and try to authorize | “Insufficient released stock … short by …” |
| 6.9 | As Pat: **Start production**; try to start stage 2 first | Stage 2 has no Start until stage 1 is done |
| 6.10 | Start/Complete stages 1→5 in order | All 5 show *done* |
| 6.11 | While the MO is *in progress* (after 6.9, before completing), sign in as **Quinn**: Quality → Inspections. A panel “In-process checks – running manufacturing orders” lists it. Pick an *In-process* template (demo data has “In-process – Tablet Compression”; otherwise create one under Templates with stage *In-process*), **Inspect**, enter Hardness `7`, Weight variation `1.2`, Save; then **Amy** approves | Inspection approved. (In-process approval does not release any batch – it is a record) |
| 6.12 | Complete: good qty `480`, rejected `20`, reworked `5`, mfg date today, warehouse Main Warehouse, location, leave expiry blank | MO *completed*. Message shows finished batch id |
| 6.13 | Inventory → Batches (search FG) | Finished batch qty 480, status *quarantine*; the raw batches decreased by 5 and 10 |
| 6.14 | Quality: inspect the finished batch with a *Finished* template (e.g. Assay 99, Dissolution 92) → QA approves | Finished batch *released* |
| 6.15 | Cancel test: create another MO, authorize it (as Paul), then **Cancel order** | Status *cancelled*; reserved stock comes back |

---------------------------------------------------------------------------------------------------

## 7. Traceability & Recall

**What this module is:** answers “where did this come from and where did it go?” Search any batch to see supplier/PO origin,
the production order and stages, raw batches used (backward), finished batches made from a raw batch (forward), quality history,
every stock movement, who did what, and which customers received it (recall impact).

Sign in as **Mo** (management) or admin.

| # | Do this | Expected |
|---|---|---|
| 7.1 | Traceability → search the finished batch number (e.g. `B2026-`) → click it | “Origin – manufacturing order” with stages, and “Raw materials consumed” listing the API/EXC batches, each with Supplier · PO · GRN |
| 7.2 | Click a raw batch link in that table | Opens the raw batch: “Used in production” lists your MO and the finished batch |
| 7.3 | Check “Recall impact” on the raw batch | Lists the affected finished batch; customers appear after you do section 8 |
| 7.4 | Search by *supplier batch* `S-API-1` | The batch is found |
| 7.5 | Scroll to Quality history / Stock movements / Employee activity | Inspections with names, ledger lines (receipt, issue…), and named people |

---------------------------------------------------------------------------------------------------

## 8. Warehouse & Distribution

**What this module is:** getting finished product to customers. *Dispatch orders* automatically allocate stock (earliest expiry
first, only released and unexpired) and reserve it. The warehouse then *ships* (stock is deducted) and marks it *delivered*.
Batches can be *transferred* between warehouses/locations.

Use **Dina** (distribution) and **Wes** (warehouse).

| # | Do this | Expected |
|---|---|---|
| 8.1 | As Dina: Distribution → **Customers** → add `C-100` “Test Pharmacy Chain” | Appears |
| 8.2 | **Finished stock** tab | Released finished batch listed with On hand / Reserved / Free and days to expiry |
| 8.3 | **Dispatches** → New dispatch order → customer, product `FG-100`, qty `50` → **Allocate & create** | `DSP-2026-…`, status *allocated*, shows the allocated batch and quantity |
| 8.4 | Create one for qty `10000000` | “Insufficient released stock” |
| 8.5 | Create one with “Min. shelf life left” = `100000` days | “Insufficient released stock … with ≥100000 days shelf life” |
| 8.6 | Finished stock tab | “Reserved” = 50 for that batch |
| 8.7 | Transfers → try moving that batch to `WH-02` (as Ian or Wes) | Refused: batch has reserved stock |
| 8.8 | Sign in as **Mo** (read-only) and open Distribution → Dispatches | He sees the order but has no Ship / Cancel buttons |
| 8.9 | As Wes (warehouse): **Ship** (Dina can ship too; Wes can ship but cannot create orders) | Status *dispatched*; the batch quantity drops by 50 |
| 8.10 | Wes: **Mark delivered** | Status *delivered* |
| 8.11 | Create another allocated order (qty 20) then **Cancel** (Dina) | Cancelled; reservation released |
| 8.12 | Transfers (as Wes): move the finished batch to `WH-02` / `B1` with a reason | Appears in the transfer history; batch location updated |
| 8.13 | Back to Traceability on the raw API batch | Recall impact now lists customer `C-100` with quantity 50 and the dispatch number |

---------------------------------------------------------------------------------------------------

## 9. Documents & SOPs

**What this module is:** controlled documents. Files are uploaded as *versions*; a version is *draft → in review → approved*;
approval needs a different person from the uploader; the newest approved version is the *current* one and older ones are
*superseded*. Employees confirm they read SOPs (training record). Sensitive documents can be *restricted*.

Use **Dee** (documentation) and **Amy** (QA approver), plus Pam as an ordinary reader. Prepare a small PDF and a Word/text file.

| # | Do this | Expected |
|---|---|---|
| 9.1 | As Dee: Documents & SOPs → Upload document: title `SOP – Cleaning`, category SOP, choose a PDF | Document `SOP-2026-…` with a draft |
| 9.2 | Try uploading an `.exe`, an empty file, a text file renamed to `.pdf`, a file bigger than 10 MB | Each refused with a clear message |
| 9.3 | As Pam: open the document → Download the draft | Refused (“not released yet”) |
| 9.4 | As Dee: **Submit for review** | Status *in review* |
| 9.5 | As Dee: look for **Approve** | Not shown (needs approval right) |
| 9.6 | As Amy: **Reject** with no reason | Refused. Reject with a reason → status *rejected* |
| 9.7 | As Dee: **Upload new version** (summary “Fixed typo”) → Submit → as Amy **Approve** | Becomes “Current version”; Amy's approval date is the effective date |
| 9.8 | As Pam: open it and Download | Works; the file opens correctly (it is saved as an attachment) |
| 9.9 | As Pam: **I have read v2** | “✓ You acknowledged v2”; clicking again isn't offered |
| 9.10 | As Dee: **Training status** | Lists employees; Pam ✓, others ✗. Click **record** next to someone to record their training |
| 9.11 | As Dee: upload another doc, mark it **Restricted**, get it approved | Pam (not allowed) does **not** see it in the list; Amy and Dee do |
| 9.12 | Approve a second version of the SOP | The older version shows *superseded* |
| 9.13 | Amy uploads a document herself and tries to approve it | Refused (cannot approve your own upload) |

---------------------------------------------------------------------------------------------------

## 10. Reports

**What this module is:** management and audit reports you can view on screen or download as Excel/PDF.

| # | Do this | Expected |
|---|---|---|
| 10.1 | Admin → Reports → *Inventory Stock Report* → Preview | Table of materials with Available/Reserved/Quarantine… |
| 10.2 | Click **Download Excel**; open it | A real .xlsx with a header row; opens in Excel |
| 10.3 | Click **Download PDF**; open it | A real PDF with title, header, page numbers |
| 10.4 | Try each report: expiry, warehouse, procurement, production, quality, distribution | Each previews without errors; date range narrows results |
| 10.5 | *Batch Traceability Report*: search a batch, select it, Preview | Rows for origin, inputs, inspections, dispatches, movements |
| 10.6 | *Employee Activity Report*, pick one employee | Only that person's actions |
| 10.7 | Sign in as Pam → Reports | Only reports she may see (no Employee Activity, no Quality) |
| 10.8 | Admin → Audit Trail, filter entity `report` | Your exports are logged |

---------------------------------------------------------------------------------------------------

## 11. Dashboard, Notifications, Audit Trail, Settings

**What these are:** the Dashboard gives counts at a glance; Notifications turns data into things needing attention for *you*;
the Audit Trail is the permanent “who did what, when, before/after” record.

| # | Do this | Expected |
|---|---|---|
| 11.1 | Dashboard | Tiles for employees, suppliers, materials, pending inspections, open deviations, quarantined batches, active/completed orders, pending/delivered dispatches. Numbers match what you did |
| 11.2 | Notifications (menu shows a count badge) | As Amy: inspections awaiting decision / document versions in review. As Ian: low stock / near-expiry. As anyone: SOPs to acknowledge |
| 11.3 | My account (admin) → “Alert rules”: set near-expiry days to `30` and Save | Saved. Inventory → Alerts (default window) and Notifications now use 30. Set it back to 90 |
| 11.4 | Audit Trail | Entries for everything you did, with your names and before/after values. Filter by person and date |
| 11.5 | Try to edit or delete an audit entry | No such buttons exist – ☐ expected |

---------------------------------------------------------------------------------------------------

## 12. Extra safety checks

| # | Do this | Expected |
|---|---|---|
| 12.1 | Open http://localhost:8000/docs → try an endpoint without logging in | 401 Unauthorized |
| 12.2 | Refresh the browser while signed in | You stay signed in; after 8 hours the session expires |
| 12.3 | Click around 700 times quickly (or hold F5) | Eventually “Too many requests” (rate limit) |
| 12.4 | Stop the backend window (Ctrl+C) and click something in the UI | A readable error, not a blank crash |

---------------------------------------------------------------------------------------------------

---------------------------------------------------------------------------------------------------

## 13. Administration: employees, roles, edits

**What this is:** day-to-day running of the system without touching the database or API: edit people, change roles, reset
passwords, unlock accounts, change what a role may do, correct master data. Sign in as **admin** unless stated.

| # | Do this | Expected |
|---|---|---|
| 13.1 | Employees → Employees → **Edit** Pam: change designation to “Senior Buyer”, department, **Save** | List updates; Audit Trail shows before/after |
| 13.2 | Edit Pam's **e-mail** to one already used by Pete | Error (duplicate) and nothing changes |
| 13.3 | Edit Quinn: tick/untick roles (e.g. add *Documentation Officer*) → Save, then sign in as Quinn | Quinn's menu now shows Documents with write options. Remove the role again |
| 13.4 | Edit Dee: type a **new password** → Save. Sign in as Dee with the old, then the new password | Old fails, new works. Audit Trail has a “password_reset” entry (the password itself is never shown) |
| 13.5 | Lock an account: try 5 wrong passwords for `mo@test.com` | Employees list shows a **locked** badge next to Mo |
| 13.6 | Click **Unlock** on Mo, then sign in as Mo | Works, badge gone |
| 13.7 | **Deactivate** Pete while Pete is signed in (second window). Click anything as Pete | Pete is signed out / gets an error immediately. **Activate** him again |
| 13.8 | On your own row there is no Deactivate; open your own Edit | Cannot deactivate yourself |
| 13.9 | Employees → **Roles & permissions** → select *Procurement Manager* → untick `po` → `approve` → **Save permissions** | “Saved – applies immediately…”. Sign in as Pete: PO list has no Approve button anymore. Re-tick and save to restore |
| 13.10 | **Add** a new role “Auditor”, tick only `audit` → `read`, `report` → `read` → Save. Create an employee with that role | That user sees only Audit Trail and Reports |
| 13.11 | Select *Super Administrator* | Read-only (“cannot be edited”) |
| 13.12 | Give Mo (Management) a role that can edit employees (create a role with `user` → `read` and `write`). Sign in as Mo → Employees → try to tick **Super Administrator** or **Company Administrator** in an employee's roles | Server refuses: only a super administrator can assign administrator roles. Also try giving someone *Procurement Manager* (it holds permissions Mo lacks) → refused |
| 13.13 | In the backend window run `python seed.py` again (the app can keep running), then re-open Roles & permissions | Your customised roles are unchanged |
| 13.14 | Suppliers → **Edit** a supplier (phone number) → Save; then **Deactivate** it; try to create a PO with that supplier | Supplier shows *Inactive*; it is not offered / refused on a new PO. **Activate** again |
| 13.15 | Materials → **Edit** `API-100` (change reorder level, storage conditions) → Save | Saved |
| 13.16 | Edit that material and change its **unit** (e.g. kg → g) after batches exist | Error: unit/product type cannot be changed once batches exist |
| 13.17 | Distribution → Customers → **Edit** a customer, then **Deactivate** it; try to create a dispatch for it | Customer shows *Inactive*; dispatch refused |

---------------------------------------------------------------------------------------------------

## 14. E-mail alerts

**What this is:** a once-a-day digest per person of what needs their attention. **Off until you configure SMTP**, so these checks
start safely with nothing being sent.

| # | Do this | Expected |
|---|---|---|
| 14.1 | My account (any user) | “E-mail alerts” checkbox, ticked by default, with a note that sending isn't switched on yet |
| 14.2 | Untick, reload the page | It stays unticked. Tick it again |
| 14.3 | Admin → My account → “E-mail alerts – administration” | Status **OFF** with instructions; “Send test” and “Send digest now” are disabled |
| 14.4 | Click **Preview recipients** | A list such as “Ian (…) – 2 item(s): Low stock, …” and the message “N people would receive a digest right now (nothing sent)”. People with nothing to act on, or who opted out, are not listed |
| 14.5 | Switch e-mail on with a **throw-away mailbox** you control (e.g. a Gmail/Outlook app password, or a mail-catcher such as MailHog/Mailpit on port 1025). In `backend/.env`: `EMAIL_ENABLED=true`, `SMTP_HOST=…`, `SMTP_PORT=…`, `SMTP_USER=…`, `SMTP_PASSWORD=…`, `SMTP_FROM=PharmaERP <you@yourdomain>`; for a local mail-catcher use `SMTP_STARTTLS=false` and leave user/password empty. Restart uvicorn | Account page shows status **ON** with host and sender |
| 14.6 | **Send test to me** | “Test message sent to …” and the message arrives. A wrong password/host gives a clear red error instead, plus a *failed* row in the log |
| 14.7 | **Send digest now** → confirm | “Digest sent: N sent, 0 failed”. Recipients receive a plain-text list with severity, message and a link back into the app |
| 14.8 | The log table under the buttons | One row per mail with time, recipient, type, result |
| 14.9 | Opt a user out (14.2), send the digest again | That user gets nothing |
| 14.10 | Set `EMAIL_DIGEST_HOUR` to the current hour, restart | The daily digest is sent automatically once; a restart the same day does not send it again |

> Do not point this at real staff mailboxes until you have checked 14.4–14.8 with test accounts.

---------------------------------------------------------------------------------------------------

## 15. Automated checks (CI)

| # | Do this | Expected |
|---|---|---|
| 15.1 | Put the project on GitHub (create an empty repo; in the project folder `git init`, `git add .`, `git commit -m "Initial import"`, add the remote, `git push`) | The **Actions** tab shows a “CI” run |
| 15.2 | Open the run | Four jobs: *backend-sqlite* (Python 3.12 and 3.13), *backend-postgres*, *frontend*, *docker-smoke* |
| 15.3 | Check each job turned green | All pass. **The PostgreSQL and Docker jobs have never run before** – if one is red, send me the log text of the failing step and I'll fix it |
| 15.4 | (optional) Make a deliberate break (e.g. rename a column in a model without a migration) and push | CI fails at “alembic check”, which is what protects you from forgetting migrations |

---------------------------------------------------------------------------------------------------

## Known UI limits to expect (not bugs you need to report)

* A transfer can move part of a batch (the moved part becomes a new batch, number-S1, -S2…); reserved stock cannot be moved.
* Rework is returned to stock by hand on the completed order (*Return reworked product to stock*), as a new quarantined batch that must pass QC again.
* The browser “Adjust” and some quality actions use simple pop-up prompts.

---------------------------------------------------------------------------------------------------

## Where the system does NOT yet match your original proposal (be aware)

Phase 16 (covered by `tests_phase16.py`): **Recalls** (sidebar; needs `recall:read`, creating needs `recall:write`, approving / closing `recall:approve` – QA manager and administrators; the
distribution manager can raise and work them). Suggested hand check, as one story: Traceability → search a raw-material lot → **Start a recall from this batch** → read the impact preview
(batches, customers, quantities, dispatch orders that will be cancelled) → fill title / class / reason → *Create draft* → *Submit*; as a different QA user open *My approvals* → Approve.
Check: every affected batch now shows status **recalled** (Inventory), scanning its label shows a red RECALLED banner and “do not use”, you cannot dispatch it, and a pending dispatch order was cancelled.
Then per customer: **Recall notice (PDF)**, *Record notification* (letter / phone; e-mail only if SMTP is set up – otherwise it refuses rather than pretend), *Mark acknowledged*, enter returned / destroyed /
unrecoverable quantities (returned units reappear in stock, on hold, with a ledger entry). Decide each batch (*Destroy* / *Keep on hold* / *Back to QC re-test*), record the authority notification (needed
for Class I and II), then **Close** with an effectiveness note as someone other than the person who raised it (with *My account → Electronic signatures → closing a recall* on, it asks for your password).
Download the **Report (PDF)**. Try closing early: the blockers are listed.

Phase 15 (covered by `tests_phase15.py`): **Electronic signatures** – *My account → Electronic signatures* (switch each policy on/off), *Approval workflows* (“Approver must sign electronically”),
*Signatures* page (needs `signature:read`; QA, documentation officer and administrators have it) with **Verify integrity**.
Suggested hand checks: switch on “QC release”, then approve an inspection – a dialog asks for your password and names what you are signing; enter a wrong password (refused, dialog stays open
with the reason, attempt logged); then the right one (batch released). Open *Signatures*: the entry shows your printed name, employee code, role, the meaning, date/time and a hash. Approve an SOP and see
the “✎ Approved for use – name – date” line under the version. Click **Verify integrity** (green). Repeating a wrong password five times locks the account like sign-in does.
Tamper test (developer only): change a row of `electronic_signatures` in the database – Verify integrity must turn red and name the row.

Phase 14 (covered by `tests_phase14.py`): **Approval workflows** (sidebar, needs `workflow:read`; editing needs `workflow:write`) and **My approvals** (everyone).
Suggested hand checks: set *Purchase order* to two steps – step 1 a role, step 2 another role “only for value ≥ 1000” – then create one small and one large order as a
third person: the small one needs only step 1, the large one shows “● Director sign-off” after the first approval and is approved only after the second person acts;
check the same person cannot approve both steps (not even the administrator), the creator never sees their own order in *My approvals*, and that an order already half-approved
keeps its old steps after you edit the workflow. Use *Reset to standard* afterwards. Try one multi-step *Manufacturing order*: nothing is reserved until the last step.

Phase 13 (covered by `tests_phase13.py`): **batch labels** (Inventory → Batches → tick batches → *Print labels*; also *Print label* on a completed order and on the Scan page),
**Scan labels** page, **Scan to verify** on allocated dispatch orders, and the **Dispatch policy** switch (My account, needs setting:write).
Suggested hand checks: print a label and scan its QR code with a phone camera (it should read the batch number); scan it on the Scan page with the camera or a USB scanner
(with no scanner, type the number); reject a batch and scan the OLD label again – it must show REJECTED; on an allocated dispatch order scan a batch that is not allocated
(refused, names what to pick), then the right one (✓); switch the policy on and try to Ship before scanning (refused).
Camera scanning needs https:// or http://localhost; the QR code is read everywhere, the barcode only where the browser supports it (a USB scanner reads both).

Phase 12 (covered by `tests_phase12.py`; try these by hand too): **partial transfers / batch splitting** (Distribution → Transfers, enter a quantity),
**rework returned to stock** (Production → Orders → open a completed order with reworked quantity), **lot lineage** on the Traceability page,
**dashboard trend charts** (6 / 12 months, each with a table view), **warehouse and department filters** on the main lists.
Suggested hand checks: split a released batch and confirm the new batch number ends -S1 and the stock total is unchanged; try to move more than the free
(unreserved) quantity (blocked); return reworked product and confirm the new batch is in quarantine and cannot be dispatched until QC releases it; trace a split
batch and confirm the recall list includes the order that consumed the original batch.

Now built (phase 11, covered by `tests_phase11.py`; try them by hand too): purchase requisitions → PO, supplier performance scoring and
supplier documents, production plans, department-scoped requisitions/plans and department approvals, regulatory/inspection records,
employee qualification records, and dashboard widgets (PO summary, suppliers, warehouse stock, department summary).

Still not built:
* **Approval workflows beyond the five record types** – the engine covers purchase orders, requisitions, production plans, formulations and manufacturing-order authorization. SOP/document review, QC release decisions, deviations/CAPA, dispatch and stock adjustments keep their own fixed rules. No delegation / out-of-office, escalation timers or parallel branches.
* **Department scoping everywhere** – applied to requisitions and production plans only; other lists are by role/permission.
* **Filters by department/warehouse** exist on the main lists (stock, batches, finished stock, transfers, dispatches, employees, documents, requisitions,
  plans) but not on every screen (e.g. purchase orders, quality, audit trail).
* **Signatures are not everywhere**: they cover approval-workflow steps, QC release/rejection, SOP approval and SOP acknowledgement. Other actions (deviation closure, CAPA verification, stock adjustments, dispatch…) are not signed. No signature-based record lock, no password ageing/history, no biometrics, no multi-factor login, SMS notifications, scan-driven receipt/issue, LIMS/MES/IoT integrations. Not a validated Part 11 system.

---------------------------------------------------------------------------------------------------

## Ideas for additional features (grouped, with rough effort)

**Close the proposal gaps (most valuable first)**
1. ~~Role & permission editor + employee edit screen~~ – **done**
2. ~~Edit screens for suppliers, materials, customers; deactivate~~ – **done**
3. ~~Purchase requisitions → convert to PO~~ – **done**
4. ~~Supplier performance scoring and supplier documents~~ – **done**
5. Production planning: basic plans done; a calendar view and real capacity (equipment/shift) model – *medium*
6. Configurable approval chains (who approves what, thresholds such as PO value) – *large*
7. ~~Dashboard widgets~~ – **done** (charts over time and per-list filters still open) 

**Compliance & security**
8. ~~Electronic signatures~~ – **done** for approval steps, QC release, SOP approval/acknowledgement (extend to deviation/CAPA closure, stock adjustments, dispatch; signed PDF exports; password ageing and MFA) – *medium*
9. Multi-factor login (authenticator app), password expiry/history, session timeout, token revocation / httpOnly cookies – *medium*
10. Tamper-evident audit trail (hash chain or insert-only DB role), audit export – *medium*
11. Document periodic-review dates and expiry reminders; read-and-understood training matrices by role – *medium*
12. Change control and validation records (URS/IQ/OQ/PQ tracking) – *large*

**Operations**
13. ~~Barcode/QR labels for batches~~ – **done** (labels, scan look-up, dispatch pick verification); scanning at goods receipt and at issue to production, GS1/serial-number labels, direct label-printer drivers – *medium*
14. ~~Batch splitting and partial transfers~~ – **done**; ~~recall execution workflow~~ – **done** (customer returns of *non-recall* goods / credit notes still open) – *medium*
15. ~~Rework returned to stock through QC~~ – **done** (basic: manual return of the reworked quantity as a new quarantined batch; no rework instructions/steps) – *medium*
16. Stability studies and retained-sample management – *medium*
17. Equipment/calibration and cleaning logs; environmental monitoring (temperature/humidity, later IoT sensors) – *medium–large*
18. Cost tracking: batch costing, stock valuation, purchase price history – *medium*
19. Sales orders and invoicing, then accounting export – *large*

**Platform**
20. ~~E-mail alerts~~ – **done** (daily digest). Still open: instant per-event mails, WhatsApp/SMS, HTML templates – *small–medium*
21. Redis-backed rate limiting and multi-instance deployment; background jobs for scheduled alerts and reports – *medium*
22. ~~CI (GitHub Actions)~~ – **done**. Still open: automated browser tests (Playwright) – *medium*
23. Distributor portal (customers view their orders/status) – *large*
24. Demand forecasting and reorder suggestions from consumption history – *large*
25. Mobile-friendly or PWA views for warehouse and shop-floor use – *medium*
