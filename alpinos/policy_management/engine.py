"""Employee Policy Management: the rules (spec sections 4 to 9 and 14).

Records
  Company Policy           HR's policy (Draft / Published / Inactive) and its assignment criteria.
  Company Policy Version   what was published: 1.0, 2.0 ... with its own content, attachments
                           and effective date (Scheduled -> Active -> Superseded, or Inactive /
                           Cancelled). Employees only ever see a version, never HR's working copy.
  Policy Acknowledgement   one per employee and version: Is Read, Acknowledgement Status,
                           deadline, sources. `is_current` marks the record that is applicable
                           now; older and no-longer-applicable ones stay for history.

Every write here is the system's (`flags.policy_engine`), so HR and employees cannot edit
acknowledgement records or versions by hand (PM-033, PM-096).
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, getdate, now_datetime, nowdate

from alpinos.policy_management import working_days

ALL = "All Employees"
CRITERIA = "Selected Employees Based on Criteria"

#: (Company Policy table, Employee field, label)
CRITERIA_FIELDS = (
	("departments", "department", "Department"),
	("designations", "designation", "Designation"),
	("employment_types", "employment_type", "Employment Type"),
)

#: Employee changes that re-evaluate policies, in the order the Assignment Source is chosen.
CHANGE_SOURCES = (
	("company", "Company Change"),
	("department", "Department Change"),
	("designation", "Designation Change"),
	("employment_type", "Employment Type Change"),
)

ROLLOUT_SOURCE = "System – Initial Rollout"
EXISTING = "Existing Employee"
NEW_JOINER = "New Joiner"

EMPLOYEE_FIELDS = (
	"name", "employee_name", "company", "department", "designation", "employment_type", "status",
	"user_id", "prefered_email", "company_email", "personal_email", "reports_to", "date_of_joining",
	"custom_first_erp_login", "custom_policy_employee_type",
)


# ------------------------------------------------------------------------------------ helpers
def _bypass():
	from alpinos.company_scope import bypass

	return bypass("policy management")


def rollout_done():
	return cint(frappe.db.get_single_value("Policy Settings", "initial_rollout_completed"))


def _set(doctype, name, values):
	frappe.db.set_value(doctype, name, values, update_modified=True)


def criteria_of(doc):
	"""{applicable_to, department: [...], designation: [...], employment_type: [...]} from a
	Company Policy, or from the unsaved values the form sends (rows or plain names)."""
	applicable_to = doc.get("applicable_to") or ALL
	out = {"applicable_to": applicable_to}
	for table, field, _label in CRITERIA_FIELDS:
		values = []
		for row in doc.get(table) or []:
			value = row if isinstance(row, str) else row.get(field)
			if value:
				values.append(value)
		out[field] = sorted(set(values)) if applicable_to == CRITERIA else []
	return out


def criteria_text(crit):
	if crit["applicable_to"] == ALL:
		return ALL
	parts = []
	for _table, field, label in CRITERIA_FIELDS:
		if crit.get(field):
			parts.append(f"{label}: {', '.join(crit[field])}")
	return "; ".join(parts)


def applicable_employees(company, crit, employees=None):
	"""Active employees of the company matching the criteria: any value within a field (OR),
	every filled field (AND); blank fields do not restrict (4.2.4, PM-063 to PM-065)."""
	if not company:
		return []
	filters = {"company": company, "status": "Active"}
	for _table, field, _label in CRITERIA_FIELDS:
		if crit.get(field):
			filters[field] = ["in", crit[field]]
	if employees is not None:
		employees = list(employees)
		if not employees:
			return []
		filters["name"] = ["in", employees]
	return frappe.get_all("Employee", filters=filters, fields=list(EMPLOYEE_FIELDS), order_by="employee_name asc")


def employee_row(employee):
	return frappe.db.get_value("Employee", employee, list(EMPLOYEE_FIELDS), as_dict=True)


def needs_onboarding(emp):
	"""A joiner who has not logged in yet: their policies are assigned at the first ERP login
	(7.1), with the deadline counted from that login, not from the effective date."""
	return emp.get("custom_policy_employee_type") != EXISTING and not emp.get("custom_first_erp_login")


def employee_email(emp):
	email = emp.get("prefered_email") or emp.get("company_email")
	if not email and emp.get("user_id"):
		email = frappe.db.get_value("User", emp.user_id, "email")
	return email or emp.get("personal_email") or None


def is_live(policy):
	return policy.status == "Published" and cint(policy.show_to_employees)


# --------------------------------------------------------------------------- record writes
def _deadline_values(emp_name, trigger, mandatory, cal=None, now=None):
	now = get_datetime(now or now_datetime())
	if not mandatory:
		return {
			"due_date": None,
			"due_on": None,
			"holiday_list": working_days.holiday_list_on(emp_name, getdate(trigger), cal),
			"acknowledgement_status": "Not Required",
		}
	d = working_days.deadline(emp_name, trigger, cal)
	return {
		"due_date": d.due_date,
		"due_on": d.due_on,
		"holiday_list": d.holiday_list,
		"acknowledgement_status": "Overdue" if now > d.due_on else "Pending",
	}


def _insert_record(values):
	doc = frappe.get_doc(dict(doctype="Policy Acknowledgement", **values))
	doc.flags.policy_engine = True
	with _bypass():
		doc.insert(ignore_permissions=True)
	return doc


def _close_current(filters, status="No Longer Applicable", keep_read=False):
	"""Take records out of the applicable set. Read ones keep their acknowledgement for history
	when `keep_read`; the rest take `status`."""
	now = now_datetime()
	for r in frappe.get_all("Policy Acknowledgement", filters=dict(filters, is_current=1),
	                        fields=["name", "is_read", "acknowledgement_status"]):
		values = {"is_current": 0, "status_changed_on": now}
		if not (keep_read and r.is_read):
			values["acknowledgement_status"] = status
		_set("Policy Acknowledgement", r.name, values)


def _supersede_others(policy, employee, keep_version):
	"""14.4: the earlier version's pending record is Superseded once a newer one applies."""
	now = now_datetime()
	for r in frappe.get_all(
		"Policy Acknowledgement",
		filters={"policy": policy, "employee": employee, "is_current": 1, "policy_version": ["!=", keep_version]},
		fields=["name", "is_read"],
	):
		values = {"is_current": 0, "status_changed_on": now}
		if not r.is_read:
			values["acknowledgement_status"] = "Superseded"
		_set("Policy Acknowledgement", r.name, values)


def _had_earlier_version(policy, employee, version_no):
	return bool(frappe.db.sql(
		"""select 1 from `tabPolicy Acknowledgement` pa
		join `tabCompany Policy Version` v on v.name = pa.policy_version
		where pa.policy = %s and pa.employee = %s and v.version_no < %s limit 1""",
		(policy, employee, version_no),
	))


def assign(policy, version, emp, source, when=None, onboarding=False, cal=None):
	"""Make the employee's record for this version applicable. Returns (record name, created)."""
	when = get_datetime(when or now_datetime())
	mandatory = 1 if onboarding else cint(policy.mandatory_acknowledgement)
	existing = frappe.db.get_value(
		"Policy Acknowledgement", {"employee": emp.name, "policy_version": version.name},
		["name", "is_current", "is_read", "onboarding"], as_dict=True,
	)
	_supersede_others(policy.name, emp.name, version.name)
	if existing and existing.is_current and not onboarding:
		return existing.name, False

	if existing:
		# Applicable again (or onboarding a record made before the first login): a version they
		# already acknowledged stays acknowledged (4.2.7, PM-074); otherwise a fresh deadline.
		values = {"is_current": 1, "assignment_source": source, "status_changed_on": when,
		          "mandatory": mandatory, "onboarding": 1 if onboarding else existing.onboarding}
		if existing.is_read:
			values["acknowledgement_status"] = "Completed" if mandatory else "Not Required"
		else:
			values.update(_deadline_values(emp.name, when, mandatory, cal, when))
			values["assigned_on"] = when
		_set("Policy Acknowledgement", existing.name, values)
		return existing.name, not existing.is_current

	values = {
		"employee": emp.name,
		"employee_name": emp.employee_name,
		"company": version.company,
		"policy": policy.name,
		"policy_name": version.policy_name,
		"policy_category": policy.policy_category,
		"policy_version": version.name,
		"version": version.version,
		"effective_from": version.effective_from,
		"assigned_on": when,
		"assignment_source": source,
		"onboarding": 1 if onboarding else 0,
		"is_update": 1 if _had_earlier_version(policy.name, emp.name, version.version_no) else 0,
		"mandatory": mandatory,
		"is_read": 0,
		"is_current": 1,
		"status_changed_on": when,
	}
	values.update(_deadline_values(emp.name, when, mandatory, cal, when))
	return _insert_record(values).name, True


def sync_version(version_name, source, employees=None, when=None):
	"""Bring a version's applicable records in line with who it applies to now.

	Returns (added, removed): employee rows newly assigned, and employee ids taken off. Only
	an Active version of a live policy has applicable employees; joiners still to log in are
	left to their first login (7.1)."""
	if not rollout_done():
		return [], []
	version = frappe.get_doc("Company Policy Version", version_name)
	policy = frappe.get_doc("Company Policy", version.policy)
	live = is_live(policy) and version.status == "Active"
	applicable = {}
	if live:
		for emp in applicable_employees(policy.company, criteria_of(policy), employees):
			applicable[emp.name] = emp

	when = get_datetime(when or now_datetime())
	cal = working_days.calendar_for(list(applicable), getdate(when)) if applicable else None
	added = []
	for emp in applicable.values():
		if needs_onboarding(emp):
			continue
		_name, created = assign(policy, version, emp, source, when, cal=cal)
		if created:
			added.append(emp)

	filters = {"policy_version": version.name, "is_current": 1}
	if employees is not None:
		filters["employee"] = ["in", list(employees) or [""]]
	removed = []
	for r in frappe.get_all("Policy Acknowledgement", filters=filters, fields=["name", "employee"]):
		if r.employee not in applicable:
			_close_current({"name": r.name})
			removed.append(r.employee)
	return added, removed


# --------------------------------------------------------------------------------- versions
def _file_for(url):
	"""The File behind an attachment URL. Identical uploads share one URL, any of them will do."""
	rows = frappe.get_all("File", filters={"file_url": url}, fields=["name", "file_name", "content_hash"], limit=1)
	return rows[0] if rows else None


def private_copy(file_name_or_doc, file_name, doctype, docname):
	"""A private File holding the same bytes, attached to doctype/docname."""
	src = frappe.get_doc("File", file_name_or_doc) if isinstance(file_name_or_doc, str) else file_name_or_doc
	content = src.get_content(encodings=[])  # raw bytes: a decoded PDF would not survive re-encoding
	copy = frappe.get_doc({
		"doctype": "File",
		"file_name": file_name or src.file_name,
		"content": content,
		"is_private": 1,
		"attached_to_doctype": doctype,
		"attached_to_name": docname,
	})
	copy.flags.ignore_permissions = True
	copy.insert(ignore_permissions=True)
	return copy


def _snapshot_attachments(policy, version_name):
	"""Copy every attachment into a private file of the version, so later updates never change
	what an earlier version showed (14.2) and only the policy APIs can serve it (PM-011)."""
	rows = []
	for row in policy.attachments:
		source = _file_for(row.attachment)
		if not source:
			frappe.throw(_("Attachment {0} could not be found. Please upload it again.").format(row.attachment))
		name = row.file_name or source.file_name or ""
		copy = private_copy(source.name, name, "Company Policy Version", version_name)
		rows.append({
			"file_name": name,
			"file_url": copy.file_url,
			"file": copy.name,
			"is_pdf": 1 if name.lower().endswith(".pdf") else 0,
		})
	return rows


def _content_signature(description, attachment_names):
	text = frappe.utils.strip_html_tags(description or "")
	return (" ".join(text.split()), tuple(sorted(attachment_names)))


def content_changed(policy):
	"""14.1: only content or attachments make a new version."""
	if not policy.latest_version:
		return True
	latest = frappe.get_doc("Company Policy Version", policy.latest_version)
	current_files = []
	for row in policy.attachments:
		f = _file_for(row.attachment) or {}
		current_files.append(f.get("content_hash") or row.attachment)
	published_files = [frappe.db.get_value("File", a.file, "content_hash") or a.file_url for a in latest.attachments]
	return _content_signature(policy.description, current_files) != _content_signature(latest.description, published_files)


def validate_for_publish(policy):
	"""PM-001: Policy Name, Company, Policy Category, Effective From and an attachment."""
	missing = []
	for field, label in (("policy_name", _("Policy Name")), ("company", _("Company")),
	                     ("policy_category", _("Policy Category")), ("effective_from", _("Effective From"))):
		if not policy.get(field):
			missing.append(label)
	if not policy.attachments:
		missing.append(_("at least one attachment"))
	if missing:
		frappe.throw(_("Please fill {0} before publishing.").format(", ".join(missing)), title=_("Cannot Publish"))
	if policy.applicable_to == CRITERIA and not any(criteria_of(policy)[f] for _t, f, _l in CRITERIA_FIELDS):
		frappe.throw(_("Select at least one Department, Designation or Employment Type."))


def publish(policy_name):
	"""Publish Policy (first time) or publish the update in progress as the next version."""
	policy = frappe.get_doc("Company Policy", policy_name)
	if policy.status == "Inactive":
		frappe.throw(_("An inactive policy cannot be published."))
	if policy.status == "Published" and not cint(policy.update_in_progress):
		frappe.throw(_("This policy is already published. Use Update Policy to publish a new version."))
	validate_for_publish(policy)
	if policy.status == "Published" and not content_changed(policy):
		frappe.throw(
			_("Nothing in the policy content or attachments has changed, so there is no new version to "
			  "publish. Assignment, visibility and effective date changes are saved without one."),
			title=_("No New Version"),
		)

	now = now_datetime()
	number = cint(policy.version_count) + 1
	crit = criteria_of(policy)
	version = frappe.get_doc({
		"doctype": "Company Policy Version",
		"policy": policy.name,
		"policy_name": policy.policy_name,
		"company": policy.company,
		"policy_category": policy.policy_category,
		"version_no": number,
		"version": f"{number}.0",
		"status": "Scheduled",
		"effective_from": policy.effective_from,
		"published_on": now,
		"published_by": frappe.session.user,
		"description": policy.description,
		"applicable_to": crit["applicable_to"],
		"criteria": criteria_text(crit),
		"announcement_status": "Not Scheduled",
	})
	version.flags.policy_engine = True
	with _bypass():
		version.insert(ignore_permissions=True)
		for row in _snapshot_attachments(policy, version.name):
			version.append("attachments", row)
		version.flags.policy_engine = True
		version.save(ignore_permissions=True)

	# A newer publication replaces a version that never became applicable (14.5).
	for older in frappe.get_all("Company Policy Version",
	                            filters={"policy": policy.name, "status": "Scheduled", "name": ["!=", version.name]},
	                            pluck="name"):
		_set("Company Policy Version", older, {"status": "Cancelled"})
		_cancel_announcements({"policy_version": older})

	_set("Company Policy", policy.name, {
		"status": "Published",
		"policy_version": version.version,
		"published_on": now,
		"published_by": frappe.session.user,
		"latest_version": version.name,
		"version_count": number,
		"update_in_progress": 0,
	})

	from alpinos.policy_management import notify

	live = is_live(frappe._dict(status="Published", show_to_employees=policy.show_to_employees))
	if getdate(version.effective_from) <= getdate(nowdate()):
		if live:
			notify.schedule_announcement(version.name)
		activate_version(version.name)
		notify.dispatch_announcements()
	elif live:
		notify.announce(version.name)  # emailed on publishing; applicable from its date
	notify.refresh_policy_announcement(policy.name)
	return version.name


def activate_version(version_name, when=None):
	"""The version's Effective From has come (4.7): it replaces the previous version, its records
	are created, and anyone not emailed when it was published is queued."""
	from alpinos.policy_management import notify

	version = frappe.get_doc("Company Policy Version", version_name)
	if version.status != "Scheduled":
		return
	policy = frappe.get_doc("Company Policy", version.policy)
	if policy.status != "Published":
		return
	when = get_datetime(when or now_datetime())
	previous = policy.current_version
	if previous and previous != version.name:
		_set("Company Policy Version", previous, {"status": "Superseded", "superseded_on": when})
	_set("Company Policy Version", version.name, {"status": "Active", "activated_on": when})
	_set("Company Policy", policy.name, {"current_version": version.name})

	if not rollout_done():
		# Before the initial rollout nothing is announced: the rollout marks these read (9.3).
		notify.set_announcement_status(version.name, "Not Scheduled")
		return
	source = "Policy Update" if previous else "New Policy"
	sync_version(version.name, source, when=when)
	# Records of earlier versions for people the new version no longer reaches.
	for r in frappe.get_all("Policy Acknowledgement",
	                        filters={"policy": policy.name, "is_current": 1, "policy_version": ["!=", version.name]},
	                        fields=["name", "is_read"]):
		values = {"is_current": 0, "status_changed_on": when}
		if not r.is_read:
			values["acknowledgement_status"] = "Superseded"
		_set("Policy Acknowledgement", r.name, values)
	if is_live(policy):
		notify.queue_announcement(version.name)
	else:
		notify.set_announcement_status(version.name, "Cancelled")


def _cancel_announcements(filters):
	for name in frappe.get_all("Policy Announcement",
	                           filters=dict(filters, announcement_status=["in", ["Scheduled", "Not Scheduled"]]),
	                           pluck="name"):
		_set("Policy Announcement", name, {"announcement_status": "Cancelled"})
	if filters.get("policy_version"):
		status = frappe.db.get_value("Company Policy Version", filters["policy_version"], "announcement_status")
		if status in ("Scheduled", "Not Scheduled"):
			_set("Company Policy Version", filters["policy_version"], {"announcement_status": "Cancelled"})


# ------------------------------------------------------------------------- HR actions
def start_update(policy_name):
	policy = frappe.get_doc("Company Policy", policy_name)
	if policy.status != "Published":
		frappe.throw(_("Only a published policy can be updated."))
	_set("Company Policy", policy.name, {"update_in_progress": 1})


def cancel_update(policy_name):
	"""Put the content back as the latest published version has it."""
	policy = frappe.get_doc("Company Policy", policy_name)
	if not cint(policy.update_in_progress) or not policy.latest_version:
		return
	latest = frappe.get_doc("Company Policy Version", policy.latest_version)
	policy.description = latest.description
	policy.effective_from = latest.effective_from
	policy.set("attachments", [])
	for a in latest.attachments:
		policy.append("attachments", {"attachment": a.file_url, "file_name": a.file_name})
	policy.update_in_progress = 0
	policy.flags.policy_engine = True
	policy.save(ignore_permissions=True)


def deactivate(policy_name):
	"""Deactivate Policy: off the employee list, no more acknowledgements or reminders, history
	kept (PM-032)."""
	policy = frappe.get_doc("Company Policy", policy_name)
	if policy.status == "Inactive":
		return
	now = now_datetime()
	for v in frappe.get_all("Company Policy Version",
	                        filters={"policy": policy.name, "status": ["in", ["Scheduled", "Active"]]}, pluck="name"):
		_set("Company Policy Version", v, {"status": "Inactive"})
		_cancel_announcements({"policy_version": v})
	from alpinos.policy_management import notify

	notify.stop_announcements(policy.name)
	_close_current({"policy": policy.name}, keep_read=False)
	_set("Company Policy", policy.name, {"status": "Inactive", "update_in_progress": 0})
	frappe.get_doc({
		"doctype": "Comment", "comment_type": "Info", "reference_doctype": "Company Policy",
		"reference_name": policy.name, "content": _("Policy deactivated on {0}").format(frappe.format(now, "Datetime")),
	}).insert(ignore_permissions=True)
	notify.refresh_policy_announcement(policy.name)


def apply_changes(policy, before):
	"""A published policy saved by HR: administrative changes that need no new version (14.1).
	Visibility, assignment criteria, the mandatory flag and the effective date take effect at
	once; names and categories are carried to the versions and records."""
	from alpinos.policy_management import notify

	if policy.status != "Published" or not before:
		return
	changed = lambda field: (before.get(field) or None) != (policy.get(field) or None)  # noqa: E731

	if changed("policy_name"):
		for doctype in ("Company Policy Version", "Policy Acknowledgement", "Policy Announcement"):
			frappe.db.sql(f"update `tab{doctype}` set policy_name = %s where policy = %s", (policy.policy_name, policy.name))
	if changed("policy_category"):
		for doctype in ("Company Policy Version", "Policy Acknowledgement"):
			frappe.db.sql(f"update `tab{doctype}` set policy_category = %s where policy = %s",
			              (policy.policy_category, policy.name))

	if changed("effective_from") and not cint(policy.update_in_progress) and policy.latest_version:
		change_effective_date(policy, policy.latest_version, before.get("effective_from"))

	current = frappe.db.get_value("Company Policy", policy.name, "current_version")
	crit_changed = json.dumps(criteria_of(policy), sort_keys=True) != json.dumps(criteria_of(before), sort_keys=True)

	if changed("show_to_employees"):
		if not cint(policy.show_to_employees):
			# Hidden: no alerts, no emails; pending ones are no longer applicable (PM-036).
			_close_current({"policy": policy.name})
			_cancel_announcements({"policy": policy.name})
			notify.stop_announcements(policy.name)
		elif current:
			sent = frappe.db.exists("Policy Announcement", {
				"policy_version": current, "announcement_type": "Announcement",
				"announcement_status": ["in", ["Processing", "Sent", "Partially Sent", "Failed"]]})
			if sent:
				added, _removed = sync_version(current, "Assignment Criteria Update")
				notify.newly_applicable(current, added)
			else:
				version_no = frappe.db.get_value("Company Policy Version", current, "version_no")
				sync_version(current, "Policy Update" if cint(version_no) > 1 else "New Policy")
				notify.schedule_announcement(current)
				notify.queue_announcement(current)
				notify.dispatch_announcements()
	elif crit_changed and current and cint(policy.show_to_employees):
		added, _removed = sync_version(current, "Assignment Criteria Update")
		notify.newly_applicable(current, added)
	# A published version still waiting for its date: email whoever it now reaches for the first time.
	latest = policy.latest_version
	if (changed("show_to_employees") or crit_changed) and cint(policy.show_to_employees) and latest and latest != current:
		notify.announce(latest)

	if changed("mandatory_acknowledgement") and current:
		apply_mandatory(policy, current)
	notify.refresh_policy_announcement(policy.name)


def apply_mandatory(policy, version_name, when=None):
	"""Mandatory Acknowledgement switched on a live version: unread records get a deadline from
	today, or lose it. Onboarding records stay mandatory (4.6)."""
	when = get_datetime(when or now_datetime())
	mandatory = cint(policy.mandatory_acknowledgement)
	rows = frappe.get_all("Policy Acknowledgement",
	                      filters={"policy_version": version_name, "is_current": 1, "onboarding": 0},
	                      fields=["name", "employee", "is_read", "mandatory"])
	cal = working_days.calendar_for({r.employee for r in rows}, getdate(when)) if rows else None
	for r in rows:
		if cint(r.mandatory) == mandatory:
			continue
		values = {"mandatory": mandatory, "status_changed_on": when}
		if r.is_read:
			values["acknowledgement_status"] = "Completed" if mandatory else "Not Required"
		else:
			values.update(_deadline_values(r.employee, when, mandatory, cal, when))
			values["assigned_on"] = when
		_set("Policy Acknowledgement", r.name, values)


def change_effective_date(policy, version_name, old_date):
	"""4.7 / 5.3 / 5.7: an unsent announcement carries the new date; once sent, employees are told
	about the revised date, also when the policy was not effective yet."""
	from alpinos.policy_management import notify

	version = frappe.get_doc("Company Policy Version", version_name)
	new_date = getdate(policy.effective_from)
	if version.status == "Scheduled":
		_set("Company Policy Version", version.name, {"effective_from": new_date})
		for a in frappe.get_all("Policy Announcement",
		                        filters={"policy_version": version.name, "announcement_type": "Announcement"},
		                        fields=["name", "announcement_status"]):
			_set("Policy Announcement", a.name, {"effective_from": new_date})
			if a.announcement_status in notify.UNSENT_STATES and not rollout_done():
				_set("Policy Announcement", a.name, {"scheduled_email_date": new_date})
				_set("Company Policy Version", version.name, {"scheduled_email_date": new_date})
		notify.revised_effective_date(version.name, old_date, new_date)
		if new_date <= getdate(nowdate()):
			activate_version(version.name)
			notify.dispatch_announcements()
	elif version.status == "Active":
		_set("Company Policy Version", version.name, {"effective_from": new_date})
		frappe.db.sql("update `tabPolicy Acknowledgement` set effective_from = %s where policy_version = %s",
		              (new_date, version.name))
		notify.revised_effective_date(version.name, old_date, new_date)


# ------------------------------------------------------------------------ employees
def on_employee_update(doc, method=None):
	"""Employee saved: a change of company, department, designation, employment type or status
	re-evaluates the policies (4.2.7). Never stops the Employee from saving."""
	try:
		_employee_changed(doc)
	except Exception:
		if frappe.flags.policy_raise:
			raise
		frappe.log_error(title=f"Policy re-evaluation failed for {doc.name}")


def _employee_changed(doc):
	before = doc.get_doc_before_save()
	if not before or not rollout_done():
		return
	fields = [f for f, _s in CHANGE_SOURCES] + ["status"]
	changed = [f for f in fields if (doc.get(f) or None) != (before.get(f) or None)]
	if not changed:
		return
	if doc.status != "Active":
		_close_current({"employee": doc.name})
		return
	emp = employee_row(doc.name)
	if needs_onboarding(emp):
		return
	source = next((s for f, s in CHANGE_SOURCES if f in changed), "New Policy")
	versions = set(frappe.get_all("Company Policy", filters={"status": "Published", "company": doc.company,
	                                                         "current_version": ["is", "set"]},
	                              pluck="current_version"))
	versions |= set(frappe.get_all("Policy Acknowledgement", filters={"employee": doc.name, "is_current": 1},
	                               pluck="policy_version"))
	from alpinos.policy_management import notify

	for version in sorted(versions):
		added, _removed = sync_version(version, source, employees=[doc.name])
		notify.newly_applicable(version, added)


def on_session_creation(login_manager=None):
	"""7.1: the first successful ERP login is recorded once; a joiner's applicable policies are
	assigned with three working days from that login. Never blocks a login."""
	try:
		_first_login(frappe.session.user)
	except Exception:
		frappe.log_error(title="Policy first-login assignment failed")


def _first_login(user, when=None):
	if not user or user in ("Administrator", "Guest") or not rollout_done():
		return None
	emp = frappe.db.get_value("Employee", {"user_id": user, "status": "Active"}, list(EMPLOYEE_FIELDS), as_dict=True)
	if not emp or emp.custom_first_erp_login:
		return None
	when = get_datetime(when or now_datetime())
	values = {"custom_first_erp_login": when}
	if emp.custom_policy_employee_type != EXISTING:
		values["custom_policy_employee_type"] = NEW_JOINER
	frappe.db.set_value("Employee", emp.name, values, update_modified=False)
	if emp.custom_policy_employee_type == EXISTING:
		return None
	emp.update(values)
	return onboard(emp, when)


def onboard(emp, when):
	"""Assign every active, published, visible and applicable policy for acknowledgement,
	whatever its Mandatory flag (4.6, PM-012), and send the onboarding email (10.3)."""
	from alpinos.policy_management import notify

	records = []
	cal = working_days.calendar_for([emp.name], getdate(when))
	for p in frappe.get_all("Company Policy", filters={"status": "Published", "show_to_employees": 1,
	                                                   "company": emp.company, "current_version": ["is", "set"]},
	                        fields=["name", "current_version"]):
		policy = frappe.get_doc("Company Policy", p.name)
		version = frappe.get_doc("Company Policy Version", p.current_version)
		if version.status != "Active":
			continue
		if not applicable_employees(policy.company, criteria_of(policy), [emp.name]):
			continue
		name, _created = assign(policy, version, emp, "First ERP Login", when, onboarding=True, cal=cal)
		records.append(name)
	if records:
		notify.onboarding_email(emp.name, when)
	return records


# ----------------------------------------------------------------------- employee status
STATUS_COLOURS = {
	"Acknowledged": "green", "Read": "green", "Pending": "orange", "Updated": "blue",
	"Overdue": "red", "Unread": "gray",
}


def employee_status(r, now=None):
	"""12.2.1: Overdue > Acknowledged > Read > Updated > Pending > Unread."""
	now = get_datetime(now or now_datetime())
	if cint(r.get("mandatory")) and not cint(r.get("is_read")) and r.get("due_on") and now > get_datetime(r.get("due_on")):
		return "Overdue"
	if cint(r.get("is_read")):
		return "Acknowledged" if cint(r.get("mandatory")) else "Read"
	if cint(r.get("is_update")):
		return "Updated"
	if cint(r.get("mandatory")):
		return "Pending"
	return "Unread"


def sort_rank(r, status):
	"""12.6 default order."""
	if status == "Overdue":
		return 1
	if status == "Updated":
		return 2 if cint(r.get("mandatory")) else 4
	if status == "Pending":
		return 3
	if status == "Unread":
		return 5
	return 6


def live_records(employee=None, filters=None):
	"""Current records of live policies whose version is the applicable one."""
	conditions = ["pa.is_current = 1", "p.status = 'Published'", "p.show_to_employees = 1",
	              "v.status = 'Active'", "pa.acknowledgement_status not in ('Superseded', 'No Longer Applicable')"]
	values = {}
	if employee:
		conditions.append("pa.employee = %(employee)s")
		values["employee"] = employee
	for key, value in (filters or {}).items():
		conditions.append(f"pa.{key} = %({key})s")
		values[key] = value
	return frappe.db.sql(
		f"""select pa.name, pa.employee, pa.employee_name, pa.policy, pa.policy_name, pa.policy_category,
			pa.policy_version, pa.version, pa.effective_from, pa.assigned_on, pa.assignment_source,
			pa.onboarding, pa.is_update, pa.mandatory, pa.holiday_list, pa.due_date, pa.due_on,
			pa.is_read, pa.acknowledgement_status, pa.acknowledged_on, pa.acknowledgement_source,
			pa.opened_attachments, v.published_on, v.activated_on, p.company
		from `tabPolicy Acknowledgement` pa
		join `tabCompany Policy` p on p.name = pa.policy
		join `tabCompany Policy Version` v on v.name = pa.policy_version
		where {' and '.join(conditions)}""",
		values,
		as_dict=True,
	)
