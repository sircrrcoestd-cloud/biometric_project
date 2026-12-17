# Campus registration and attendance

## Navigation and student registry

New student profiles always use the registration number as the device user ID (1–24 letters, digits, hyphens or underscores), even if an older client submits a generated numeric PIN. Enrollment, template receipt and delivery accept these IDs. Physical firmware must support alphanumeric PINs; test on each device before bulk registration. Staff continue to receive numeric device PINs. The UI uses registration/employee numbers as the primary visible identity.

For older student profiles, deploy the updated receiver first, then use **Edit user → Biometric identity → Use registration number on devices**. Save the current registration number and device choices beforehand. `users.device_pin` holds the new physical ID while the internal user key and SIMS ID remain stable. `device_pin_aliases` maps both old and new incoming PINs to the same attendance identity, including buffered punches. The receiver first installs and waits for acknowledgement of the new profile and every saved FP template on each selected/enrollment device; only then does that device receive a command to remove the old ID. A rejection leaves the old ID on that device and remains visible in migration details. Templates must already be saved on the server; unsupported or unreadable templates block migration. Former, unselected devices are not granted new access.

During migration, normal enrollment/editing/synchronization for that profile is held until migration commands finish. Retry handles failed commands and acknowledgements missing for over two minutes. Profile/deletion commands also retry on subsequent polls after 60 seconds. Test a physical scan after all acknowledgements. Deleting a migrated user removes both old and new device IDs and erases saved template payloads. No real IDs are migrated merely by applying the schema or deploying the code.

Student lookup also imports `father_mobile` (falling back to `guardian_mobile`) into `parent_mobile`, and `mother_mobile` into `mother_mobile`. These editable contact fields are saved in biometric users; Railway's original contact fields are not overwritten.

**Retrieve** and **Refresh student details** load current student-table values into the edit form, including registration number, course, parent/guardian and mother mobile. Existing profiles are matched by source-row ID or SIMS ID; legacy registration-number matching also requires the same unique ID. Conflicting source links are rejected. The preview preserves the device user ID, SIMS ID, residence/room and device assignments, and only **Save changes** writes the refreshed fields to the biometric profile. Student searches also accept SIMS IDs.

Sidebar pages now use shareable hash URLs (`/#/devices`, `/#/users?department=...`, and `/#/register?user=...`). Refresh and browser Back/Forward retain the page, and department cards open an automatically filtered directory. Directory filter values and page number are retained in the URL on refresh. Unsaved registration form input is not stored across refreshes.

Student registration includes **Find a student in Railway**. Search by exact registration number or unique ID, or part of a name, choose the student, review the imported fields, and save. The existing MySQL connection must have access to both schemas on the same server. The additive migration creates `railway.students.SIMS_Id` with a unique index and `users.railway_student_id`. The biometric profile and source student's SIMS link are committed in one transaction; failures roll back both. Existing linked students cannot be registered a second time or silently relinked. Staff and manual student registration remain available without a source link.

Only registration-relevant fields are read. Gender is normalized and department comes directly from `railway.students.course`, not `dept_code`. `COLLEGE_BUS` maps to day scholar. Student forms ask for one registration number; the existing roll-number storage/report field mirrors it for compatibility. Staff still enter Employee ID. Boys-hostel and girls-hostel students must enter a room number, stored in biometric users; day scholars and staff have no room number. Administrators review missing or invalid contact details before saving. Source student demographics remain unchanged; only `SIMS_Id` is written back, while the reviewed profile fields are stored in biometric users. Existing records are not bulk-linked automatically. Both tables must use InnoDB for transaction safety.

Device synchronization now has compact delivery totals and expandable user/finger details. Report shortcuts group the existing daily, monthly, and transaction views using the supplied legacy software as a reference. Legacy attendance thresholds, leave rules, and unrelated modules are not adopted as college policy.

Deploy the new `student_registry.py` alongside the backend; the deployment helper includes it automatically. Restart the backend after updating source files.

## Automatic fingerprint distribution

If the local page says delivery is enabled but all counts stay zero, verify the receiver running on the address configured in the physical device is updated too. Updating only the local frontend/API is insufficient. The device card now reports eligible templates, the receiver's last synchronization check, and an explicit receiver-update warning. HTTP 200 from `/api/devices/.../template-sync` only means the status request succeeded. Actual delivery produces `Template queued`, `Device command sent`, and `Device command acknowledged` log entries on the receiver. No template contents are logged. The migration also adds `template_sync_checked_at` to detect devices polling an older receiver.

After deploying this release, open **Biometric devices → Authorize template delivery** for each verified destination. Authorization is stored in MySQL and persists across restarts. Newly discovered devices default to unauthorized. The existing `TEMPLATE_SYNC_DEVICE_SERIALS` environment allowlist also works; remove an environment entry before disabling that device in the UI.

In registration or User directory → Edit user, select **Install fingerprints on selected devices**. Both device authorization and an explicit user/device assignment are required. Newly discovered devices and existing users have no destination assignments by default; select the intended users' destinations before synchronization. Adding a new machine never grants it all fingerprints. Selecting that machine for an existing user automatically delivers that user's already-saved supported finger templates on the next polls; no re-enrollment is needed. All supported fingers of the selected user are included, not an individual-finger subset. The enrollment device retains its captured fingerprints. Unchecking a destination cancels pending delivery but cannot recall commands already sent or delete device-local fingerprints.

The additive `user_device_access` table stores selections. Only active users with FP templates from their assigned enrollment device are eligible. An optional `TEMPLATE_SYNC_USER_IDS` comma-separated numeric PIN list further limits delivery to pilot users. Attendance records alone do not contain fingerprint templates, and unrelated pre-existing device registrations are not imported automatically. Verify that numeric PINs identify the same people on both machines before authorizing delivery; an upload can replace the destination's same PIN/finger slot.

At the next device command poll, the server queues the profile, waits for its successful acknowledgment, and then delivers the encrypted-at-rest template as a device command. It sends missing and updated templates, avoiding duplicates and waiting for an outstanding template acknowledgment before sending a newer revision. The source enrollment device already has its own templates and is not sent a duplicate. Supported transfer format is FP, template index 0; BIODATA and incompatible algorithms require separate hardware verification.

The device card reports pending, awaiting acknowledgment, installed, and failed counts. Installed means the device returned success, not that an actual finger match was observed. Failed deliveries can be retried explicitly. Unacknowledged transfers are not automatically replayed. Pausing synchronization stops future template delivery; it does not delete fingerprints already on the device. Inactive users are excluded from new template delivery, but this does not revoke device-local access.

Use a protected device network (for example a trusted VPN or supported authenticated HTTPS connection). The current serial-based receiver does not authenticate physical hardware by itself. Keep `BIOMETRIC_ENCRYPTION_KEY` unchanged during deployment. The additive migration adds `devices.template_sync_enabled`, default false. Run `python database.py` if deploying outside the supplied deployment helper.

Validation uses synthetic templates and simulated devices with database fixtures rolled back. A real scan on each device is still required after deployment.

Student-first administration interface built with React, Tailwind CSS, FastAPI and MySQL. Staff profiles use the same directory.

## Included

- Admin sign-in with hashed passwords, expiring database sessions and login throttling.
- Student profiles with registration number, roll number, manual unique ID, department, contact information, optional photo, and residence. Teaching and non-teaching profiles use employee ID, unique ID and designation without student residence fields.
- Generated SIMS website IDs (`SIMS` plus at least six digits) and separate numeric device PINs. Unique registration and roll/employee numbers.
- Searchable directory with department, residence, type and status filters.
- Persistent device command queue. States include pending, sent, confirmed, failed and superseded.
- Device-originated user records do not overwrite campus profile fields.
- Device punch roles (device status, check-in, or check-out) save the interpreted event with each new punch. Repeated identical uploads are deduplicated.
- Daily and monthly attendance summaries show check-in, check-out and time outside, measured from check-out to the next check-in, including overnight returns. Individual punch history, department/residence/individual filters, CSV and Excel downloads, and browser Print / Save as PDF are available.

## Local access

Run from the project directory. Setup credentials are in the gitignored ADMIN_ACCESS.txt file. Database credentials and the salted admin password hash are in the gitignored .env file.

    python -m pip install -r requirements.txt
    npm install
    python database.py
    npm run build
    python -m uvicorn main:app --host 127.0.0.1 --port 8005

Open http://127.0.0.1:8005. For frontend development, run npm run dev with the backend running on 8005.

The interface uses the college logo and SIR C R REDDY COLLEGE OF ENGINEERING branding.

## Schema changes

database.py performs repeatable additive migrations. It adds profile fields and unique indexes to users, creates devices, device_commands, admin_sessions and login_attempts, and adds an attendance time index. Existing user and attendance rows are preserved. MySQL schema changes implicitly commit, so use a database backup before applying to another installation.

Devices found in historical attendance are listed with their historical last-contact timestamp. They are not claimed to be online.

## Device workflow

1. Register the person with the manual campus unique ID. A SIMS website ID and numeric device PIN are generated automatically. Existing device users should be matched separately to their current PIN before creating a new profile.
2. Select the target device. Saving without a device is supported.
3. The device polls /iclock/getrequest and receives its queued USERINFO command.
4. A matching /iclock/devicecmd acknowledgment with Return=0 marks the command confirmed.
5. In User directory, click Enroll fingerprint and choose an unused finger slot. The person places their finger on the scanner when prompted. Verify a real attendance punch afterward.

A user-details acknowledgment confirms registration delivery. Remote enrollment has its own acknowledgment and template-receipt status. Physical device integration has not been verified by the automated tests. The server the device contacts must run the updated receiver connected to the same database. Running this application locally does not redirect the device.

Inactive status is a campus profile flag. It cancels queued registration commands but does not revoke access on the physical biometric machine.

With the device role set to “Use device status code”, labels follow mappings 0 check-in, 1 check-out, 2 break-out, 3 break-in, 4 overtime-in and 5 overtime-out. Set a device to check-in or check-out to classify every new punch from it as that event; changing its role later does not relabel saved punches. This controls server reporting and does not physically restrict the scanner to one kind of print. Raw codes remain visible and exported. Punch times are displayed as supplied by the device.

## Deferred attendance rules

College timings, hostel curfews, grace periods, working days, holidays, late-arrival and absence calculations are deliberately unconfigured. Daily summaries group recorded punches; a monthly present/absent matrix is not yet calculated. Outside time remains open until a return check-in is recorded.

Online reports and browser print show up to 1,000 punches. CSV and Excel include the full filtered range up to 50,000 punches. Larger requests require narrower filters. CSV and Excel exports escape spreadsheet formulas.

## Deployment

Build the frontend, transfer the source and dist directory to the VPS, install requirements, run database.py and restart the existing service to load main:app on port 8005. Keep .env outside version control. The application does not deploy itself or change the VPS service.

Use HTTPS for admin access and set COOKIE_SECURE=true in .env for deployment. DEVICE_SERIALS can contain a comma-separated device serial allowlist. Serial identifiers alone are not authentication. Existing ADMS routes support the original device protocol, so restrict device ingress with the deployment's network controls.

Single administrator access is configured through ADMIN_USERNAME and ADMIN_PASSWORD_HASH. The hash format is salt:hex_digest using PBKDF2-HMAC-SHA256 with 600,000 iterations. Do not publish ADMIN_ACCESS.txt.

## Verification

    python -m py_compile main.py database.py
    npm run build
    python tests/test_integration.py

The integration test uses the configured MySQL connection. All fixtures share a transaction and are rolled back, including test users, sessions, device commands and punches. MySQL auto-increment counters can still advance. It covers registration, conflicts, validation, editing, command routing/acknowledgments, attendance replay and exports.


## Remote enrollment

### Automatic template distribution

`template_sync.py` prepares active users' stored FP templates for explicitly authorized destination serials in `TEMPLATE_SYNC_DEVICE_SERIALS` (comma separated). Automatic discovery alone does not authorize template access. `TEMPLATE_SYNC_USER_IDS` optionally limits a pilot to named numeric PINs. Only the templates from each user's assigned enrollment device are distributed. The destination receives USERINFO first and must acknowledge it before receiving FINGERTMP. Templates stay encrypted in the command queue and are decrypted only for the device response. Delivery states are available at `/api/users/{user_id}/template-sync`; a confirmed command means device acceptance, not proof of a successful fingerprint match. Failed or unacknowledged transfers are not automatically retried. BIODATA transfer is not supported yet.

Before enabling destination serials, verify compatible fingerprint algorithms, ensure that the same PIN belongs to the same person on the destination, and protect the receiver path with authenticated HTTPS or a trusted VPN/network boundary. The existing serial-only HTTP receiver is not sufficient authentication for releasing biometric templates over the public internet. Keep automatic distribution disabled until that connection is secured. Deploy the updated backend and restart the VPS receiver after configuration. Local tests use synthetic templates and do not establish physical hardware compatibility.

The hand selector follows the supplied machine screen: left little/ring/middle/index/thumb are slots 0–4; right thumb/index/middle/ring/little are slots 5–9. Earlier website labels for left-hand slots differed; stored template IDs are unchanged. Confirm which physical finger was captured before replacing an older slot.

Select a saved finger and choose **Replace fingerprint**, then confirm to send `ENROLL_FP` with `OVERWRITE=1`. The existing server template is retained until a valid replacement is uploaded; hardware overwrite support must be verified on the machine. Capture confirmation automatically queues a template query. A completion dialog appears for the current enrollment only after the encrypted template is saved in the configured database. A device acknowledgment alone is not reported as server storage success. The dialog can return to the directory or continue managing fingers.

The directory provides Enroll fingerprint. An admin may queue a scan while a user profile is pending. The device must accept that profile before the receiver releases the scan on a subsequent poll. The three-minute timeout starts at the admin click. A failed registration cancels the queued scan. If the request expires, wait until the device is checking for commands, then start a new scan. The implementation uses the March 2020 ZKTeco Attendance PUSH protocol command ENROLL_FP with OVERWRITE=0 and finger slots 0–9. It waits for confirmed user synchronization, allows one active enrollment per device, expires unacknowledged requests after three minutes and never automatically replays a capture command. A failed/unsupported command stays visible.

After a successful enrollment acknowledgment, a FINGERTMP query is queued for that user's selected finger. FP/FINGERTMP uploads and fingerprint BIODATA uploads are encrypted with Fernet before database storage. Template bytes are never returned by the admin API. Template data is a device-specific feature representation, not a fingerprint image. Matching for subsequent punches remains on the biometric device.

The encryption key is BIOMETRIC_ENCRYPTION_KEY in .env. Keep this key backed up securely and separate from database exports. Losing it makes stored templates unreadable. Copy it securely with the backend configuration during deployment.

The user described the hardware as “ZKT 200” over LAN. Exact model/firmware compatibility has not been verified. The implementation targets the documented 2020 protocol. Older firmware may require a different overwrite flag, template query or enrollment command. Do not assume hardware support from a successful software test. Live deployment and one observed enrollment are still required.

Remote-enrollment tests use synthetic template bytes inside a rolled-back transaction. They verify one-at-a-time requests, no capture replay, acknowledgment followed by template receipt, encryption, duplicate-slot rejection, unsupported commands and expiry.

Protocol reference
https://studylib.net/doc/27718586/ilide.info-attendance-push-communication-protocol-2020032...


## Deleting a registered user

Registration now searches existing biometric profiles as well as college student/staff records. **Retrieve** opens a linked profile with its original SIMS ID. For deleted profiles, retrieval waits until every queued device removal is acknowledged, then restores the profile as inactive without restoring fingerprints or access grants. Activate it, choose enrollment/destination devices and enroll again. The original attendance and source-student link remain intact; do not clear the source SIMS ID to bypass a pending removal.

Both teaching and non-teaching registration can look up `railway.staff` by `staff_id` or name. This source currently has no course, unique ID, designation or staff-type column: the admin selects/reviews those fields. Student departments come from `railway.students.course`. The interface uses college-record labels rather than the database name. Designations include the main college roles and **Other**, which requires a custom role.

Device cards provide **Edit name**. Nicknames are optional and saved independently of the device serial, so automatic device check-ins preserve them. The nickname and serial are shown together in registration device choices, enrollment, deletion status and online reports.

In User directory, choose **Delete** and confirm the named profile. The profile is archived immediately (`users.deleted_at`, inactive) and removed from the current directory. Server fingerprint templates and encrypted template copies in delivery commands are erased; queued enrollment and delivery jobs are cancelled. Attendance history and the linked Railway student/SIMS identity remain for reporting. The device ID stays reserved so an offline scanner cannot attach old punches to a different person.

The receiver queues `DATA DELETE USERINFO PIN=<user ID>` for the enrollment device and every known former/current destination, including devices recorded in template, command or attendance history. This targets one user and their associated device biometrics, never all users on a machine. Removal does not require fingerprint-delivery authorization. Offline devices retain their local data until they reconnect. Sent removal commands without an acknowledgement are retried after 60 seconds; rejected commands require **Retry failed removals**.

Use the **Deleted profiles** directory filter and **Removal status** to see each machine's pending, sent, failed or acknowledged result. An acknowledgement is the machine's report of removal; verify physically that the fingerprint is rejected. Delayed profile/template uploads cannot reactivate the archived identity. These safeguards require the updated receiver on the server the machines actually contact. Restart local `npm run dev` after updating, or build and run `python deploy_receiver.py` for the VPS.

Protocol reference: [ZKTeco PUSH SDK, section 7.6 Delete User](https://www.scribd.com/document/695654989/PUSH-SDK-User-Manual3-2-0-release).

## When the device display does not change

A saved user, a sent registration and an acknowledged scan are separate events. In Biometric devices, the last command check comes from GET /iclock/getrequest. A recent attendance upload alone does not establish that the machine is checking for new commands. The status label uses a 90-second window. An administrator can watch the current profile and scan status in User directory > Enroll fingerprint.

If no check appears, run the following from Windows PowerShell in the project folder with the VPS login available.

    python check_receiver.py

The default is root on the known Hostinger VPS with receiver port 8005. Use --user or --identity for a different SSH account or existing key and --port for a different receiver port. OpenSSH handles authentication at the terminal. The script checks the port listener, service state, deployed file presence, local API routes and recent device requests from the biometric.service journal. It writes only a diagnostic summary to receiver-check.log. No service configuration is changed. If the server runs manually, its output may be absent from the service journal.

Check that the receiver has the updated main.py, database.py and enrollment.py, uses the same database and template key, and runs the migrated schema. A receiver that only returns OK from getrequest cannot deliver registrations. The deployment needs to allow the machine to reach its configured port. Confirm a fresh command check, then verify that the existing profile becomes confirmed. Do not imitate a device poll with its real serial number during diagnosis. That would consume commands addressed to the machine.


## Installing the receiver on the VPS

The diagnostic report on 15 December 2026 showed no listener on port 8005, no biometric.service and no enrollment.py or database.py in the old VPS project. Local registration therefore could not reach the scanner.

Run the prepared deployment from Windows PowerShell in this project.

    python deploy_receiver.py

OpenSSH requests the VPS password directly. The helper uploads the built frontend, backend and required configuration over the encrypted SSH connection. It keeps the package in memory and does not write a local archive containing credentials. It installs a separate release under /opt/campus-biometric/releases, installs dependencies in a new virtual environment, applies additive migrations and creates biometric.service. The original project directory is preserved.

The receiver listens on port 8005 and runs as an unprivileged systemd dynamic user. Configuration is stored in root-only /etc/campus-biometric.env. A backup of any previous generated service and configuration is retained under /opt/campus-biometric. Failed activation restores those previous files. Additive database migrations and the staged release remain for diagnosis. The helper refuses an occupied port or an unrelated existing biometric.service.

The script verifies the local API and database-backed authentication route before enabling startup at boot. It then checks external access from Windows and writes receiver-deploy.log. Firewall rules are unchanged. A successful installation with failed external access still needs network diagnosis.

Once the machine polls this receiver, queued user registration can synchronize. Expired scan requests require a fresh click after the person is ready at the sensor. The existing user should not be registered again.

Use python deploy_receiver.py --check to validate the local package without connecting or deploying. Actual VPS installation is still pending until the authenticated deployment command finishes.
