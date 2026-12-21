"""Employee Policy Management v1.0.1: the rules, PM-001 to PM-099.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.policy_management.policy_management_test.run

Everything happens in one transaction that is rolled back. The fixture company is a small
one (Estrella Overseas on the UAT copy, which has no active employees), so "All Employees"
reaches only the test employees. Holiday Lists follow the spec's examples: Saturday and Sunday
off (HL1), the same plus Monday 07-12-2026 (HL2), and Sunday only (HL3, Saturday works).
"""

import json

import frappe
from frappe.utils import add_days, cint, get_datetime, getdate, now_datetime, nowdate

RES = []


def _make_pdf():
	from io import BytesIO

	from pypdf import PdfWriter

	writer = PdfWriter()
	writer.add_blank_page(width=200, height=200)
	out = BytesIO()
	writer.write(out)
	return out.getvalue()


PDF = _make_pdf()


def check(label, fn):
	try:
		fn()
		RES.append(("PASS", label, ""))
	except AssertionError as e:
		RES.append(("FAIL", label, str(e)))
	except Exception as e:
		import traceback

		RES.append(("ERROR", label, f"{type(e).__name__}: {e} @ {traceback.format_exc().splitlines()[-3].strip()}"))
	finally:
		frappe.set_user("Administrator")


def _assert(cond, msg=""):
	if not cond:
		raise AssertionError(msg)


def _raises(fn, exc=Exception, contains=None):
	try:
		fn()
	except exc as e:
		if contains and contains.lower() not in str(e).lower():
			raise AssertionError(f"raised, but message was {e!r}")
		return
	raise AssertionError("expected an error, none raised")


def run():
	RES.clear()
	frappe.set_user("Administrator")
	real_commit = frappe.db.commit
	frappe.db.commit = lambda *a, **k: None
	frappe.flags.mute_emails = False
	try:
		_run()
	finally:
		frappe.db.commit = real_commit
		frappe.db.rollback()
		frappe.set_user("Administrator")
	width = max(len(r[1]) for r in RES)
	for status, label, detail in RES:
		print(f"[{status}] {label.ljust(width)}  {detail}")
	print(f"{sum(1 for r in RES if r[0] == 'PASS')}/{len(RES)} passed")
	return RES


# --------------------------------------------------------------------------------- fixtures
class F:
	pass


def _insert(doctype, **values):
	doc = frappe.get_doc(dict(doctype=doctype, **values))
	doc.flags.ignore_permissions = True
	doc.flags.ignore_mandatory = True
	doc.insert(ignore_permissions=True)
	return doc


def _db_insert(doctype, **values):
	doc = frappe.get_doc(dict(doctype=doctype, **values))
	doc.flags.ignore_mandatory = True
	doc.flags.ignore_validate = True
	doc.db_insert()
	for child in doc.get_all_children():
		child.db_insert()
	return doc


def _holiday_list(name, dates):
	doc = frappe.get_doc({"doctype": "Holiday List", "holiday_list_name": name, "from_date": "2026-01-01",
	                      "to_date": "2027-12-31",
	                      "holidays": [{"holiday_date": d, "description": "Off", "weekly_off": 1} for d in dates]})
	doc.flags.ignore_validate = True
	doc.insert(ignore_permissions=True)
	return doc.name


def _weekend_dates(days):
	out = []
	d = getdate("2026-11-01")
	while d <= getdate("2027-02-28"):
		if d.weekday() in days:
			out.append(d)
		d = add_days(d, 1)
	return out


def _fixtures():
	f = F()
	f.tag = "PMT" + frappe.generate_hash(length=4).upper()
	f.company = "Estrella Overseas" if frappe.db.exists("Company", "Estrella Overseas") else frappe.defaults.get_global_default("company")
	frappe.db.sql("update tabEmployee set status = 'Left' where company = %s and status = 'Active'", f.company)
	sat_sun = _weekend_dates((5, 6))
	f.hl1 = _holiday_list(f"{f.tag} Sat Sun", sat_sun)
	f.hl2 = _holiday_list(f"{f.tag} Sat Sun Mon", sat_sun + [getdate("2026-12-07")])
	f.hl3 = _holiday_list(f"{f.tag} Sun", _weekend_dates((6,)))
	depts = frappe.get_all("Department", filters={"company": f.company, "is_group": 0}, pluck="name", limit=3)
	while len(depts) < 3:
		depts.append(_insert("Department", department_name=f"{f.tag} D{len(depts)}", company=f.company).name)
	f.d_accounts, f.d_dispatch, f.d_service = depts
	f.manager = _insert("Designation", designation_name=f"{f.tag} Manager").name
	f.executive = _insert("Designation", designation_name=f"{f.tag} Executive").name
	for et in ("Full-Time", "Contract", "Intern"):
		if not frappe.db.exists("Employment Type", et):
			_insert("Employment Type", employee_type_name=et)

	def user(n):
		email = f"{f.tag.lower()}.{n}@example.com"
		u = frappe.get_doc({"doctype": "User", "email": email, "first_name": f"{f.tag} {n}", "send_welcome_email": 0,
		                    "user_type": "System User", "roles": [{"role": "Employee"}]})
		u.flags.ignore_permissions = True
		u.flags.no_welcome_mail = True
		u.insert(ignore_permissions=True)
		return u.name

	def emp(n, dept, desig, etype, hl, existing=True, with_user=True):
		name = f"{f.tag}-E{n}"
		_db_insert("Employee", name=name, employee_name=f"{f.tag} Employee {n}", first_name=f"{f.tag} {n}",
		           company=f.company, status="Active", department=dept, designation=desig, employment_type=etype,
		           date_of_joining="2025-01-01", gender="Female", date_of_birth="1990-01-01",
		           company_email=f"{f.tag.lower()}.e{n}@example.com",
		           user_id=user(f"e{n}") if with_user else None, holiday_list=hl,
		           custom_policy_employee_type="Existing Employee" if existing else None)
		_db_insert("Holiday List Assignment", name=f"{name}-HLA", applicable_for="Employee", assigned_to=name,
		           holiday_list=hl, from_date="2025-01-01", docstatus=1, employee_company=f.company)
		return name

	f.e1 = emp(1, f.d_accounts, f.manager, "Full-Time", f.hl1)
	f.e2 = emp(2, f.d_dispatch, f.executive, "Contract", f.hl2)
	f.e3 = emp(3, f.d_service, f.manager, "Intern", f.hl3)
	f.e4 = emp(4, f.d_accounts, f.executive, "Full-Time", f.hl1)
	f.e5 = emp(5, f.d_accounts, f.manager, "Full-Time", f.hl1, existing=False)
	f.user = {e: frappe.db.get_value("Employee", e, "user_id") for e in (f.e1, f.e2, f.e3, f.e4, f.e5)}
	f.category = _insert("Policy Category", policy_category_name=f"{f.tag} HR Policy").name
	frappe.db.set_single_value("Policy Settings", "initial_rollout_completed", 1)
	return f


def _file(name, content=PDF):
	return _insert("File", file_name=name, content=content, is_private=0).file_url


def _policy(f, name, effective=None, mandatory=1, applicable_to="All Employees", show=1, files=1, **criteria):
	doc = frappe.get_doc({
		"doctype": "Company Policy", "policy_name": f"{f.tag} {name}", "company": f.company,
		"policy_category": f.category, "description": f"<p>{name} text</p>",
		"effective_from": effective or nowdate(), "applicable_to": applicable_to,
		"show_to_employees": show, "mandatory_acknowledgement": mandatory,
		"departments": [{"department": d} for d in criteria.get("departments", [])],
		"designations": [{"designation": d} for d in criteria.get("designations", [])],
		"employment_types": [{"employment_type": d} for d in criteria.get("employment_types", [])],
		"attachments": [{"attachment": _file(f"{f.tag}-{name}-{i}.pdf")} for i in range(files)],
	})
	doc.insert(ignore_permissions=True)
	return doc


def _records(policy, current=True):
	filters = {"policy": policy}
	if current:
		filters["is_current"] = 1
	return {r.employee: r for r in frappe.get_all("Policy Acknowledgement", filters=filters, fields=["*"])}


def _queue_for(email, since):
	return frappe.db.sql(
		"""select q.name, q.message from `tabEmail Queue` q
		join `tabEmail Queue Recipient` r on r.parent = q.name
		where r.recipient = %s and q.creation >= %s order by q.creation""",
		(email, since), as_dict=True)


# ------------------------------------------------------------------------------------ tests
def _run():
	from alpinos.policy_management import api, engine, jobs, notify, working_days

	f = _fixtures()
	start = now_datetime()
	frappe.flags.policy_raise = True

	# ---------------------------------------------------------------- 6: working days
	def _deadline_examples():
		d = working_days.deadline(f.e1, "2026-12-03")
		_assert(str(d.due_on) == "2026-12-08 23:59:59", f"example 1: {d.due_on}")  # PM-083, PM-084
		d = working_days.deadline(f.e2, "2026-12-03")
		_assert(str(d.due_date) == "2026-12-09", f"example 2 (Monday holiday): {d.due_date}")
		_assert(str(working_days.deadline(f.e1, "2026-12-10").due_date) == "2026-12-15", "8.3 Attendance Policy")
		_assert(str(working_days.deadline(f.e1, "2026-12-15").due_date) == "2026-12-18", "8.3 IT Policy")
		d3 = working_days.deadline(f.e3, "2026-12-03")
		_assert(str(d3.due_date) == "2026-12-07", f"Saturday is a working day when not on the list: {d3.due_date}")
		_assert(d.holiday_list == f.hl2 and d3.holiday_list == f.hl3, "holiday list recorded per employee")
		_assert(str(working_days.deadline(f.e1, "2026-12-06").due_date) == "2026-12-09",
		        "a Sunday trigger still starts the count the next day")

	check("6.2-6.6 / PM-079..PM-085: three working days from each employee's Holiday List", _deadline_examples)

	def _remaining():
		r = lambda today: working_days.remaining(f.e1, "2026-12-08", "2026-12-03", today=today)  # noqa: E731
		_assert((r("2026-12-03"), r("2026-12-04"), r("2026-12-05"), r("2026-12-08"), r("2026-12-09")) == (3, 3, 2, 1, 0),
		        f"remaining {[r(d) for d in ('2026-12-03', '2026-12-04', '2026-12-05', '2026-12-08', '2026-12-09')]}")

	check("18.3: Remaining Working Days count only working days", _remaining)

	# ---------------------------------------------------------------- 3: categories
	def _categories():
		_raises(lambda: _insert("Policy Category", policy_category_name=f"{f.tag} HR Policy"), frappe.DuplicateEntryError)
		inactive = _insert("Policy Category", policy_category_name=f"{f.tag} Old", is_active=0).name
		_raises(lambda: frappe.get_doc({"doctype": "Company Policy", "policy_name": "x", "company": f.company,
		                                "policy_category": inactive, "applicable_to": "All Employees"}).insert(),
		        frappe.ValidationError, "inactive")

	check("PM-005 / PM-006: duplicate category refused, inactive category not selectable", _categories)

	# ---------------------------------------------------------------- 4: drafts and publishing
	def _publish_needs_everything():
		draft = frappe.get_doc({"doctype": "Company Policy", "policy_name": f"{f.tag} Draft", "company": f.company,
		                        "applicable_to": "All Employees"}).insert()
		_assert(draft.status == "Draft", "draft")
		_raises(lambda: api.publish(draft.name), frappe.ValidationError, "Policy Category")
		_assert(not frappe.db.exists("Company Policy Version", {"policy": draft.name}), "no version from a failed publish")
		_assert(not _records(draft.name), "PM-002: a draft reaches nobody")

	check("PM-001 / PM-002: publishing needs name, company, category, date and an attachment", _publish_needs_everything)

	def _criteria_rules():
		_raises(lambda: _policy(f, "No criteria", applicable_to="Selected Employees Based on Criteria"),
		        frappe.ValidationError, "at least one")
		p = _policy(f, "All", applicable_to="All Employees", departments=[f.d_accounts])
		_assert(not p.departments, "PM-061: All Employees disregards the criteria")
		_assert(p.total_applicable_employees == 5, f"all five active employees: {p.total_applicable_employees}")

	check("PM-061 / PM-062: All Employees clears criteria; criteria mode needs one", _criteria_rules)

	def _and_or():
		crit = {"applicable_to": "Selected Employees Based on Criteria", "department": [f.d_accounts, f.d_dispatch],
		        "designation": [f.manager], "employment_type": []}
		names = {e.name for e in engine.applicable_employees(f.company, crit)}
		_assert(names == {f.e1, f.e5}, f"OR within, AND across, blank ignored: {names}")
		res = api.preview_employees(f.company, "Selected Employees Based on Criteria", employment_types=json.dumps(["Intern"]))
		_assert(res["count"] == 1 and res["rows"][0]["employee"] == f.e3, f"preview {res}")
		_assert(set(res["rows"][0]) >= {"employee", "employee_name", "company", "department", "designation",
		                                 "employment_type", "status", "email"}, "4.2.6 preview columns")

	check("PM-063..PM-068: OR within a field, AND across fields, preview and count", _and_or)

	# ---------------------------------------------------------------- 4.7: future-dated publish
	future = _policy(f, "Future", effective=add_days(nowdate(), 2))
	v_future = api.publish(future.name)

	def _future():
		v = frappe.get_doc("Company Policy Version", v_future)
		_assert(v.version == "1.0" and v.status == "Scheduled", f"{v.version} {v.status}")
		_assert(not _records(future.name), "PM-009 / PM-041: nothing before the effective date")
		a = frappe.get_doc("Policy Announcement", {"policy_version": v_future})
		_assert(a.announcement_status == "Processing" and str(a.scheduled_email_date) == nowdate() and a.sent_on,
		        f"emailed on the publish date: {a.announcement_status} {a.scheduled_email_date}")
		_assert({r.employee for r in a.recipients} == {f.e1, f.e2, f.e3, f.e4, f.e5} and all(r.email_queue for r in a.recipients),
		        "everyone it will apply to is emailed")
		_assert(str(frappe.db.get_value("Company Policy", future.name, "scheduled_email_date")) == nowdate(), "4.3 on the policy")
		msg = frappe.db.get_value("Email Queue", [r for r in a.recipients if r.employee == f.e3][0].email_queue, "message")
		for text in (notify.fmt_date(v.effective_from), notify.fmt_datetime(working_days.deadline(f.e3, v.effective_from).due_on)):
			_assert(text in msg.replace("=\n", "").replace("=\r\n", ""), f"{text} missing from the email")
		frappe.set_user(f.user[f.e3])
		_assert(not any(r["policy"] == future.name for r in api.get_my_policies()["rows"]), "not on the Policies page yet")
		_assert(not any(u["policy"] == future.name for u in api.get_attention()["updates"]), "no dashboard alert yet")

	check("4.7 / PM-009 / PM-041: a future policy is emailed on publishing, and applies from its date", _future)

	def _effective_date_moves():
		p = frappe.get_doc("Company Policy", future.name)
		p.effective_from = add_days(nowdate(), 5)
		p.save()
		new = getdate(add_days(nowdate(), 5))
		first = frappe.get_doc("Policy Announcement", {"policy_version": v_future, "announcement_type": "Announcement"})
		_assert(str(first.effective_from) == str(new) and str(first.scheduled_email_date) == nowdate(), "date moved, email date kept")
		rev = frappe.get_doc("Policy Announcement", {"policy_version": v_future, "announcement_type": "Revised Effective Date"})
		_assert({r.employee for r in rev.recipients} == {r.employee for r in first.recipients}, "everyone emailed is told the new date")
		msg = frappe.db.get_value("Email Queue", [r for r in rev.recipients if r.employee == f.e3][0].email_queue, "message")
		_assert(notify.fmt_datetime(working_days.deadline(f.e3, new).due_on) in msg.replace("=\n", "").replace("=\r\n", ""),
		        "and the new deadline")
		_assert(frappe.db.get_value("Company Policy", future.name, "policy_version") == "1.0", "PM-073: no new version")

	check("PM-044: changing the date before it is effective sends the revised date", _effective_date_moves)

	# ---------------------------------------------------------------- publish effective today
	leave = _policy(f, "Leave", mandatory=1, files=2)
	leave_at = now_datetime()
	v_leave = api.publish(leave.name)

	def _published_today():
		recs = _records(leave.name)
		_assert(set(recs) == {f.e1, f.e2, f.e3, f.e4}, f"existing employees get records, the joiner waits: {set(recs)}")
		r1 = recs[f.e1]
		_assert(r1.acknowledgement_status == "Pending" and not r1.is_read and r1.mandatory, f"{r1.acknowledgement_status}")
		_assert(r1.assignment_source == "New Policy" and r1.version == "1.0", r1.assignment_source)
		exp = working_days.deadline(f.e1, nowdate()).due_on
		_assert(get_datetime(r1.due_on) == exp, f"deadline {r1.due_on} != {exp}")
		_assert(r1.holiday_list == f.hl1 and recs[f.e3].holiday_list == f.hl3, "holiday list per employee")

	check("4.7 / 8.1 / PM-054: published on its date, records and deadlines straight away", _published_today)

	def _announcement_sent_once():
		ann = frappe.get_doc("Policy Announcement", {"policy_version": v_leave, "announcement_type": "Announcement"})
		names = {r.employee for r in ann.recipients}
		_assert(names == {f.e1, f.e2, f.e3, f.e4, f.e5}, f"announcement goes to every applicable employee: {names}")
		_assert(all(r.email_queue for r in ann.recipients), "every row queued for sending")
		queues = _queue_for(f"{f.tag.lower()}.e1@example.com", leave_at)
		_assert(len(queues) == 1, f"one email to e1: {len(queues)}")
		_assert("Company Policy Announcement" in (queues[0].message or ""), "10.2 subject/body")
		joiner = [r for r in ann.recipients if r.employee == f.e5][0]
		_assert(joiner.status == "Queued", "PM-?: the joiner is emailed although not logged in (5.3)")
		notify.queue_announcement(v_leave)
		notify.dispatch_announcements()
		_assert(len(_queue_for(f"{f.tag.lower()}.e1@example.com", leave_at)) == 1, "PM-043: no second email")

	check("5.2 / 5.3 / PM-043: announcement to all applicable, once", _announcement_sent_once)

	def _employee_page():
		frappe.set_user(f.user[f.e1])
		res = api.get_my_policies()
		row = [r for r in res["rows"] if r["policy"] == leave.name][0]
		_assert(row["status"] == "Pending" and row["color"] == "orange", f"{row['status']}")
		_assert(row["remaining_working_days"] == 3, f"remaining {row['remaining_working_days']}")
		_assert(res["cards"]["pending"] >= 1 and res["cards"]["overdue"] == 0, f"cards {res['cards']}")
		_assert(not any(r["policy"] == future.name for r in res["rows"]), "future policy not shown yet")

	check("12.1 / 12.2 / 12.4: the employee's list, status and cards", _employee_page)

	def _mark_as_read_rules():
		frappe.set_user(f.user[f.e1])
		details = api.get_policy(leave.name)
		_assert(len(details["attachments"]) == 2, "two attachments")
		_raises(lambda: api.mark_as_read(leave.name, details["policy_version"], 1), frappe.ValidationError, "open every")
		api.mark_attachment_opened(leave.name, details["attachments"][0]["id"])
		_raises(lambda: api.mark_as_read(leave.name, details["policy_version"], 1), frappe.ValidationError, "open every")
		api.mark_attachment_opened(leave.name, details["attachments"][1]["id"])
		r = _records(leave.name)[f.e1]
		_assert(not r.is_read, "PM-021: opening alone does not mark it read")
		_raises(lambda: api.mark_as_read(leave.name, details["policy_version"], 0), frappe.ValidationError, "tick")
		res = api.mark_as_read(leave.name, details["policy_version"], 1)
		_assert(res["status"] == "Acknowledged", res)
		r = _records(leave.name)[f.e1]
		_assert(r.is_read and r.acknowledgement_status == "Completed" and r.acknowledgement_source == "Employee"
		        and r.acknowledged_on, f"13.3 fields {r.acknowledgement_status} {r.acknowledgement_source}")
		api.mark_as_read(leave.name, details["policy_version"], 1)
		_assert(frappe.db.count("Policy Acknowledgement", {"employee": f.e1, "policy_version": v_leave}) == 1, "PM-023")

	check("13.3 / PM-021 / PM-022 / PM-023: Mark as Read needs every attachment and the tick", _mark_as_read_rules)

	def _attachment_access():
		frappe.set_user(f.user[f.e2])
		aid = api.get_policy(leave.name)["attachments"][0]["id"]
		api.attachment(leave.name, aid)
		got = frappe.local.response.filecontent
		_assert(got == PDF, f"employee gets the file: {type(got).__name__} {len(got or '')} vs {len(PDF)} {got[:40]!r}")
		frappe.set_user(f.user[f.e5])
		_raises(lambda: api.attachment(leave.name, aid), frappe.PermissionError)
		_raises(lambda: api.get_policy(leave.name), frappe.PermissionError)
		files = frappe.get_all("File", filters={"attached_to_doctype": "Company Policy Version",
		                                        "attached_to_name": v_leave}, pluck="is_private")
		_assert(files and all(files), "PM-011: version files are private")

	check("PM-011 / PM-066 / PM-078: attachments only for employees the policy applies to", _attachment_access)

	def _records_locked():
		name = _records(leave.name)[f.e2].name
		doc = frappe.get_doc("Policy Acknowledgement", name)
		doc.is_read = 1
		_raises(lambda: doc.save(ignore_permissions=True), frappe.ValidationError, "maintained by the system")
		v = frappe.get_doc("Company Policy Version", v_leave)
		v.description = "changed"
		_raises(lambda: v.save(ignore_permissions=True), frappe.ValidationError)

	check("PM-033 / PM-096: acknowledgement records and versions cannot be edited", _records_locked)

	def _content_locked():
		p = frappe.get_doc("Company Policy", leave.name)
		p.description = "<p>new text</p>"
		_raises(lambda: p.save(), frappe.ValidationError, "Update Policy")

	check("14.1: published content is locked until Update Policy", _content_locked)

	# ---------------------------------------------------------------- 14: versions
	def _update_without_change():
		api.start_update(leave.name)
		_raises(lambda: api.publish(leave.name), frappe.ValidationError, "nothing")
		api.cancel_update(leave.name)
		_assert(not frappe.db.get_value("Company Policy", leave.name, "update_in_progress"), "cancelled")

	check("14.1: an update with no content change makes no version", _update_without_change)

	def _update_now():
		api.start_update(leave.name)
		p = frappe.get_doc("Company Policy", leave.name)
		p.description = "<p>Leave policy v2</p>"
		p.effective_from = nowdate()
		p.save()
		v2 = api.publish(leave.name)
		v = frappe.get_doc("Company Policy Version", v2)
		_assert(v.version == "2.0" and v.status == "Active", f"{v.version} {v.status}")
		_assert(frappe.db.get_value("Company Policy Version", v_leave, "status") == "Superseded", "v1 superseded")
		old = {r.employee: r for r in frappe.get_all("Policy Acknowledgement", filters={"policy_version": v_leave},
		                                             fields=["*"])}
		_assert(old[f.e1].is_read and old[f.e1].acknowledgement_status == "Completed" and not old[f.e1].is_current,
		        "PM-025: e1's acknowledgement of 1.0 kept")
		_assert(old[f.e2].acknowledgement_status == "Superseded" and not old[f.e2].is_current, "14.4: e2's 1.0 superseded")
		new = _records(leave.name)
		_assert(new[f.e1].policy_version == v2 and not new[f.e1].is_read and new[f.e1].is_update, "PM-024 fresh ack")
		_assert(new[f.e1].assignment_source == "Policy Update", new[f.e1].assignment_source)
		frappe.set_user(f.user[f.e1])
		row = [r for r in api.get_my_policies()["rows"] if r["policy"] == leave.name][0]
		_assert(row["status"] == "Updated" and row["color"] == "blue" and row["version"] == "2.0", f"{row['status']}")
		frappe.set_user("Administrator")
		f.v_leave2 = v2

	check("8.2 / 14.3 / 14.4 / PM-024 / PM-025: Update Policy publishes 2.0 and asks again", _update_now)

	def _stale_version_refused():
		frappe.set_user(f.user[f.e1])
		_raises(lambda: api.mark_as_read(leave.name, v_leave, 1), frappe.ValidationError, "newer version")

	check("PM-037: acknowledging an old version is refused", _stale_version_refused)

	def _future_update_keeps_current():
		api.start_update(leave.name)
		p = frappe.get_doc("Company Policy", leave.name)
		p.description = "<p>Leave policy v3</p>"
		p.effective_from = add_days(nowdate(), 3)
		p.save()
		v3 = api.publish(leave.name)
		_assert(frappe.db.get_value("Company Policy Version", v3, "status") == "Scheduled", "3.0 waits")
		_assert(_records(leave.name)[f.e2].policy_version == f.v_leave2, "PM-057: 2.0 stays applicable")
		f.v_leave3 = v3

	check("14.5 / PM-057: a future-dated update does not replace the current version early", _future_update_keeps_current)

	# ---------------------------------------------------------------- 4.2.8: criteria change
	crit = _policy(f, "Accounts only", applicable_to="Selected Employees Based on Criteria",
	               departments=[f.d_accounts], mandatory=1)
	v_crit = api.publish(crit.name)

	def _criteria_change():
		_assert(set(_records(crit.name)) == {f.e1, f.e4}, f"accounts: {set(_records(crit.name))}")
		p = frappe.get_doc("Company Policy", crit.name)
		p.set("departments", [{"department": f.d_dispatch}])
		before = frappe.db.count("Email Queue")
		p.save()
		recs = _records(crit.name)
		_assert(set(recs) == {f.e2}, f"now dispatch only: {set(recs)}")
		_assert(recs[f.e2].assignment_source == "Assignment Criteria Update", recs[f.e2].assignment_source)
		gone = frappe.db.get_value("Policy Acknowledgement", {"employee": f.e1, "policy_version": v_crit},
		                           ["acknowledgement_status", "is_current"], as_dict=True)
		_assert(gone.acknowledgement_status == "No Longer Applicable" and not gone.is_current, "PM-071 kept, not current")
		_assert(frappe.db.get_value("Company Policy", crit.name, "policy_version") == "1.0", "PM-073: no new version")
		_assert(frappe.db.count("Email Queue") > before, "10.4: newly applicable employee emailed")

	check("4.2.8 / PM-071..PM-073: criteria change assigns and removes, no version", _criteria_change)

	def _employee_moves():
		emp = frappe.get_doc("Employee", f.e4)
		emp.department = f.d_dispatch
		emp.flags.ignore_mandatory = True
		emp.flags.ignore_validate = True
		emp.flags.ignore_permissions = True
		emp.save()
		r = _records(crit.name).get(f.e4)
		_assert(r and r.assignment_source == "Department Change" and r.acknowledgement_status == "Pending",
		        f"4.2.7 department change: {r and r.assignment_source}")
		emp.reload()
		emp.status = "Left"
		emp.relieving_date = nowdate()
		emp.flags.ignore_mandatory = True
		emp.flags.ignore_validate = True
		emp.save()
		_assert(f.e4 not in _records(crit.name) and f.e4 not in _records(leave.name), "PM-077: a leaver has none")

	check("4.2.7 / PM-069 / PM-077: employee changes re-evaluate policies", _employee_moves)

	def _back_to_acknowledged():
		frappe.set_user(f.user[f.e2])
		d = api.get_policy(crit.name)
		for a in d["attachments"]:
			api.mark_attachment_opened(crit.name, a["id"])
		api.mark_as_read(crit.name, d["policy_version"], 1)
		frappe.set_user("Administrator")
		p = frappe.get_doc("Company Policy", crit.name)
		p.set("departments", [{"department": f.d_accounts}])
		p.save()
		p.reload()
		p.set("departments", [{"department": f.d_dispatch}])
		p.save()
		r = _records(crit.name)[f.e2]
		_assert(r.is_read and r.acknowledgement_status == "Completed", "PM-074: earlier acknowledgement kept")

	check("4.2.7 / PM-074: applicable again to an acknowledged version, no new acknowledgement", _back_to_acknowledged)

	# ---------------------------------------------------------------- emailed on publishing, once
	def _emailed_once():
		p = _policy(f, "Early", effective=add_days(nowdate(), 1), applicable_to="Selected Employees Based on Criteria",
		            departments=[f.d_accounts], mandatory=1)
		email = lambda n: f"{f.tag.lower()}.e{n}@example.com"  # noqa: E731
		since = now_datetime()
		v = api.publish(p.name)
		_assert(len(_queue_for(email(1), since)) == 1 and not _queue_for(email(3), since), "accounts emailed on publishing")
		# HR widens the criteria before the date: only the people added are emailed
		p = frappe.get_doc("Company Policy", p.name)
		p.applicable_to = "All Employees"
		p.save()
		_assert(len(_queue_for(email(1), since)) == 1 and len(_queue_for(email(3), since)) == 1, "only the added people")
		# hidden and shown again: nobody is emailed twice
		ann = {"policy_version": v, "announcement_type": "Announcement"}
		for r in frappe.get_doc("Policy Announcement", ann).recipients:
			frappe.db.set_value("Policy Announcement Recipient", r.name, "status", "Sent")
		for show in (0, 1):
			p = frappe.get_doc("Company Policy", p.name)
			p.show_to_employees = show
			p.save()
		_assert(len(_queue_for(email(3), since)) == 1, "shown again: no second email")
		# one person missed at publishing is emailed on the effective date, the others are not
		doc = frappe.get_doc("Policy Announcement", ann)
		frappe.db.delete("Policy Announcement Recipient", {"name": [r for r in doc.recipients if r.employee == f.e2][0].name})
		frappe.db.set_value("Company Policy Version", v, "effective_from", nowdate())
		day = now_datetime()
		jobs.run_daily()
		_assert(len(_queue_for(email(2), day)) == 1, "new to the policy since publishing: emailed")
		_assert(not _queue_for(email(1), day) and not _queue_for(email(3), day), "no second email on the effective date")
		rec = _records(p.name)[f.e3]
		_assert(rec.acknowledgement_status == "Pending" and get_datetime(rec.due_on) == working_days.deadline(f.e3, nowdate()).due_on,
		        "record and deadline from the effective date")

	check("Email on the publish date, once per employee; records from the effective date", _emailed_once)

	# ---------------------------------------------------------------- non-mandatory and same day
	def _publish_unsent(*names):
		"""Published before the initial rollout: no email goes out, so it waits for the date."""
		frappe.db.set_single_value("Policy Settings", "initial_rollout_completed", 0)
		try:
			for n in names:
				api.publish(n)
		finally:
			frappe.db.set_single_value("Policy Settings", "initial_rollout_completed", 1)

	def _same_day_consolidated():
		a = _policy(f, "Travel", effective=add_days(nowdate(), 1), mandatory=0)
		b = _policy(f, "IT", effective=add_days(nowdate(), 1), mandatory=1)
		before = now_datetime()
		_publish_unsent(a.name, b.name)
		_assert(not _queue_for(f"{f.tag.lower()}.e3@example.com", before), "nothing is sent before the rollout")
		for p in (a, b):
			v = frappe.db.get_value("Company Policy", p.name, "latest_version")
			frappe.db.set_value("Company Policy Version", v, "effective_from", nowdate())
		since = now_datetime()
		jobs.run_daily()
		q = _queue_for(f"{f.tag.lower()}.e3@example.com", since)
		_assert(len(q) == 1, f"PM-046: one email for two policies, got {len(q)}")
		msg = frappe.db.get_value("Email Queue", q[0].name, "message")
		_assert(f"{f.tag} Travel" in msg and f"{f.tag} IT" in msg, "both policies in the table")
		_assert("Not Required" in msg, "non-mandatory shows Not Required")
		recs = _records(a.name)
		_assert(recs[f.e3].acknowledgement_status == "Not Required" and not recs[f.e3].due_on, "PM-087 no deadline")
		frappe.set_user(f.user[f.e3])
		row = [r for r in api.get_my_policies()["rows"] if r["policy"] == a.name][0]
		_assert(row["status"] == "Unread" and row["color"] == "gray", row["status"])
		f.travel = a.name

	check("5.5 / PM-046 / PM-087: same-day policies in one email; non-mandatory is Unread", _same_day_consolidated)

	def _dashboard():
		frappe.set_user(f.user[f.e3])
		att = api.get_attention()
		names = {u["policy"] for u in att["updates"]}
		_assert(leave.name in names, f"pending mandatory on the dashboard: {names}")
		_assert(f.travel not in names, "PM-?: non-mandatory never on the dashboard (8.4)")
		_assert(att["onboarding"] is None, "no onboarding section for an existing employee")

	check("8.4 / 18.5: Policy Updates lists only pending mandatory policies", _dashboard)

	# ---------------------------------------------------------------- overdue
	def _overdue():
		r = _records(leave.name)[f.e3]
		frappe.db.set_value("Policy Acknowledgement", r.name, "due_on", add_days(now_datetime(), -1))
		since = now_datetime()
		notify.process_overdue()
		r = frappe.get_doc("Policy Acknowledgement", r.name)
		_assert(r.acknowledgement_status == "Overdue" and r.employee_overdue_email_sent_on and r.hr_overdue_email_sent_on,
		        f"PM-019: {r.acknowledgement_status}")
		emp_mail = _queue_for(f"{f.tag.lower()}.e3@example.com", since)
		_assert(emp_mail, "employee overdue email")
		count = frappe.db.count("Email Queue", {"creation": [">=", since]})
		notify.process_overdue()
		_assert(frappe.db.count("Email Queue", {"creation": [">=", since]}) == count, "PM-030: no duplicate overdue emails")
		frappe.set_user(f.user[f.e3])
		row = [x for x in api.get_my_policies()["rows"] if x["policy"] == leave.name][0]
		_assert(row["status"] == "Overdue" and row["rank"] == 1, "PM-090 Overdue over Updated, sorted first")

	check("7.6 / 8.6 / PM-019 / PM-030 / PM-034 / PM-090: overdue once, to employee and HR", _overdue)

	# ---------------------------------------------------------------- 7: first login
	def _first_login():
		frappe.db.set_value("Policy Acknowledgement", {"employee": f.e3}, "is_read", 0)
		before = frappe.db.count("Email Queue")
		recs = engine._first_login(f.user[f.e5])
		emp = frappe.db.get_value("Employee", f.e5, ["custom_first_erp_login", "custom_policy_employee_type"], as_dict=True)
		_assert(emp.custom_first_erp_login and emp.custom_policy_employee_type == "New Joiner", "7.1 recorded")
		mine = frappe.get_all("Policy Acknowledgement", filters={"employee": f.e5, "is_current": 1}, fields=["*"])
		_assert(mine and all(r.mandatory and r.onboarding and r.assignment_source == "First ERP Login" for r in mine),
		        "PM-012: everything mandatory at onboarding")
		travel = [r for r in mine if r.policy == f.travel]
		_assert(travel and travel[0].acknowledgement_status == "Pending", "non-mandatory policy too (4.6)")
		_assert(frappe.db.count("Email Queue") > before, "10.3 onboarding email")
		first = emp.custom_first_erp_login
		engine._first_login(f.user[f.e5])
		_assert(frappe.db.get_value("Employee", f.e5, "custom_first_erp_login") == first, "PM-014 not reset")
		frappe.set_user(f.user[f.e5])
		att = api.get_attention()
		_assert(att["onboarding"] and att["onboarding"]["status"] == "Pending" and att["onboarding"]["total"] == len(mine),
		        f"7.3 onboarding section {att['onboarding']}")

	check("7.1 / 7.3 / PM-012..PM-014: first login assigns everything with a deadline", _first_login)

	# ---------------------------------------------------------------- hide / deactivate
	def _hide_and_deactivate():
		p = frappe.get_doc("Company Policy", f.travel)
		p.show_to_employees = 0
		p.save()
		_assert(not _records(f.travel), "PM-036: hidden, nothing applicable")
		frappe.set_user(f.user[f.e3])
		_assert(not any(r["policy"] == f.travel for r in api.get_my_policies()["rows"]), "PM-002: hidden not listed")
		frappe.set_user("Administrator")
		api.deactivate(future.name)
		_assert(frappe.db.get_value("Company Policy", future.name, "status") == "Inactive", "inactive")
		_assert(frappe.db.get_value("Policy Announcement", {"policy_version": v_future}, "announcement_status") == "Cancelled",
		        "PM-051: waiting emails cancelled")
		_raises(lambda: frappe.get_doc("Company Policy", future.name).save(), frappe.ValidationError, "inactive")

	check("PM-032 / PM-036 / PM-051: hidden and inactive policies stop everything", _hide_and_deactivate)

	def _withdraw_waiting_email():
		x = _policy(f, "Withdrawn", effective=add_days(nowdate(), 1))
		y = _policy(f, "Kept", effective=add_days(nowdate(), 1))
		_publish_unsent(x.name, y.name)
		for p in (x, y):
			frappe.db.set_value("Company Policy Version", frappe.db.get_value("Company Policy", p.name, "latest_version"),
			                    "effective_from", nowdate())
		since = now_datetime()
		jobs.run_daily()
		email = f"{f.tag.lower()}.e3@example.com"
		q = _queue_for(email, since)
		_assert(len(q) == 1, f"one consolidated email first, got {len(q)}")
		api.deactivate(x.name)
		_assert(not frappe.db.exists("Email Queue", q[0].name), "the waiting email is withdrawn")
		vx = frappe.db.get_value("Company Policy", x.name, "latest_version")
		ann_x = frappe.db.get_value("Policy Announcement", {"policy_version": vx}, ["name", "announcement_status"], as_dict=True)
		statuses = set(frappe.get_all("Policy Announcement Recipient", filters={"parent": ann_x.name}, pluck="status"))
		_assert(statuses == {"Cancelled"} and ann_x.announcement_status == "Cancelled",
		        f"deactivated policy: {statuses} {ann_x.announcement_status}")
		again = _queue_for(email, since)
		_assert(len(again) == 1, f"the other policy goes again, got {len(again)}")
		msg = frappe.db.get_value("Email Queue", again[0].name, "message")
		_assert(f"{f.tag} Kept" in msg and f"{f.tag} Withdrawn" not in msg, "only the policy still live")

	check("PM-032 / 5.5: an email still waiting is withdrawn; the other policies in it go again", _withdraw_waiting_email)

	def _revised_date():
		p = frappe.get_doc("Company Policy", crit.name)
		old = p.effective_from
		p.effective_from = add_days(nowdate(), -1)
		p.save()
		rev = frappe.get_all("Policy Announcement", filters={"policy": crit.name, "announcement_type": "Revised Effective Date"},
		                     fields=["name", "previous_effective_from", "effective_from"])
		_assert(rev and str(rev[0].previous_effective_from) == str(old), f"PM-055 revised announcement {rev}")
		_assert(frappe.db.count("Policy Announcement", {"policy": crit.name}) == 2, "both kept (5.7)")

	check("5.7 / PM-055: a moved date after sending tells the employees", _revised_date)

	def _retry_failed():
		ann = frappe.get_doc("Policy Announcement", {"policy_version": v_crit, "announcement_type": "Announcement"})
		row = [r for r in ann.recipients if r.email_queue][0]
		frappe.db.set_value("Email Queue", row.email_queue, "status", "Error")
		other = [r for r in ann.recipients if r.name != row.name and r.email_queue]
		for o in other:
			frappe.db.set_value("Email Queue", o.email_queue, "status", "Sent")
		notify.refresh_email_statuses()
		r = frappe.db.get_value("Policy Announcement Recipient", row.name, ["status", "retries", "email_queue"], as_dict=True)
		_assert(r.retries == 1, f"PM-049 retried: {r}")
		for o in other:
			_assert(frappe.db.get_value("Policy Announcement Recipient", o.name, "status") == "Sent", "sent rows untouched")

	check("5.6 / PM-049: failed emails retried, sent ones not resent", _retry_failed)

	# ---------------------------------------------------------------- 9: rollout
	def _rollout():
		from alpinos.policy_management import rollout

		frappe.db.set_single_value("Policy Settings", "initial_rollout_completed", 0)
		g = _policy(f, "Code of Conduct", mandatory=1)
		n = _policy(f, "Guidelines", mandatory=0)
		since = now_datetime()
		api.publish(g.name)
		api.publish(n.name)
		_assert(not _records(g.name), "before the rollout publishing assigns nothing")
		res = rollout.run()
		_assert(res["records"] >= 2, res)
		rg, rn = _records(g.name)[f.e1], _records(n.name)[f.e1]
		_assert(rg.is_read and rg.acknowledgement_status == "Completed" and rg.acknowledgement_source == "System – Initial Rollout"
		        and not rg.acknowledged_on, "PM-026 / PM-027 mandatory")
		_assert(rn.is_read and rn.acknowledgement_status == "Not Required", "non-mandatory Read")
		_assert(not _queue_for(f"{f.tag.lower()}.e1@example.com", since), "PM-028: no email")
		frappe.set_user(f.user[f.e1])
		rows = {r["policy"]: r for r in api.get_my_policies()["rows"]}
		_assert(rows[g.name]["status"] == "Acknowledged" and rows[n.name]["status"] == "Read"
		        and rows[g.name]["acknowledged_on"] is None, "9.1 statuses, no false timestamp")
		_assert(not any(u["policy"] in (g.name, n.name) for u in api.get_attention()["updates"]), "no dashboard alert")
		frappe.set_user("Administrator")
		_raises(rollout.run, frappe.ValidationError, "already")

	check("9 / PM-026..PM-028: the initial rollout marks read silently, once", _rollout)
