# Copyright (c) 2026, Alpino and contributors
# For license information, please see license.txt

"""Policy Acknowledgement Report (Employee Policy Management, section 15).

One row per employee-policy acknowledgement record. By default only the records in force
today (is_current) are shown; Include History adds superseded versions and records that are
no longer applicable (15.5). A filter on an old Policy Version, or on the Superseded / No
Longer Applicable status, shows those records without the tick.

A Pending record whose deadline has passed is reported as Overdue straight away, the same way
the employee sees it, even before the nightly job has flipped the stored status.

Cards (15.1) count the current records shown. With one policy selected they count employees;
otherwise they count employee-policy records and say so. The completion percentage is over
mandatory records only, and acknowledgements made by the initial rollout are counted on their
own card so they are never mistaken for employee acknowledgements.
"""

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, getdate, now_datetime, nowdate

from alpinos.company_scope.helpers import company_sql
from alpinos.policy_management import working_days
from alpinos.policy_management.notify import overdue_by

HR_ROLES = ("HR Manager", "HR User", "System Manager")
ROLLOUT_SOURCE = "System – Initial Rollout"
CLOSED_STATUSES = ("Superseded", "No Longer Applicable")
YES_NO = {"Yes": 1, "No": 0}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not set(frappe.get_roles()).intersection(HR_ROLES):
		frappe.throw(_("Only HR can view the Policy Acknowledgement Report."), frappe.PermissionError)
	rows = get_data(filters)
	return get_columns(), rows, None, None, get_summary(rows, filters)


def get_columns():
	def col(label, fieldname, fieldtype="Data", options=None, width=140):
		c = {"label": _(label), "fieldname": fieldname, "fieldtype": fieldtype, "width": width}
		if options:
			c["options"] = options
		return c

	return [
		col("Employee ID", "employee", "Link", "Employee", 130),
		col("Employee Name", "employee_name", width=170),
		col("Company", "company", "Link", "Company", 170),
		col("Department", "department", "Link", "Department", 150),
		col("Designation", "designation", "Link", "Designation", 150),
		col("Employment Type", "employment_type", "Link", "Employment Type", 130),
		col("Reporting Manager", "reporting_manager", width=160),
		col("Date of Joining", "date_of_joining", "Date", width=110),
		col("First ERP Login Date & Time", "first_erp_login", "Datetime", width=160),
		col("Employee Type", "employee_type", width=130),
		col("Policy Name", "policy_name", width=200),
		col("Policy Category", "policy_category", "Link", "Policy Category", 150),
		col("Policy Version", "version", width=90),
		col("Policy Assignment Type", "assignment_type", width=200),
		col("Assignment Source", "assignment_source", width=170),
		col("Effective From", "effective_from", "Date", width=110),
		col("Policy Assigned On", "assigned_on", "Datetime", width=160),
		col("Mandatory Acknowledgement", "mandatory", width=110),
		col("Assigned Holiday List", "holiday_list", "Link", "Holiday List", 160),
		col("Acknowledgement Due Date & Time", "due_on", "Datetime", width=170),
		col("Remaining Working Days", "remaining_working_days", "Int", width=110),
		col("Is Read", "is_read", width=80),
		col("Acknowledgement Status", "acknowledgement_status", width=160),
		col("Acknowledged On", "acknowledged_on", "Datetime", width=160),
		col("Acknowledgement Source", "acknowledgement_source", width=170),
		col("Overdue Duration", "overdue_duration", width=130),
		col("Employee Overdue Email Sent On", "employee_overdue_email_sent_on", "Datetime", width=170),
		col("HR Overdue Email Sent On", "hr_overdue_email_sent_on", "Datetime", width=170),
	]


def _conditions(filters):
	conds, values = [], {}

	def eq(column, key):
		if filters.get(key):
			conds.append(f"{column} = %({key})s")
			values[key] = filters[key]

	eq("pa.company", "company")
	eq("e.department", "department")
	eq("e.designation", "designation")
	eq("e.employment_type", "employment_type")
	eq("e.reports_to", "reporting_manager")
	eq("pa.employee", "employee")
	eq("pa.policy", "policy")
	eq("pa.policy_category", "policy_category")
	eq("pa.policy_version", "policy_version")
	eq("v.applicable_to", "applicable_to")
	eq("pa.assignment_source", "assignment_source")
	eq("pa.holiday_list", "holiday_list")
	if filters.get("employee_type"):
		conds.append("e.custom_policy_employee_type = %(employee_type)s")
		values["employee_type"] = filters.employee_type
	for key, column in (("mandatory", "pa.mandatory"), ("is_read", "pa.is_read")):
		if filters.get(key) in YES_NO:
			conds.append(f"{column} = {YES_NO[filters[key]]}")
	if filters.get("acknowledgement_source"):
		conds.append("ifnull(pa.acknowledgement_source, '') = %(acknowledgement_source)s")
		values["acknowledgement_source"] = filters.acknowledgement_source
	for key, column, op in (
		("effective_from_date", "pa.effective_from", ">="),
		("effective_to_date", "pa.effective_from", "<="),
		("due_from_date", "pa.due_date", ">="),
		("due_to_date", "pa.due_date", "<="),
	):
		if filters.get(key):
			conds.append(f"{column} {op} %({key})s")
			values[key] = getdate(filters[key])

	# 15.5: current assignments by default; history through the filters.
	show_history = (
		cint(filters.get("include_history"))
		or filters.get("policy_version")
		or filters.get("acknowledgement_status") in CLOSED_STATUSES
	)
	if not show_history:
		conds.append("pa.is_current = 1")
	return conds, values


def get_data(filters):
	conds, values = _conditions(filters)
	has_policy_fields = frappe.db.has_column("Employee", "custom_policy_employee_type")
	employee_fields = (
		"e.custom_first_erp_login as first_erp_login, e.custom_policy_employee_type as employee_type"
		if has_policy_fields else "null as first_erp_login, null as employee_type"
	)
	where = (" and " + " and ".join(conds)) if conds else ""
	records = frappe.db.sql(
		f"""
		select
			pa.name, pa.employee, pa.employee_name, pa.company, pa.policy, pa.policy_name,
			pa.policy_category, pa.policy_version, pa.version, pa.effective_from, pa.assigned_on,
			pa.assignment_source, pa.mandatory, pa.holiday_list, pa.due_date, pa.due_on, pa.is_current,
			pa.is_read, pa.acknowledgement_status, pa.acknowledged_on, pa.acknowledgement_source,
			pa.employee_overdue_email_sent_on, pa.hr_overdue_email_sent_on,
			e.department, e.designation, e.employment_type, e.reports_to, e.date_of_joining,
			{employee_fields},
			rm.employee_name as reporting_manager,
			v.applicable_to as assignment_type, v.version_no
		from `tabPolicy Acknowledgement` pa
		left join `tabEmployee` e on e.name = pa.employee
		left join `tabEmployee` rm on rm.name = e.reports_to
		left join `tabCompany Policy Version` v on v.name = pa.policy_version
		where 1 = 1 {where} {company_sql("Policy Acknowledgement", alias="pa")}
		order by pa.policy_name, pa.employee_name, pa.employee, v.version_no desc
		""",
		values,
		as_dict=True,
	)

	now = now_datetime()
	today = getdate(nowdate())
	for r in records:
		status = r.acknowledgement_status
		if cint(r.is_current) and status == "Pending" and r.due_on and now > get_datetime(r.due_on):
			status = "Overdue"
		r.acknowledgement_status = status
		r.open_mandatory = bool(cint(r.is_current) and cint(r.mandatory) and not cint(r.is_read) and r.due_date)

	if filters.get("acknowledgement_status"):
		records = [r for r in records if r.acknowledgement_status == filters.acknowledgement_status]

	# One calendar for everyone still counting down (18.3: their own Holiday Lists).
	counting = [r for r in records if r.open_mandatory and getdate(r.due_date) >= today]
	cal = None
	if counting:
		end = max(getdate(r.due_date) for r in counting)
		cal = working_days.calendar_for({r.employee for r in counting}, today, end)

	for r in records:
		r.remaining_working_days = None
		if r.open_mandatory:
			if getdate(r.due_date) < today:
				r.remaining_working_days = 0
			else:
				r.remaining_working_days = working_days.remaining(r.employee, r.due_date, r.assigned_on, cal=cal)
		r.overdue_duration = overdue_by(r.due_on, now) if r.acknowledgement_status == "Overdue" and r.due_on else ""
		r.mandatory = "Yes" if cint(r.mandatory) else "No"
		r.is_read = "Yes" if cint(r.is_read) else "No"
		r.acknowledgement_source = r.acknowledgement_source or ""
		r.employee_type = r.employee_type or ""
		r.pop("open_mandatory", None)
	return records


def get_summary(rows, filters):
	"""15.1: counted over the current records shown."""
	current = [r for r in rows if cint(r.is_current)]
	mandatory = [r for r in current if r.mandatory == "Yes"]
	acknowledged = [r for r in mandatory if r.is_read == "Yes"]
	pending = [r for r in mandatory if r.is_read == "No"]
	overdue = [r for r in pending if r.acknowledgement_status == "Overdue"]
	by_rollout = [r for r in acknowledged if r.acknowledgement_source == ROLLOUT_SOURCE]
	percent = round(len(acknowledged) * 100.0 / len(mandatory), 1) if mandatory else 0

	if filters.get("policy") or filters.get("policy_version"):
		total_label, ack_label = _("Total Applicable Employees"), _("Acknowledged Employees")
		pending_label, overdue_label = _("Pending Acknowledgements (Employees)"), _("Overdue Acknowledgements (Employees)")
	else:
		total_label, ack_label = _("Employee-Policy Records"), _("Acknowledged Records")
		pending_label, overdue_label = _("Pending Acknowledgements (Records)"), _("Overdue Acknowledgements (Records)")

	return [
		{"value": len(current), "label": total_label, "datatype": "Int", "indicator": "Blue"},
		{"value": len(acknowledged), "label": ack_label, "datatype": "Int", "indicator": "Green"},
		{"value": len(pending), "label": pending_label, "datatype": "Int", "indicator": "Orange"},
		{"value": len(overdue), "label": overdue_label, "datatype": "Int", "indicator": "Red"},
		{"value": percent, "label": _("Acknowledgement Completion %"), "datatype": "Percent",
		 "indicator": "Green" if mandatory and percent == 100 else "Blue"},
		{"value": len(by_rollout), "label": _("Acknowledged by Initial Rollout"), "datatype": "Int",
		 "indicator": "Grey"},
	]
