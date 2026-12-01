# User guide

## Signing in
Open the application, sign in with your e-mail and password. After 5 wrong attempts your account is locked for 15 minutes.
Change your password under **your name (bottom of the left menu) → My account**. Passwords need 8+ characters including a
letter and a digit. The left menu only shows what your role may use. The **Notifications** entry shows a count of things
needing attention (low stock, expiry, approvals waiting for you, overdue actions, SOPs to acknowledge).

## Roles at a glance
(Department managers can raise and approve requisitions for their own department; Procurement and Management can see all departments.)
| Role | Mainly does |
|---|---|
| Procurement Manager | suppliers, purchase orders (create/submit/approve) |
| Inventory Manager / Warehouse Manager | goods receipt, stock adjustments, warehouses, transfers, shipping dispatches |
| Quality Control Officer | inspections, results, deviations, CAPA |
| Quality Assurance Manager | approves/rejects inspections (releases batches), verifies CAPA, approves documents |
| Production Manager | formulations, manufacturing orders, stages (a different person must approve/authorize) |
| Distribution Manager | customers, dispatch orders |
| Documentation Officer | uploads and maintains controlled documents, training records |
| Management / Read-only | dashboards, reports, traceability |
| Administrators | employees, roles, settings |

**Two-person rules:** you cannot approve your own purchase order, formulation, manufacturing order, inspection, or document version.

## Administration (Employees & Roles)
*Employees → Employees tab* (needs the user permissions): **Add employee**, **Edit** (name, e-mail, code, designation, department,
roles, or set a new password), **Deactivate/Activate**, and **Unlock** for accounts locked after failed sign-ins. Setting a new
password also unlocks the account. A deactivated person is signed out on their next click. You cannot deactivate yourself, change
your own roles, or give out roles/permissions you do not have yourself; only a super administrator can assign administrator roles.

*Employees → Roles & permissions* (needs the role permission): pick a role, tick the actions it may perform, **Save permissions**.
It applies immediately to everyone with that role. **Add** creates a new role. Administrator roles always hold everything.
Re-running `seed.py` or restarting the containers does not undo your changes.

Suppliers, Materials & Products and Customers can now be **edited** and **deactivated** (inactive suppliers/customers cannot be used
on new orders). A material's unit and product type are locked once batches exist.

## End-to-end walkthrough
1. **Purchase** – *Purchase Orders → New*. Choose supplier and materials → **Submit** → someone else **Approves**.
2. **Receive** – on the approved PO click **Receive**. Enter quantity, supplier batch, expiry, location. The goods arrive in
   **quarantine** (not usable yet). Over-receipt and past expiry dates are refused.
3. **Inspect** – *Quality → Inspections*. Under “Batches awaiting inspection” pick a test template and click **Inspect**. Enter the
   results; out-of-limit values are flagged automatically. QA clicks **Approve & release** (or **Reject** with remarks). Only released
   stock can be used. If something is wrong, raise a **Deviation** and add **CAPA** actions (*Quality → Deviations & CAPA*).
4. **Formulate** – *Production → Formulations → New*. List the materials needed for one batch of a given size. A second person **Approves** it.
5. **Manufacture** – *Production → Orders → New* (choose the approved formulation and planned quantity). The page shows required
   materials and whether stock is sufficient. While an order is running, QC records in-process checks under
   *Quality → Inspections → “In-process checks – running manufacturing orders”*. A different person clicks **Authorize & reserve materials** (earliest-expiry batches
   are reserved), then **Start production**. Start and complete each stage in order. In-process checks can be recorded under Quality.
   When finished, enter good/rejected/reworked quantities and dates and **Complete** – raw materials are consumed and the finished
   batch is created in quarantine.
6. **Release the finished batch** – inspect it under Quality (template stage “Finished”) and approve.
7. **Distribute** – *Distribution → Customers* (add), then *Dispatches → New dispatch order*. Stock is allocated automatically,
   earliest expiry first; optionally require a minimum remaining shelf life. The warehouse clicks **Ship** (stock is deducted) and later
   **Mark delivered**. An allocated order can be **Cancelled**, which releases the stock.
8. **Move stock** – *Distribution → Transfers* moves a batch to another warehouse/location. Leave **Qty** empty to move the whole batch, or enter a smaller
   quantity to **split** it: the moved part becomes a new batch (original number + `-S1`, `-S2`…) that keeps the same expiry and QC status and stays linked to
   the original for traceability. Reserved stock cannot be moved (only the free quantity can).
   **Rework:** if you recorded a reworked quantity when completing an order, open the completed order (*Production → Orders*) and use
   **Return reworked product to stock**. It creates a new batch in *quarantine* that must pass QC again before it can be released or dispatched.
9. **Trace / recall** – *Traceability*: search a batch number. For any batch you see where it came from, what it went into, who
   received it, its quality history and every stock movement. The **Recall impact** box lists affected finished batches and customers.

## Product recalls
*Recalls* (sidebar; QA, distribution and administrators can work them, others can read). A recall moves through: **draft → approval → in progress → closed**.
1. **Start:** from *Traceability* or *Scan labels* click **Start a recall from this batch** (or *Recalls → New recall* and search for the batch). You first see a **preview**: the batches affected (for a raw-material
   lot, every finished batch made from it), every customer who received them and how much, and which unshipped dispatch orders will be cancelled. Add a title, the **class** (I serious health risk, II temporary, III unlikely
   to harm) and the reason, then *Create draft recall* and **Submit for approval**.
2. **Approval:** a second person with recall approval rights approves it (*My approvals*). On approval every affected batch gets the status **recalled** – it cannot be dispatched, inspected or released, labels show
   RECALLED, and scanning it says “do not use”.
3. **Customers:** for each one, print the **Recall notice (PDF)**, record how you told them (letter, phone, visit – or e-mail if the system is set up to send mail), mark them **acknowledged**, and enter what they
   **returned, destroyed or cannot recover** (with a reason). Returned goods come back into stock *on hold*. A customer is “accounted” when nothing is outstanding.
4. **Our own stock:** decide for each affected batch – **Destroy** (reason), **Keep on hold**, or **Back to QC re-test** (QA only; it goes to quarantine, never straight back to released).
5. **Authority:** record when the regulator was told and their reference (required for Class I and II).
6. **Close:** someone other than the person who raised it enters an **effectiveness check** and closes the recall (the system lists anything still blocking it; it can require an electronic signature). Download the **Report (PDF)**.

## Electronic signatures
* **What it is:** for important decisions the system can ask you to **sign** – you re-enter your password, even though you are already logged in. The signature records your name, employee code and
  role, **what you signed and what it means** (e.g. “Approved for release”), the date and time, and is permanently tied to the exact content of that record. It cannot be edited or deleted.
* **When you are asked:** (1) at any approval-workflow step an administrator marked “Approver must sign electronically”; (2) if an administrator switched on *My account → Electronic signatures*
  for QC release / rejection of a batch, approval of an SOP, or the SOP “I have read” acknowledgement. A dialog shows what you are signing; a wrong password is refused (and logged) and
  five wrong attempts lock the account for a while, exactly as at sign-in.
* **Where you see them:** under the SOP version (“✎ Approved for use – name – date”), in the approval history, and on the **Signatures** page (QA, documentation and administrators), which can
  filter by record type, record or date and has **Verify integrity**: it re-checks every signature and that nothing signed has been changed since. Red means a signature was altered or a signed
  record changed afterwards – tell your administrator.
* This is a demonstration of the mechanism, **not** a validated 21 CFR Part 11 / Annex 11 system.

## Approval workflows and My approvals
* **My approvals** (sidebar, everyone): everything waiting for *you* to decide, with the step you are on (“Step 2 of 3 – Director sign-off”), who approved before you, and
  **Approve / Reject** buttons. You never see records you created. The same Approve buttons still work on the module pages; when a record has several steps those pages show a
  small progress line such as “✓ Manager review → ● Director sign-off”.
* **Approval workflows** (sidebar, administrators): for purchase orders, requisitions, production plans, formulations and manufacturing-order authorization, choose the steps,
  their order, who approves each one (a **role** or a **permission**), how many *different* people are needed, whether the approver must be in the requester’s department, and (purchase
  orders) the order value from which a step applies – e.g. “Manager for every order; Director only from 10 000”. The standard setting is a single step, as before.
* Safety rules that always apply: nobody approves their own record, one person cannot approve two steps of the same record, and a record already half-approved keeps the
  steps it started with if you change the workflow. Every change to a workflow and every approval is recorded in the audit trail.
* For a multi-step manufacturing order, materials are reserved only when the **last** step approves; a multi-step formulation stays a draft (and the previous version stays in
  force) until the last step approves.

## Labels and scanning
* **Print labels:** *Inventory → Batches* – tick the batches, choose *Label printer* (100×60 mm, one per page) or *A4 sheet* (8 per page), set *Copies each* (e.g. one per drum)
  and click **Print labels**; the PDF opens in a new tab. A finished batch can also be printed from its completed order, and any batch from the Scan page.
  Each label has the material, batch number, dates, quantity, location, a **QR code** and a **barcode** of the batch number, and a coloured banner with the QC status.
* **The printed status can go out of date.** Always scan the label to see the **current** status: *Scan labels* (sidebar). With a USB or handheld scanner click the box and scan;
  otherwise use **Use camera** (QR codes) or type the batch number. A quarantined, rejected or expired batch shows a red/amber banner and “do not use”.
* **Check a pick before shipping:** *Distribution → Dispatches → Scan to verify* on an allocated order. Scan each picked batch; only the batches allocated to the order
  (earliest expiry first) are accepted, a wrong one is refused and logged. An administrator can make this **mandatory** before shipping (*My account → Dispatch policy*).

## Dashboard trends and filters
The dashboard shows month-by-month charts (production, inspection decisions, shipments, PO value, stock movements) for the last 6 or 12 months; each chart has a
**Table view** with the exact figures, and you only see the charts for modules you may read. Lists for stock, batches, finished stock, transfers, dispatches,
employees, documents, requisitions and production plans have a **warehouse** or **department** filter; a filter only narrows what you already may see.

## Requisitions → purchase orders
*Requisitions* (needs the requisition permissions): anyone who needs materials raises a requisition for their **own department**
(**New requisition**: materials, quantities, priority, needed-by date, reason) and **Submit**s it. A *colleague in the same department*
who holds the approve permission **Approve**s or **Reject**s it (a reason is required to reject; you cannot approve your own).
Approved requisitions become visible to Procurement, who click **Create PO**, pick a supplier, expected delivery date and optional
prices; this creates a *draft* purchase order that then follows the normal PO approval. Users without cross-department access
only see their own department's requisitions.

## Production plans
*Production → Plans*: a Production Manager schedules a run (product, quantity, start/end dates). It needs an approved formulation.
A different person **Approve**s it, then **Create order** turns it into a planned manufacturing order. A plan is flagged **delayed**
if it is past its start date with no order, or past its end date with the order unfinished, and **overlaps** shows other plans
scheduled in the same window (a simple capacity hint). Plans are visible to the planner's department (and cross-department users).

## Supplier performance and documents
*Suppliers* shows a **Score** per supplier computed from real data: 40 % on-time delivery (needs an *expected delivery date* on the PO),
20 % fill rate (received ÷ ordered) and 40 % QC acceptance (batches released ÷ batches decided). It shows “no data” until a supplier
has delivered. **Documents** holds licences, GMP certificates, quality agreements and audit reports with expiry dates; expiring or
expired ones raise a notification.

## Qualifications
*Qualifications*: everyone can record and see their own qualifications, certifications, authorisations and skills (with optional
expiry). People with the qualification-write permission can record them for others and **Verify** them (never your own). Records
are never deleted; editing a record clears its verification and is audited. Expiring qualifications raise notifications.

## Regulatory records and inspections
In *Documents & SOPs* choose category **Regulatory** or **Inspection** to also record the authority, reference number and a
*valid until / response due* date. They go through the same draft → review → approved workflow as SOPs, and raise a notification
when due within 60 days.

## Documents & SOPs
*Documents & SOPs → Upload document* (PDF, Word, Excel, text/CSV, PNG/JPG up to 10 MB). A new document is a **draft**; the uploader
clicks **Submit for review**; a reviewer with approval rights **Approves** (or **Rejects** with a reason). Only approved versions are
visible to everyone. Uploading a new version later supersedes the old one on approval. Mark sensitive documents **Restricted** so only
authorised roles can see them. Employees click **I have read vN** to record SOP training; trainers can see who is outstanding under
**Training status** and record training for others. Every download and decision is audited.

## Reports
*Reports*: choose a report, optionally a date range (and a batch for the traceability report, or an employee for the activity report),
then **Preview**, **Download Excel** or **Download PDF**. Available reports depend on your permissions: inventory, near-expiry,
warehouse stock, procurement, production, quality, distribution, batch traceability, employee activity. Exports are logged.

## E-mail alerts
When your administrator has switched e-mail on, you get **one e-mail a day** (at the configured hour) listing what needs your
attention: low stock, expiring or expired batches, rejected stock, major deviations, overdue CAPAs, and approvals waiting for you.
You get nothing on days when there is nothing to act on. Turn it off or on for yourself under **My account → E-mail alerts**.
Administrators (setting permission) see **E-mail alerts – administration** there: whether sending is on, **Preview recipients**
(shows who would get what, sends nothing), **Send test to me**, **Send digest now**, and a log of recent sends with any errors.
E-mail is switched on by the server owner in the server settings (see the technical documentation), not from the screen.

## Audit trail
*Audit Trail* (if permitted) lists who did what and when, with before/after values; filter by entity, person and dates.

## Troubleshooting
| Symptom | What to do |
|---|---|
| “Too many failed sign-in attempts” | wait ~15 minutes, or ask an administrator to restart the service |
| “Missing permission: …” | your role does not allow it; ask an administrator |
| “Insufficient released stock” when authorizing/dispatching | the material is short, still in quarantine, expired, or already reserved |
| “Segregation of duties …” | someone else must perform this approval |
| Upload refused | wrong file type, content does not match the extension, empty, or larger than 10 MB |
| Batch cannot be transferred | part of it is reserved by a manufacturing or dispatch order |
