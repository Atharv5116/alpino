"""Acknowledgement deadlines in working days (Employee Policy Management, section 6).

The employee's assigned Holiday List is the only source of holidays and weekly offs: a date
on the list is not a working day, any other date is. Saturday and Sunday are never assumed.
The triggering date is not counted; the next working day is Working Day 1, and the deadline
is the end (23:59:59) of Working Day 3. Each employee is calculated on their own list, so two
people on the same policy can have different deadlines (6.6).

HRMS v16 resolves the list through Holiday List Assignments (employee first, then company);
Frappe 15 sites read Employee.holiday_list / the company default.
"""

import frappe
from frappe.utils import add_days, date_diff, get_datetime, getdate, nowdate

WORKING_DAYS = 3
#: How far ahead three working days are looked for. A month of holidays in a row is not real.
LOOKAHEAD_DAYS = 60


def _ranges(employees, start, end):
	"""{employee: [{holiday_list, from_date, to_date}, ...]} covering start..end."""
	company_of = {
		e.name: e.company
		for e in frappe.get_all("Employee", filters={"name": ["in", list(employees)]}, fields=["name", "company"])
	}
	try:
		from hrms.utils.holiday_list import get_holiday_list_ranges_for_employees
	except ImportError:
		get_holiday_list_ranges_for_employees = None

	if get_holiday_list_ranges_for_employees:
		try:
			return get_holiday_list_ranges_for_employees(company_of, start, end, raise_exception=False) or {}
		except Exception:
			frappe.log_error(title="Policy deadline: holiday list lookup failed")
			return {}

	from erpnext.setup.doctype.employee.employee import get_holiday_list_for_employee

	out = {}
	for employee in company_of:
		holiday_list = get_holiday_list_for_employee(employee, raise_exception=False)
		if holiday_list:
			out[employee] = [frappe._dict(holiday_list=holiday_list, from_date=getdate(start), to_date=getdate(end))]
	return out


class Calendar:
	"""Holidays of many employees over one window, read with two queries."""

	def __init__(self, employees, start, end):
		self.start, self.end = getdate(start), getdate(end)
		self.ranges = _ranges(employees, self.start, self.end) if employees else {}
		lists = {r.holiday_list for rows in self.ranges.values() for r in rows if r.get("holiday_list")}
		self.holidays = {}
		if lists:
			for row in frappe.get_all(
				"Holiday",
				filters={"parent": ["in", list(lists)], "holiday_date": ["between", [self.start, self.end]]},
				fields=["parent", "holiday_date"],
			):
				self.holidays.setdefault(row.parent, set()).add(getdate(row.holiday_date))

	def holiday_list(self, employee, on_date):
		"""The list in force for the employee on a date (None when none is assigned)."""
		on_date = getdate(on_date)
		rows = self.ranges.get(employee) or []
		for r in rows:
			if getdate(r.from_date) <= on_date <= getdate(r.to_date):
				return r.holiday_list
		return rows[0].holiday_list if rows else None

	def is_working_day(self, employee, on_date):
		holiday_list = self.holiday_list(employee, on_date)
		return not (holiday_list and getdate(on_date) in self.holidays.get(holiday_list, ()))


def calendar_for(employees, start, end=None):
	return Calendar(list(employees), start, end or add_days(getdate(start), LOOKAHEAD_DAYS))


def deadline(employee, trigger, cal=None, days=WORKING_DAYS):
	"""{due_date, due_on, holiday_list}: the end of the third working day after `trigger`."""
	trigger = getdate(trigger)
	cal = cal or calendar_for([employee], trigger)
	current, counted = trigger, 0
	for _ in range(LOOKAHEAD_DAYS):
		current = add_days(current, 1)
		if cal.is_working_day(employee, current):
			counted += 1
			if counted == days:
				break
	return frappe._dict(
		due_date=current,
		due_on=get_datetime(f"{current} 23:59:59"),
		holiday_list=cal.holiday_list(employee, add_days(trigger, 1)),
	)


def holiday_list_on(employee, on_date, cal=None):
	cal = cal or calendar_for([employee], on_date, on_date)
	return cal.holiday_list(employee, on_date)


def remaining(employee, due_date, assigned_on, today=None, cal=None):
	"""Working days left up to and including the due date (0 once it has passed).

	Counted from today, or from the day after the assignment while that is still ahead, so on
	the triggering date itself all three days remain."""
	if not due_date:
		return None
	today = getdate(today or nowdate())
	due = getdate(due_date)
	start = max(today, add_days(getdate(assigned_on), 1)) if assigned_on else today
	if start > due:
		return 0
	cal = cal or calendar_for([employee], start, due)
	return sum(1 for i in range(date_diff(due, start) + 1) if cal.is_working_day(employee, add_days(start, i)))
