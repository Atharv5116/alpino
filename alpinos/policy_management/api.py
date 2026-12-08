"""Employee Policy Management: the server side of the pages, the policy form and the dashboard.

Employees reach only their own applicable policies (PM-066): every call resolves the signed-in
user's Employee and checks the record on the server, never trusting the page (16). Attachment
files are private and served only through `attachment`, after the same check (PM-078).
"""

import json
import mimetypes

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, getdate, now_datetime, nowdate

from alpinos.policy_management import engine, notify, working_days

HR_ROLES = ("HR Manager", "HR User", "System Manager")


# ------------------------------------------------------------------------------- helpers
def _session_employee():
	user = frappe.session.user
	if user in ("Guest",):
		return None
	return frappe.db.get_value("Employee", {"user_id": user, "status": "Active"}, "name")


def _require_hr():
	if not set(frappe.get_roles()).intersection(HR_ROLES):
		frappe.throw(_("Only HR can do this."), frappe.PermissionError)


def _require_policy_write(policy):
	_require_hr()
	if not frappe.has_permission("Company Policy", "write", policy):
		frappe.throw(_("You do not have permission to change this policy."), frappe.PermissionError)


def _list(value):
	if not value:
		return []
	if isinstance(value, str):
		try:
			value = json.loads(value)
		except ValueError:
			value = [v.strip() for v in value.split(",")]
	out = []
	for v in value or []:
		if isinstance(v, dict):
			v = v.get("department") or v.get("designation") or v.get("employment_type") or v.get("value")
		if v:
			out.append(v)
	return out


def _row_view(r, cal, now):
	status = engine.employee_status(r, now)
	mandatory = cint(r.mandatory)
	remaining = None
	if mandatory and not cint(r.is_read) and r.due_date:
		remaining = working_days.remaining(r.employee, r.due_date, r.assigned_on, cal=cal)
	return {
		"name": r.name,
		"policy": r.policy,
		"policy_name": r.policy_name,
		"policy_category": r.policy_category,
		"effective_from": r.effective_from,
		"version": r.version,
		"policy_version": r.policy_version,
		"mandatory": mandatory,
		"status": status,
		"color": engine.STATUS_COLOURS[status],
		"due_date": r.due_date if mandatory else None,
		"due_on": r.due_on if mandatory else None,
		"remaining_working_days": remaining,
		"acknowledged_on": r.acknowledged_on if r.acknowledgement_source == "Employee" else None,
		"is_update": cint(r.is_update),
		"onboarding": cint(r.onboarding),
		"published_on": r.published_on,
		"rank": engine.sort_rank(r, status),
	}


def _views(employee, rows):
	now = now_datetime()
	dues = [getdate(r.due_date) for r in rows if r.due_date]
	start = getdate(nowdate())
	end = max(dues + [start])
	cal = working_days.calendar_for([employee], start, end) if rows else None
	views = [_row_view(r, cal, now) for r in rows]
	views.sort(key=lambda v: (v["rank"], str(v["due_on"] or "9999"), v["policy_name"] or ""))
	return views


# ------------------------------------------------------------------------- employee side
@frappe.whitelist()
def get_my_policies():
	"""Policies page (12): the employee's applicable policies with one combined status."""
	employee = _session_employee()
	if not employee:
		return {"employee": None, "rows": [], "cards": {}, "categories": []}
	views = _views(employee, engine.live_records(employee))
	cards = {
		"total": len(views),
		"acknowledged": sum(1 for v in views if v["mandatory"] and v["status"] == "Acknowledged"),
		"pending": sum(1 for v in views if v["mandatory"] and v["status"] in ("Pending", "Overdue", "Updated")),
		"overdue": sum(1 for v in views if v["status"] == "Overdue"),
	}
	company = frappe.db.get_value("Employee", employee, "company")
	return {
		"employee": employee,
		"rows": views,
		"cards": cards,
		"categories": sorted({v["policy_category"] for v in views if v["policy_category"]}),
		"color": notify.brand_color(company),
	}


def _my_record(policy):
	employee = _session_employee()
	if not employee:
		frappe.throw(_("Your user is not linked to an active employee."), frappe.PermissionError)
	rows = engine.live_records(employee, {"policy": policy})
	if not rows:
		frappe.throw(_("This policy is not available to you."), frappe.PermissionError)
	return rows[0]


@frappe.whitelist()
def get_policy(policy):
	"""Policy Details page (13.1)."""
	r = _my_record(policy)
	version = frappe.get_doc("Company Policy Version", r.policy_version)
	views = _views(r.employee, [r])
	view = views[0]
	opened = set(json.loads(r.opened_attachments or "[]"))
	attachments = [
		{"id": a.name, "file_name": a.file_name, "is_pdf": cint(a.is_pdf), "opened": a.name in opened}
		for a in version.attachments
	]
	return dict(
		view,
		description=version.description,
		published_on=version.published_on,
		updated=cint(version.version_no) > 1,
		is_read=cint(r.is_read),
		attachments=attachments,
		color=notify.brand_color(r.company),
		statement=_("I confirm that I have read and understood all the documents attached to this policy."),
	)


def _attachment_row(r, row):
	version = frappe.get_doc("Company Policy Version", r.policy_version)
	for a in version.attachments:
		if a.name == row:
			return a
	frappe.throw(_("Attachment not found."), frappe.DoesNotExistError)


@frappe.whitelist()
def attachment(policy, row, download=0):
	"""Serve a policy attachment to an employee it applies to (inline for the viewer, or as a
	download). Opening alone never marks the policy read (PM-021)."""
	r = _my_record(policy)
	a = _attachment_row(r, row)
	f = frappe.get_doc("File", a.file)
	frappe.local.response.filename = a.file_name or f.file_name
	frappe.local.response.filecontent = f.get_content(encodings=[])
	frappe.local.response.type = "download"
	frappe.local.response.content_type = mimetypes.guess_type(a.file_name or "")[0] or "application/octet-stream"
	frappe.local.response.display_content_as = "attachment" if cint(download) else "inline"


@frappe.whitelist(methods=["POST"])
def mark_attachment_opened(policy, row):
	"""13.3 / PM-022: remembers that the employee opened this attachment."""
	r = _my_record(policy)
	_attachment_row(r, row)
	opened = json.loads(r.opened_attachments or "[]")
	if row not in opened:
		opened.append(row)
		frappe.db.set_value("Policy Acknowledgement", r.name, "opened_attachments", json.dumps(opened),
		                    update_modified=False)
	return opened


@frappe.whitelist(methods=["POST"])
def mark_as_read(policy, version, confirmed=0):
	"""13.3: Mark as Read, once every attachment was opened and the statement ticked."""
	r = _my_record(policy)
	if r.policy_version != version:
		# PM-037: only the latest applicable version can be acknowledged.
		frappe.throw(_("A newer version of this policy is now applicable. Please review it before marking it as read."),
		             title=_("Policy Updated"))
	if cint(r.is_read):
		return {"status": engine.employee_status(r)}
	if not cint(confirmed):
		frappe.throw(_("Please tick the acknowledgement statement first."))
	opened = set(json.loads(r.opened_attachments or "[]"))
	attachments = {a.name for a in frappe.get_doc("Company Policy Version", r.policy_version).attachments}
	if attachments - opened:
		frappe.throw(_("Please open every attachment of this policy before marking it as read."),
		             title=_("Attachments Not Opened"))
	now = now_datetime()
	mandatory = cint(r.mandatory)
	frappe.db.set_value("Policy Acknowledgement", r.name, {
		"is_read": 1,
		"acknowledged_on": now,
		"acknowledgement_source": "Employee",
		"acknowledgement_status": "Completed" if mandatory else "Not Required",
		"status_changed_on": now,
	})
	return {"status": "Acknowledged" if mandatory else "Read", "acknowledged_on": now}


@frappe.whitelist()
def get_attention():
	"""Needs Your Attention on the employee dashboard (7.3, 8.4); empty when nothing is pending."""
	employee = _session_employee()
	out = {"onboarding": None, "updates": []}
	if not employee:
		return out
	rows = engine.live_records(employee)
	if not rows:
		return out
	views = {v["name"]: v for v in _views(employee, rows)}
	onboarding = [r for r in rows if cint(r.onboarding)]
	pending_onboarding = [r for r in onboarding if not cint(r.is_read)]
	if pending_onboarding:
		now = now_datetime()
		completed = len(onboarding) - len(pending_onboarding)
		overdue = sum(1 for r in pending_onboarding if views[r.name]["status"] == "Overdue")
		deadline = max((r.due_on for r in onboarding if r.due_on), default=None)
		if deadline and now > get_datetime(deadline):
			status = "Overdue"
		elif completed:
			status = "In Progress"
		else:
			status = "Pending"
		remaining = None
		if deadline:
			remaining = working_days.remaining(employee, getdate(deadline), min(r.assigned_on for r in onboarding))
		out["onboarding"] = {
			"total": len(onboarding),
			"completed": completed,
			"pending": len(pending_onboarding),
			"overdue": overdue,
			"percent": round(completed * 100.0 / len(onboarding)) if onboarding else 0,
			"deadline": deadline,
			"remaining_working_days": remaining,
			"status": status,
		}
	for r in rows:
		if cint(r.onboarding) or not cint(r.mandatory) or cint(r.is_read):
			continue
		v = views[r.name]
		out["updates"].append(dict(v, kind="Updated Policy" if cint(r.is_update) else "New Policy"))
	out["updates"].sort(key=lambda v: (v["rank"], str(v["due_on"] or "9999")))
	return out


# ----------------------------------------------------------------------------- HR side
@frappe.whitelist()
def preview_employees(company, applicable_to=None, departments=None, designations=None, employment_types=None,
                      count_only=0):
	"""4.2.6 Preview Applicable Employees, and the live count (PM-067, PM-068)."""
	_require_hr()
	crit = {"applicable_to": applicable_to or engine.ALL}
	for key, value in (("department", departments), ("designation", designations),
	                   ("employment_type", employment_types)):
		crit[key] = sorted(set(_list(value))) if crit["applicable_to"] == engine.CRITERIA else []
	employees = engine.applicable_employees(company, crit)
	if cint(count_only):
		return {"count": len(employees)}
	return {
		"count": len(employees),
		"rows": [{
			"employee": e.name, "employee_name": e.employee_name, "company": e.company,
			"department": e.department, "designation": e.designation, "employment_type": e.employment_type,
			"status": e.status, "email": engine.employee_email(e),
		} for e in employees],
	}


@frappe.whitelist(methods=["POST"])
def publish(policy):
	_require_policy_write(policy)
	return engine.publish(policy)


@frappe.whitelist(methods=["POST"])
def start_update(policy):
	_require_policy_write(policy)
	engine.start_update(policy)


@frappe.whitelist(methods=["POST"])
def cancel_update(policy):
	_require_policy_write(policy)
	engine.cancel_update(policy)


@frappe.whitelist(methods=["POST"])
def deactivate(policy):
	_require_policy_write(policy)
	engine.deactivate(policy)


@frappe.whitelist()
def version_history(policy):
	_require_hr()
	frappe.has_permission("Company Policy", "read", policy, throw=True)
	return frappe.get_all(
		"Company Policy Version",
		filters={"policy": policy},
		fields=["name", "version", "status", "effective_from", "published_on", "published_by", "activated_on",
		        "superseded_on", "applicable_to", "criteria", "announcement_status"],
		order_by="version_no desc",
	)


@frappe.whitelist()
def announcement_history(policy):
	"""4.4 View Announcement History: every announcement of every version, with the
	employee-wise sending status (5.6)."""
	_require_hr()
	frappe.has_permission("Company Policy", "read", policy, throw=True)
	out = []
	for a in frappe.get_all(
		"Policy Announcement",
		filters={"policy": policy},
		fields=["name", "version", "announcement_type", "effective_from", "previous_effective_from",
		        "scheduled_email_date", "sent_on", "sent_by", "total_recipients", "successful_emails",
		        "failed_emails", "announcement_status", "creation"],
		order_by="creation desc",
	):
		a["recipients"] = frappe.get_all(
			"Policy Announcement Recipient",
			filters={"parent": a.name, "parenttype": "Policy Announcement"},
			fields=["employee", "employee_name", "email", "status", "sent_on", "retries", "error"],
			order_by="idx asc",
		)
		out.append(a)
	return out


@frappe.whitelist()
def policy_list(filters=None):
	"""HR Policy Management list (4.8): one row per policy, every listed column and filter."""
	_require_hr()
	filters = frappe.parse_json(filters) if filters else {}
	conditions = {}
	for key in ("company", "policy_category", "applicable_to", "status", "announcement_status"):
		if filters.get(key):
			conditions[key] = filters[key]
	if filters.get("policy_name"):
		conditions["policy_name"] = ["like", f"%{filters['policy_name']}%"]
	if filters.get("mandatory_acknowledgement") not in (None, ""):
		conditions["mandatory_acknowledgement"] = cint(filters["mandatory_acknowledgement"])
	if filters.get("effective_from_from") and filters.get("effective_from_to"):
		conditions["effective_from"] = ["between", [filters["effective_from_from"], filters["effective_from_to"]]]
	elif filters.get("effective_from_from"):
		conditions["effective_from"] = [">=", filters["effective_from_from"]]
	elif filters.get("effective_from_to"):
		conditions["effective_from"] = ["<=", filters["effective_from_to"]]
	rows = frappe.get_list(
		"Company Policy",
		filters=conditions,
		fields=["name", "policy_name", "company", "policy_category", "applicable_to", "total_applicable_employees",
		        "policy_version", "effective_from", "show_to_employees", "mandatory_acknowledgement", "status",
		        "scheduled_email_date", "announcement_status", "announcement_sent_on", "published_on", "published_by",
		        "update_in_progress"],
		order_by="modified desc",
		limit_page_length=0,
	)
	children = {}
	for table, field in (("Company Policy Department", "department"), ("Company Policy Designation", "designation"),
	                     ("Company Policy Employment Type", "employment_type")):
		for c in frappe.get_all(table, filters={"parenttype": "Company Policy"}, fields=["parent", field]):
			children.setdefault((c.parent, field), []).append(c.get(field))
	out = []
	for r in rows:
		for field in ("department", "designation", "employment_type"):
			r[field] = sorted(children.get((r.name, field), []))
		keep = True
		for field in ("department", "designation", "employment_type"):
			if filters.get(field) and filters[field] not in r[field]:
				keep = False
		if keep:
			out.append(r)
	return out


@frappe.whitelist()
def rollout_preview():
	_require_rollout_role()
	from alpinos.policy_management import rollout

	return rollout.preview()


@frappe.whitelist(methods=["POST"])
def run_rollout():
	_require_rollout_role()
	from alpinos.policy_management import rollout

	return rollout.run()


def _require_rollout_role():
	if not set(frappe.get_roles()).intersection(("HR Manager", "System Manager")):
		frappe.throw(_("Only an HR Manager can run the initial rollout."), frappe.PermissionError)
