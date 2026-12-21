"""Employee Policy Management: emails and announcement history (spec sections 5 and 10).

Every email is automatic; there is no send or retry button anywhere (PM-039, PM-052).
Announcements: each version has one "Announcement" record, sent on the day the policy is
PUBLISHED (Alpino, 17 Dec 2026; the spec had the Effective From date, 5.2 / PM-038). The
acknowledgement record, its deadline and the dashboard alert still start on the Effective From
date, and the email gives that date and that deadline (PM-099). On the effective date only
people who became applicable after the publishing are emailed. Queued recipients are sent
together, one email per employee (5.5, PM-046). Each recipient row keeps its own
status; failed ones are retried, after checking the policy still applies to them (5.6, PM-049).
UAT subjects get their "UAT – " prefix from alpinos.email_subject_prefix (PM-056).
"""

import html
from urllib.parse import quote

import frappe
from frappe import _
from frappe.utils import cint, formatdate, get_datetime, get_url, getdate, now_datetime

from alpinos.policy_management import engine, working_days

MAX_RETRIES = 3
BRAND = "#005c2a"
SENT = "Sent"
ACTIVE_STATES = ("Processing", "Sent", "Partially Sent", "Failed")
UNSENT_STATES = ("Scheduled", "Not Scheduled", "Cancelled")


# ------------------------------------------------------------------------------- formatting
def _e(value):
	return html.escape(str(value if value is not None else ""))


def brand_color(company):
	color = None
	if company and frappe.db.has_column("Company", "custom_switcher_color"):
		color = frappe.db.get_value("Company", company, "custom_switcher_color")
	return color or BRAND


def fmt_date(value):
	return formatdate(value, "dd-MM-yyyy") if value else ""


def fmt_datetime(value):
	if not value:
		return ""
	value = get_datetime(value)
	return f"{fmt_date(value)}, {value.strftime('%I:%M %p').lstrip('0')}"


def overdue_by(due_on, now=None):
	seconds = int((get_datetime(now or now_datetime()) - get_datetime(due_on)).total_seconds())
	if seconds <= 0:
		return ""
	days, rest = divmod(seconds, 86400)
	hours = rest // 3600
	parts = []
	if days:
		parts.append(f"{days} day" + ("s" if days != 1 else ""))
	if hours or not days:
		parts.append(f"{hours} hour" + ("s" if hours != 1 else ""))
	return " ".join(parts)


def link(path):
	return get_url(path)


def policies_link():
	return link("/app/my-policies")


def policy_link(policy):
	return link(f"/app/policy-details/{quote(policy)}")


def report_link(employee):
	return link(f"/app/query-report/Policy Acknowledgement Report?employee={quote(employee)}")


def _table(headers, rows):
	th = "".join(
		f'<th style="text-align:left;padding:7px 9px;border:1px solid #d9dee3;background:#f3f5f7">{_e(h)}</th>'
		for h in headers
	)
	body = "".join(
		"<tr>" + "".join(f'<td style="padding:7px 9px;border:1px solid #d9dee3">{_e(c)}</td>' for c in row) + "</tr>"
		for row in rows
	)
	return (f'<table style="border-collapse:collapse;width:100%;font-size:13px;margin:8px 0 14px">'
	        f"<thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>")


def _pairs(pairs):
	return _table(["Particular", "Details"], pairs)


def _button(label, url, color):
	return (f'<p style="margin:16px 0"><a href="{_e(url)}" style="background:{color};color:#ffffff;'
	        f'padding:9px 16px;border-radius:6px;text-decoration:none;font-weight:bold">{_e(label)}</a></p>')


def _p(text):
	return f'<p style="margin:0 0 12px">{_e(text)}</p>'


def _layout(company, parts):
	color = brand_color(company)
	body = "".join(parts)
	return (f'<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.5;color:#1f2933;'
	        f'max-width:720px;border-top:4px solid {color};padding-top:12px">{body}</div>')


def _send(email, subject, message, reference_doctype, reference_name):
	if not email:
		return None
	queue = frappe.sendmail(
		recipients=[email],
		subject=subject,
		message=message,
		reference_doctype=reference_doctype,
		reference_name=reference_name,
		delayed=True,
		# Policy emails are compliance notices: no unsubscribe link that would silence them.
		add_unsubscribe_link=0,
	)
	return getattr(queue, "name", None)


# ------------------------------------------------------------------------ HR recipients
def hr_team(company):
	"""10.6 "HR Team": enabled users with HR Manager or HR User who work in the company."""
	users = frappe.db.sql_list(
		"""select distinct u.name from `tabUser` u
		join `tabHas Role` r on r.parent = u.name and r.parenttype = 'User'
		where u.enabled = 1 and u.user_type = 'System User' and u.name not in ('Administrator', 'Guest')
			and r.role in ('HR Manager', 'HR User')"""
	)
	try:
		from alpinos.company_scope.helpers import filter_recipients

		users = filter_recipients(users, company=company)
	except Exception:
		pass
	emails = []
	for user in sorted(users):
		email = frappe.db.get_value("User", user, "email")
		if email and email not in emails:
			emails.append(email)
	return emails


# ------------------------------------------------------------------------ announcements
def _announcement(version_name, create=True):
	name = frappe.db.get_value("Policy Announcement",
	                           {"policy_version": version_name, "announcement_type": "Announcement"}, "name")
	if name or not create:
		return name
	v = frappe.db.get_value("Company Policy Version", version_name,
	                        ["policy", "policy_name", "version", "company", "effective_from"], as_dict=True)
	doc = frappe.get_doc({
		"doctype": "Policy Announcement",
		"policy": v.policy,
		"policy_name": v.policy_name,
		"policy_version": version_name,
		"version": v.version,
		"company": v.company,
		"announcement_type": "Announcement",
		"effective_from": v.effective_from,
		"scheduled_email_date": v.effective_from,
		"announcement_status": "Scheduled",
		"sent_by": "System",
	})
	doc.flags.policy_engine = True
	with engine._bypass():
		doc.insert(ignore_permissions=True)
	return doc.name


def set_announcement_status(version_name, status):
	name = _announcement(version_name, create=status not in ("Not Scheduled", "Cancelled"))
	if name:
		frappe.db.set_value("Policy Announcement", name, "announcement_status", status)
	frappe.db.set_value("Company Policy Version", version_name, "announcement_status", status)
	policy = frappe.db.get_value("Company Policy Version", version_name, "policy")
	refresh_policy_announcement(policy)


def schedule_announcement(version_name):
	"""Publish: the email is due today. Before the initial rollout nothing is sent, so there it
	waits for the Effective From date."""
	name = _announcement(version_name)
	status = frappe.db.get_value("Policy Announcement", name, "announcement_status")
	if status in UNSENT_STATES:
		effective = frappe.db.get_value("Company Policy Version", version_name, "effective_from")
		email_date = getdate(now_datetime()) if engine.rollout_done() else effective
		frappe.db.set_value("Policy Announcement", name, {"announcement_status": "Scheduled",
		                                                  "scheduled_email_date": email_date,
		                                                  "effective_from": effective})
		frappe.db.set_value("Company Policy Version", version_name, {"announcement_status": "Scheduled",
		                                                             "scheduled_email_date": email_date})
	return name


def announce(version_name):
	"""Email a published version that is not effective yet, to everyone it will apply to and who
	has not been emailed about it. A version that is already effective goes out with its records."""
	if frappe.db.get_value("Company Policy Version", version_name, "status") != "Scheduled":
		return
	schedule_announcement(version_name)
	if engine.rollout_done():
		queue_announcement(version_name)
		dispatch_announcements()


def queue_announcement(version_name):
	"""On publishing, and again when the version becomes applicable: every applicable active
	employee is queued once (PM-043), so the second pass only adds people new to the policy.
	Joiners who have not logged in are included (5.3: whether or not they have logged in)."""
	version = frappe.get_doc("Company Policy Version", version_name)
	policy = frappe.get_doc("Company Policy", version.policy)
	name = _announcement(version_name)
	doc = frappe.get_doc("Policy Announcement", name)
	have = {r.employee for r in doc.recipients if r.status != "Cancelled"}
	for emp in engine.applicable_employees(policy.company, engine.criteria_of(policy)):
		if emp.name in have:
			continue
		email = engine.employee_email(emp)
		doc.append("recipients", {
			"employee": emp.name,
			"employee_name": emp.employee_name,
			"email": email,
			"status": "Queued" if email else "Skipped",
			"error": None if email else _("No email address on the Employee or its user"),
		})
	doc.announcement_status = "Processing"
	doc.flags.policy_engine = True
	with engine._bypass():
		doc.save(ignore_permissions=True)
	_recount(name)


def _eligible(employee, version_name, cache):
	"""5.6 / 5.4: checked again right before sending or retrying."""
	key = version_name
	if key not in cache:
		v = frappe.db.get_value("Company Policy Version", version_name, ["status", "policy"], as_dict=True)
		policy = frappe.get_doc("Company Policy", v.policy)
		ok = v.status in ("Active", "Scheduled") and engine.is_live(policy)
		cache[key] = (ok, policy)
	ok, policy = cache[key]
	if not ok:
		return False
	return bool(engine.applicable_employees(policy.company, engine.criteria_of(policy), [employee]))


def dispatch_announcements():
	"""Send every queued announcement row: one email per employee for all their policies."""
	rows = frappe.db.sql(
		"""select r.name, r.parent, r.employee, r.email, a.policy_version
		from `tabPolicy Announcement Recipient` r
		join `tabPolicy Announcement` a on a.name = r.parent
		where r.status = 'Queued' and ifnull(r.email_queue, '') = '' and a.announcement_type = 'Announcement'
		order by a.effective_from, a.creation""",
		as_dict=True,
	)
	if not rows:
		return
	by_employee = {}
	for r in rows:
		by_employee.setdefault(r.employee, []).append(r)
	cache = {}
	touched = set()
	for employee, items in by_employee.items():
		keep = []
		for r in items:
			touched.add(r.parent)
			if _eligible(employee, r.policy_version, cache):
				keep.append(r)
			else:
				frappe.db.set_value("Policy Announcement Recipient", r.name,
				                    {"status": "Cancelled", "error": _("No longer applicable when the email was due")})
		if not keep:
			continue
		queue = _send_announcement(employee, keep)
		now = now_datetime()
		for r in keep:
			frappe.db.set_value("Policy Announcement Recipient", r.name, {"email_queue": queue, "sent_on": now})
	for name in touched:
		if not frappe.db.get_value("Policy Announcement", name, "sent_on"):
			frappe.db.set_value("Policy Announcement", name, {"sent_on": now_datetime(), "sent_by": "System"})
		_recount(name)


def _expected_deadline(employee, effective_from):
	"""The deadline the record will get once the policy is effective (emailed before that)."""
	start = max(getdate(effective_from), getdate(now_datetime()))
	return fmt_datetime(working_days.deadline(employee, start).due_on)


def _announcement_rows(employee, version_names):
	emp = engine.employee_row(employee)
	out = []
	for version_name in version_names:
		v = frappe.db.get_value("Company Policy Version", version_name,
		                        ["policy", "policy_name", "policy_category", "version", "effective_from", "company"],
		                        as_dict=True)
		record = frappe.db.get_value("Policy Acknowledgement", {"employee": employee, "policy_version": version_name},
		                             ["mandatory", "due_on", "is_read"], as_dict=True)
		if record:
			mandatory = cint(record.mandatory) and not cint(record.is_read)
			due = fmt_datetime(record.due_on) if mandatory and record.due_on else "Not Required"
		elif engine.needs_onboarding(emp):
			mandatory, due = 1, "Within three working days of your first ERP login"
		else:
			mandatory = cint(frappe.db.get_value("Company Policy", v.policy, "mandatory_acknowledgement"))
			due = _expected_deadline(employee, v.effective_from) if mandatory else "Not Required"
		out.append((v, bool(mandatory), due))
	return emp, out


def _send_announcement(employee, rows):
	emp, items = _announcement_rows(employee, [r.policy_version for r in rows])
	company = items[0][0].company
	color = brand_color(company)
	effective = min(getdate(v.effective_from) for v, _m, _d in items)
	any_mandatory = any(m for _v, m, _d in items)
	parts = [
		_p(f"Dear {emp.employee_name},"),
		_p("We would like to inform you that the following company policies have been introduced or updated "
		   "and are applicable from the respective effective dates mentioned below."),
		'<p style="margin:0"><b>Policy Details:</b></p>',
		_table(
			["Policy Name", "Policy Category", "Version", "Effective From", "Mandatory Acknowledgement",
			 "Acknowledgement Deadline"],
			[(v.policy_name, v.policy_category, v.version, fmt_date(v.effective_from), "Yes" if m else "No", d)
			 for v, m, d in items],
		),
		_p("You are requested to familiarize yourself with the applicable policies and ensure compliance from "
		   "their respective effective dates."),
	]
	if any_mandatory:
		parts.append(_p("Policies requiring mandatory acknowledgement must be read and acknowledged within three "
		                "working days of becoming applicable, excluding holidays and weekly offs as per your "
		                "assigned Holiday List."))
	parts += [
		_p("The policy documents are available in Alpino HRMS from their respective effective dates."),
		'<p style="margin:0 0 12px"><b>Navigation:</b> Alpino HRMS → Policies</p>',
		_button("View Company Policies", policies_link(), color),
		_p("For any queries or clarification regarding the policies, kindly contact the HR Team."),
		'<p style="margin:0">Regards,<br>HR Team<br>Alpino Group</p>',
	]
	subject = f"Company Policy Announcement – Effective From {fmt_date(effective)}"
	return _send(rows[0].email, subject, _layout(company, parts), "Company Policy Version", rows[0].policy_version)


def _recount(name):
	doc = frappe.get_doc("Policy Announcement", name)
	rows = [r for r in doc.recipients if r.status != "Cancelled"]
	total = len(rows)
	sent = sum(1 for r in rows if r.status == SENT)
	failed = sum(1 for r in rows if r.status in ("Failed", "Skipped"))
	waiting = any(r.status == "Queued" for r in rows)
	status = doc.announcement_status
	if doc.recipients or status == "Processing":
		if waiting:
			status = "Processing"
		elif not total and doc.recipients:
			status = "Cancelled"  # every email withdrawn before it went out
		elif total and sent == total:
			status = "Sent"
		elif sent:
			status = "Partially Sent"
		elif total:
			status = "Failed"
		else:
			status = "Sent"
	frappe.db.set_value("Policy Announcement", name, {"total_recipients": total, "successful_emails": sent,
	                                                  "failed_emails": failed, "announcement_status": status})
	if doc.announcement_type == "Announcement":
		frappe.db.set_value("Company Policy Version", doc.policy_version, {
			"announcement_status": status, "total_recipients": total, "successful_emails": sent,
			"failed_emails": failed, "announcement_sent_on": doc.sent_on or (now_datetime() if sent else None),
			"announcement_sent_by": "System" if doc.sent_on or sent else None,
		})
		refresh_policy_announcement(doc.policy)


def refresh_policy_announcement(policy):
	"""The policy's read-only Email Notification Details follow its latest version (4.3)."""
	if not policy:
		return
	latest = frappe.db.get_value("Company Policy", policy, "latest_version")
	fields = ["scheduled_email_date", "announcement_status", "announcement_sent_on", "announcement_sent_by",
	          "total_recipients", "successful_emails", "failed_emails"]
	values = dict.fromkeys(fields)
	values["announcement_status"] = "Not Scheduled"
	if latest:
		values.update(frappe.db.get_value("Company Policy Version", latest, fields, as_dict=True) or {})
	frappe.db.set_value("Company Policy", policy, values, update_modified=False)


def stop_announcements(policy):
	"""PM-032 / PM-036: a deactivated or hidden policy sends nothing more. Rows not yet sent are
	cancelled, and an email still waiting in the Email Queue is withdrawn; if that email also
	carried other policies (5.5), those go again in the next consolidated email without this one.
	Emails the mail server already has are left to finish, and counted as they end."""
	rows = frappe.db.sql(
		"""select r.name, r.parent, r.email_queue
		from `tabPolicy Announcement Recipient` r
		join `tabPolicy Announcement` a on a.name = r.parent
		where a.policy = %s and r.status = 'Queued'""",
		policy,
		as_dict=True,
	)
	ours = {r.name for r in rows}
	touched, again = set(), False
	for r in rows:
		if r.email_queue:
			queue_status = frappe.db.get_value("Email Queue", r.email_queue, "status")
			if queue_status and queue_status != "Not Sent":
				continue
			if queue_status == "Not Sent":
				for other in frappe.get_all("Policy Announcement Recipient",
				                            filters={"email_queue": r.email_queue, "status": "Queued"},
				                            fields=["name", "parent"]):
					if other.name not in ours:
						frappe.db.set_value("Policy Announcement Recipient", other.name, "email_queue", None)
						touched.add(other.parent)
						again = True
				frappe.db.delete("Email Queue Recipient", {"parent": r.email_queue})
				frappe.db.delete("Email Queue", {"name": r.email_queue})
		frappe.db.set_value("Policy Announcement Recipient", r.name, {"status": "Cancelled", "email_queue": None})
		touched.add(r.parent)
	for name in touched:
		_recount(name)
	if again:
		dispatch_announcements()


def refresh_email_statuses():
	"""Hourly: read what the Email Queue did with each queued row, and retry failures."""
	rows = frappe.db.sql(
		"""select r.name, r.parent, r.email_queue, r.retries, q.status as queue_status, q.error
		from `tabPolicy Announcement Recipient` r
		left join `tabEmail Queue` q on q.name = r.email_queue
		where r.status = 'Queued' and ifnull(r.email_queue, '') != ''""",
		as_dict=True,
	)
	touched = set()
	for r in rows:
		if r.queue_status == "Sent":
			# a retry that went through no longer carries the earlier failure
			frappe.db.set_value("Policy Announcement Recipient", r.name, {"status": SENT, "error": None})
		elif r.queue_status in ("Error", "Expired", "Partially Errored") or r.queue_status is None:
			if cint(r.retries) < MAX_RETRIES:
				# Only this row goes again; dispatch re-checks that the policy still applies.
				frappe.db.set_value("Policy Announcement Recipient", r.name,
				                    {"email_queue": None, "retries": cint(r.retries) + 1,
				                     "error": (r.error or "")[:500] or _("Email could not be sent")})
			else:
				frappe.db.set_value("Policy Announcement Recipient", r.name,
				                    {"status": "Failed", "error": (r.error or "")[:500] or _("Email could not be sent")})
		else:
			continue
		touched.add(r.parent)
	for name in touched:
		_recount(name)
	dispatch_announcements()


def revised_effective_date(version_name, old_date, new_date):
	"""5.7 / PM-055: the effective date moved after the announcement went out."""
	original = _announcement(version_name, create=False)
	if not original:
		return
	sent = [r for r in frappe.get_doc("Policy Announcement", original).recipients if r.status in (SENT, "Queued")]
	if not sent:
		return
	v = frappe.get_doc("Company Policy Version", version_name)
	doc = frappe.get_doc({
		"doctype": "Policy Announcement",
		"policy": v.policy, "policy_name": v.policy_name, "policy_version": v.name, "version": v.version,
		"company": v.company, "announcement_type": "Revised Effective Date", "effective_from": new_date,
		"previous_effective_from": old_date, "scheduled_email_date": getdate(now_datetime()),
		"announcement_status": "Processing", "sent_on": now_datetime(), "sent_by": "System",
	})
	cache = {}
	color = brand_color(v.company)
	# Not effective yet: the deadline in the first email moves along with the date.
	mandatory = v.status == "Scheduled" and cint(
		frappe.db.get_value("Company Policy", v.policy, "mandatory_acknowledgement"))
	for r in sent:
		if not _eligible(r.employee, v.name, cache):
			continue
		deadline = []
		if mandatory and not engine.needs_onboarding(engine.employee_row(r.employee)):
			deadline = [("Acknowledgement Deadline", _expected_deadline(r.employee, new_date))]
		parts = [
			_p(f"Dear {r.employee_name},"),
			_p("The effective date of the following company policy has been revised."),
			_pairs([
				("Policy Name", v.policy_name), ("Policy Category", v.policy_category or ""),
				("Policy Version", v.version), ("Previous Effective From", fmt_date(old_date)),
				("Revised Effective From", fmt_date(new_date)),
			] + deadline),
			_button("View Company Policies", policies_link(), color),
			'<p style="margin:0">Regards,<br>HR Team<br>Alpino Group</p>',
		]
		queue = _send(r.email, f"Company Policy Announcement – Revised Effective From {fmt_date(new_date)}",
		              _layout(v.company, parts), "Company Policy Version", v.name)
		doc.append("recipients", {"employee": r.employee, "employee_name": r.employee_name, "email": r.email,
		                          "status": "Queued" if queue else "Failed", "email_queue": queue,
		                          "sent_on": now_datetime()})
	doc.flags.policy_engine = True
	with engine._bypass():
		doc.insert(ignore_permissions=True)
	_recount(doc.name)


# -------------------------------------------------------------------- acknowledgement emails
def newly_applicable(version_name, employees):
	"""10.4: an existing employee became applicable through their own details or the criteria.
	Not sent again when an announcement for this version already reached them."""
	if not employees:
		return
	v = frappe.get_doc("Company Policy Version", version_name)
	announced = set(frappe.db.sql_list(
		"""select r.employee from `tabPolicy Announcement Recipient` r
		join `tabPolicy Announcement` a on a.name = r.parent
		where a.policy_version = %s and a.announcement_type = 'Announcement' and r.status in ('Queued', 'Sent')""",
		version_name,
	))
	color = brand_color(v.company)
	for emp in employees:
		if emp.name in announced:
			continue
		record = frappe.db.get_value("Policy Acknowledgement", {"employee": emp.name, "policy_version": v.name},
		                             ["mandatory", "due_on", "assigned_on", "is_read"], as_dict=True)
		if not record or cint(record.is_read):
			continue
		mandatory = cint(record.mandatory)
		pairs = [("Policy Name", v.policy_name), ("Policy Category", v.policy_category or ""),
		         ("Policy Version", v.version), ("Effective From", fmt_date(v.effective_from)),
		         ("Policy Assigned On", fmt_date(record.assigned_on))]
		if mandatory:
			pairs.append(("Acknowledgement Deadline", fmt_datetime(record.due_on)))
		parts = [
			_p(f"Dear {emp.employee_name},"),
			_p("The following company policy is now applicable to you and available in Alpino HRMS."),
			'<p style="margin:0"><b>Policy Details:</b></p>',
			_pairs(pairs),
		]
		if mandatory:
			parts.append(_p("Kindly review and acknowledge the policy within the specified three-working-day timeline."))
			parts.append(_button("View & Acknowledge Policy", policy_link(v.policy), color))
			subject = f"Action Required – Company Policy Acknowledgement – {v.policy_name}"
		else:
			parts.append(_button("View Policy", policy_link(v.policy), color))
			subject = f"Company Policy – {v.policy_name}"
		parts.append('<p style="margin:0">Regards,<br>HR Team</p>')
		_send(engine.employee_email(emp), subject, _layout(v.company, parts), "Company Policy Version", v.name)


def onboarding_email(employee, login_on):
	"""10.3: sent once, at the first ERP login."""
	emp = engine.employee_row(employee)
	rows = engine.live_records(employee, {"onboarding": 1})
	if not rows:
		return
	pending = [r for r in rows if not cint(r.is_read)]
	deadline = max((r.due_on for r in rows if r.due_on), default=None)
	color = brand_color(emp.company)
	parts = [
		_p(f"Dear {emp.employee_name},"),
		_p("As part of your onboarding process, you are required to read and acknowledge all applicable company "
		   "policies available in Alpino HRMS."),
		'<p style="margin:0"><b>Acknowledgement Details:</b></p>',
		_pairs([("Total Applicable Policies", len(rows)), ("Pending Policies", len(pending)),
		        ("First ERP Login", fmt_datetime(login_on)), ("Acknowledgement Deadline", fmt_datetime(deadline))]),
		_p("Kindly complete your policy acknowledgement within three working days, excluding holidays and weekly "
		   "offs as per your assigned Holiday List."),
		_p("You can access the policies through your Employee Attendance Dashboard or by navigating to "
		   "Alpino HRMS → Policies."),
		_button("View & Complete Policies", policies_link(), color),
		'<p style="margin:0">Regards,<br>HR Team</p>',
	]
	_send(engine.employee_email(emp), "Action Required – Mandatory Company Policy Acknowledgement",
	      _layout(emp.company, parts), "Employee", employee)


def process_overdue(now=None):
	"""PM-019 / PM-034: past the deadline -> Overdue, and one email to the employee and one to HR
	per employee; a record is emailed once (PM-030)."""
	now = get_datetime(now or now_datetime())
	due = frappe.db.sql(
		"""select pa.name from `tabPolicy Acknowledgement` pa
		join `tabCompany Policy` p on p.name = pa.policy
		join `tabCompany Policy Version` v on v.name = pa.policy_version
		where pa.is_current = 1 and pa.mandatory = 1 and pa.is_read = 0 and pa.acknowledgement_status = 'Pending'
			and pa.due_on < %s and p.status = 'Published' and p.show_to_employees = 1 and v.status = 'Active'""",
		now,
	)
	for (name,) in due:
		frappe.db.set_value("Policy Acknowledgement", name, {"acknowledgement_status": "Overdue", "status_changed_on": now})

	overdue = frappe.db.sql(
		"""select pa.name, pa.employee, pa.policy_name, pa.version, pa.assigned_on, pa.due_on, pa.onboarding,
			pa.employee_overdue_email_sent_on, pa.hr_overdue_email_sent_on, pa.company
		from `tabPolicy Acknowledgement` pa
		join `tabCompany Policy` p on p.name = pa.policy
		join `tabCompany Policy Version` v on v.name = pa.policy_version
		where pa.is_current = 1 and pa.mandatory = 1 and pa.is_read = 0 and pa.acknowledgement_status = 'Overdue'
			and p.status = 'Published' and p.show_to_employees = 1 and v.status = 'Active'
		order by pa.due_on""",
		as_dict=True,
	)
	by_employee = {}
	for r in overdue:
		by_employee.setdefault(r.employee, []).append(r)
	for employee, rows in by_employee.items():
		emp = engine.employee_row(employee)
		if not emp or emp.status != "Active":
			continue
		table = _table(["Policy Name", "Version", "Assigned On", "Due Date & Time", "Overdue By"],
		               [(r.policy_name, r.version, fmt_date(r.assigned_on), fmt_datetime(r.due_on), overdue_by(r.due_on, now))
		                for r in rows])
		color = brand_color(emp.company)
		if any(not r.employee_overdue_email_sent_on for r in rows):
			email = engine.employee_email(emp)
			if email:
				parts = [
					_p(f"Dear {emp.employee_name},"),
					_p("Your mandatory policy acknowledgement is pending beyond the specified three-working-day "
					   "completion timeline."),
					'<p style="margin:0"><b>Pending Policy Details:</b></p>', table,
					_p("Kindly log into the ERP and complete your pending policy acknowledgements at the earliest."),
					_button("View Pending Policies", policies_link(), color),
					'<p style="margin:0">Regards,<br>HR Team</p>',
				]
				_send(email, "Overdue – Mandatory Policy Acknowledgement Pending", _layout(emp.company, parts),
				      "Employee", employee)
				for r in rows:
					if not r.employee_overdue_email_sent_on:
						frappe.db.set_value("Policy Acknowledgement", r.name, "employee_overdue_email_sent_on", now)
		if any(not r.hr_overdue_email_sent_on for r in rows):
			team = hr_team(emp.company)
			if team:
				_send_hr_overdue(emp, rows, table, team, color)
				for r in rows:
					if not r.hr_overdue_email_sent_on:
						frappe.db.set_value("Policy Acknowledgement", r.name, "hr_overdue_email_sent_on", now)


def _send_hr_overdue(emp, rows, table, team, color):
	manager = frappe.db.get_value("Employee", emp.reports_to, "employee_name") if emp.reports_to else ""
	employee_type = engine.NEW_JOINER if any(cint(r.onboarding) for r in rows) else engine.EXISTING
	parts = [
		_p("Dear HR Team,"),
		_p("The following employee has not completed the mandatory policy acknowledgement within the specified "
		   "three-working-day timeline."),
		'<p style="margin:0"><b>Employee Details:</b></p>',
		_pairs([("Employee ID", emp.name), ("Employee Name", emp.employee_name), ("Company", emp.company),
		        ("Department", emp.department or ""), ("Designation", emp.designation or ""),
		        ("Employment Type", emp.employment_type or ""), ("Reporting Manager", manager or ""),
		        ("Employee Type", employee_type)]),
		'<p style="margin:0"><b>Pending Policy Details:</b></p>', table,
		_p("Kindly follow up with the employee to ensure that all pending policy acknowledgements are completed "
		   "at the earliest."),
		_button("View Policy Acknowledgement Report", report_link(emp.name), color),
		'<p style="margin:0">Regards,<br>Alpino HRMS</p>',
	]
	message = _layout(emp.company, parts)
	subject = f"Employee Policy Acknowledgement Overdue – {emp.employee_name}"
	for email in team:
		# One email per HR recipient: no one sees the other addresses (10.7).
		_send(email, subject, message, "Employee", emp.name)
