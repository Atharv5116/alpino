"""My Attendance Calendar colours and symbols, DASHBOARD CALENDAR.xlsx (Hetvi 9 Dec 2026).

Every one of the sheet's 35 scenarios gets its colour, symbols and Final Status; a half day is
one colour (no two-colour split); two half-day leaves of different types on one date show L
with each half named on hover; an approved Attendance Request shows R and a rejected or
cancelled one leaves the day as it was. TEST sites only; everything is rolled back.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.calendar_look_test.run
"""

import os

import frappe
from frappe.utils import add_days, getdate, today

R = []
APP = os.path.dirname(os.path.abspath(__file__))
TODAY = getdate("2026-12-09")
PAST = getdate("2026-12-03")


def check(label, fn):
	try:
		fn()
		R.append(("PASS", label, ""))
	except AssertionError as e:
		R.append(("FAIL", label, str(e)))
	except Exception as e:
		import traceback

		R.append(("ERR ", label, f"{type(e).__name__}: {e} @ {traceback.format_exc().splitlines()[-3].strip()}"))
	finally:
		frappe.set_user("Administrator")


def _assert(cond, msg=""):
	if not cond:
		raise AssertionError(msg)


def run():
	R.clear()
	frappe.set_user("Administrator")
	real_commit = frappe.db.commit
	frappe.db.commit = lambda *a, **k: None
	try:
		_matrix()
		_two_halves()
		_requests_and_real_days()
		_page()
	finally:
		frappe.db.commit = real_commit
		frappe.db.rollback()
		frappe.set_user("Administrator")
	width = max(len(r[1]) for r in R) if R else 10
	for status, label, detail in R:
		print(f"[{status}] {label.ljust(width)}  {detail}")
	print(f"{sum(1 for r in R if r[0] == 'PASS')}/{len(R)} passed")
	return R


def _facts(**k):
	f = dict(
		day=PAST, today=TODAY, status="", employed=True, leave_full=False, leave_half=False, leave_first=False,
		wfh=False, wfh_half=False, holiday=False, weekly_off=False, punches="none", worked=None,
		need_full=480, need_half=240, request=None, late=False, geo=False,
	)
	f.update(k)
	return f


def _both(minutes, **k):
	return _facts(punches="both", worked=minutes, **k)


# (sheet row, facts, tone, marks, Final Status)
LEAVE_H = dict(leave_half=True, leave_first=True)
WFH_F = dict(wfh=True)
WFH_H = dict(wfh=True, wfh_half=True)
LW = dict(leave_half=True, leave_first=True, wfh=True, wfh_half=True)
ROWS = [
	(1, _both(490), "green", ["check"], "Present"),
	(2, _both(300), "orange", ["warn"], "Half Day – Hours Shortage"),
	(3, _both(100), "orange", ["warn"], "Absent – Hours Shortage"),
	(4, _facts(punches="one"), "orange", ["warn"], "Missing Check-Out"),
	(5, _facts(status="Absent"), "red", ["cross"], "Absent"),
	(6, _both(490, late=True), "green", ["check"], "Present + Late Entry"),
	(7, _both(490, geo=True), "green", ["check"], "Present + Geo Violation"),
	(8, _facts(leave_full=True, status="On Leave"), "purple", ["L"], "Full Day Leave"),
	(9, _both(490, leave_full=True, status="On Leave"), "purple", ["L"], "Full Day Leave"),
	(10, _both(250, **LEAVE_H), "yellow", ["L", "half"], "Half Day Present + Half Day Leave"),
	(11, _both(100, **LEAVE_H), "orange", ["L", "half", "warn"], "Half Day Leave + Hours Shortage"),
	(12, _facts(punches="one", **LEAVE_H), "orange", ["L", "half", "warn"], "Half Day Leave + Missing Check-Out"),
	(13, _facts(**LEAVE_H), "red", ["L", "half", "cross"], "Half Day Leave + Half Day Absent"),
	(14, _both(490, **LEAVE_H), "yellow", ["L", "half", "check"], "Half Day Leave + Excess Working Hours"),
	(15, _both(490, **WFH_F), "blue", ["wfh", "check"], "WFH – Present"),
	(16, _both(300, **WFH_F), "orange", ["wfh", "warn"], "WFH – Hours Shortage"),
	(17, _facts(punches="one", **WFH_F), "orange", ["wfh", "warn"], "WFH – Missing Check-Out"),
	(18, _facts(**WFH_F), "red", ["wfh", "cross"], "WFH – Absent"),
	(19, _both(490, **WFH_H), "green", ["half", "wfh", "check"], "Half Day Office + Half Day WFH"),
	(20, _both(300, **WFH_H), "orange", ["half", "wfh", "warn"], "Half Day WFH – Hours Shortage"),
	(21, _facts(punches="one", **WFH_H), "orange", ["half", "wfh", "warn"], "Half Day WFH – Missing Punch"),
	(22, _facts(**WFH_H), "red", ["half", "wfh", "cross"], "Absent – Half Day WFH Approved"),
	(23, _both(250, **LW), "yellow", ["L", "half", "wfh"], "Half Day Leave + Half Day WFH"),
	(24, _both(250, **dict(LW, leave_first=False)), "yellow", ["L", "half", "wfh"], "Half Day WFH + Half Day Leave"),
	(25, _both(100, **LW), "orange", ["L", "half", "wfh", "warn"], "Leave + WFH Hours Shortage"),
	(26, _facts(punches="one", **LW), "orange", ["L", "half", "wfh", "warn"], "Leave + WFH Missing Punch"),
	(27, _facts(**LW), "red", ["L", "half", "wfh", "cross"], "Half Day Leave + Half Day Absent"),
	(28, _facts(status="Present", request="full"), "green", ["check", "R"], "Present"),
	(29, _facts(status="Half Day", request="half"), "yellow", ["half", "R"], "Half Day"),
	(30, _both(100), "orange", ["warn"], "Absent – Hours Shortage"),   # rejected: no request, the day as it was
	(31, _both(490, holiday=True, weekly_off=True), "green", ["check"], "Worked on Holiday / Week Off"),
	(32, _both(200, holiday=True), "orange", ["warn"], "Holiday / Week Off – Hours Shortage"),
	(33, _facts(punches="one", holiday=True), "orange", ["warn"], "Holiday / Week Off – Missing Punch"),
	(34, _facts(day=add_days(TODAY, 3), leave_full=True), "purple", ["L"], "Scheduled Leave"),
	(35, _facts(day=add_days(TODAY, 3), wfh=True), "blue", ["wfh"], "Scheduled WFH"),
]


def _matrix():
	from alpinos.attendance_widget import _day_look

	for row, facts, tone, marks, label in ROWS:
		def _one(facts=facts, tone=tone, marks=marks, label=label):
			got = _day_look(facts)
			_assert((got["tone"], got["marks"], got["label"]) == (tone, marks, label), got)

		check(f"sheet row {row}: {label}", _one)

	def _others():
		L = _day_look
		_assert(L(_facts(day=TODAY, punches="one"))["tone"] == "none", "today, still at work: no verdict yet")
		_assert(L(_facts(day=TODAY, punches="none", **LEAVE_H))["marks"] == ["L", "half"], "today, half leave: no verdict yet")
		_assert(L(_facts(holiday=True, weekly_off=True)) == {"tone": "neutral", "marks": ["H"], "label": "Week Off"})
		_assert(L(_facts(employed=False, status="Absent"))["tone"] == "none", "before joining: nothing")
		_assert(L(_facts())["tone"] == "none", "no Attendance and no punch: not marked, not Absent")
		_assert(L(_facts(day=add_days(TODAY, 2), leave_half=True))["marks"] == ["L", "half"], "a half leave ahead")
		_assert(L(_facts(status="Absent", request="full"))["marks"] == ["cross"], "request with an Absent Attendance: the day as it is")

	check("today waits for the check-out; Week Off; before joining; not marked; half leave ahead", _others)


def _two_halves():
	from alpinos.attendance_widget import _with_other_half

	def _merge():
		a = {"name": "A", "leave_type": "Casual", "half": True, "period": "Second Half"}
		b = {"name": "B", "leave_type": "Unpaid", "half": True, "period": "First Half"}
		got = _with_other_half(a, b)
		_assert(not got["half"], got)
		_assert(got["two_halves"] == [{"period": "First Half", "leave_type": "Unpaid"}, {"period": "Second Half", "leave_type": "Casual"}], got)
		same = _with_other_half(a, dict(b, period="Second Half"))
		_assert(same["half"] and "two_halves" not in same, "the same half twice is one half")
		full = {"name": "F", "leave_type": "Casual", "half": False, "period": None}
		_assert(_with_other_half(full, a) is full, "a full day wins over a half")

	check("two half leaves on one date are a whole day, first half first; same half twice stays a half", _merge)


def _employee_and_day():
	emp = frappe.db.get_value(
		"Employee", {"status": "Active", "user_id": ["is", "set"], "date_of_joining": ["<", "2026-09-01"]},
		"name", order_by="name asc",
	)
	from erpnext.setup.doctype.employee.employee import get_holiday_list_for_employee

	hl = get_holiday_list_for_employee(emp, raise_exception=False)
	day = add_days(getdate(today()), -10)
	while day.weekday() == 6 or (hl and frappe.db.exists("Holiday", {"parent": hl, "holiday_date": day})) or day.weekday() == 5:
		day = add_days(day, -1)
	for dt, field in (("Attendance", "attendance_date"), ("Leave Application", "from_date"), ("Attendance Request", "from_date")):
		frappe.db.delete(dt, {"employee": emp, field: day})
	frappe.db.sql("DELETE FROM `tabEmployee Checkin` WHERE employee=%s AND DATE(time)=%s", (emp, day))
	if frappe.db.exists("DocType", "Work From Home Request"):
		frappe.db.delete("Work From Home Request", {"employee": emp, "date": day})
	return emp, day


def _month_day(emp, day):
	from alpinos import attendance_widget as W

	real = W._get_employee_for_user
	W._get_employee_for_user = lambda user: emp
	try:
		return (W.get_monthly_attendance(day.year, day.month).get("days") or {}).get(str(day)) or {}
	finally:
		W._get_employee_for_user = real


def _leave_app(emp, day, leave_type, period, docstatus=1, status="Approved"):
	d = frappe.get_doc({
		"doctype": "Leave Application", "name": "CLT-" + frappe.generate_hash(length=8),
		"employee": emp, "leave_type": leave_type, "from_date": day, "to_date": day,
		"half_day": 1, "half_day_date": day, "custom_half_day_period": period,
		"status": status, "docstatus": docstatus, "posting_date": day, "total_leave_days": 0.5,
		"company": frappe.db.get_value("Employee", emp, "company"),
	})
	d.db_insert()
	return d.name


def _requests_and_real_days():
	emp, day = _employee_and_day()

	def _two_types_show_leave():
		_leave_app(emp, day, "Casual", "Second Half")
		_leave_app(emp, day, "Unpaid", "First Half")
		it = _month_day(emp, day)
		_assert(it["look"] == {"tone": "purple", "marks": ["L"], "label": "Full Day Leave"}, it.get("look"))
		_assert(it["leave_halves"] == [{"period": "First Half", "leave_type": "Unpaid"}, {"period": "Second Half", "leave_type": "Casual"}], it.get("leave_halves"))
		_assert([h["kind"] for h in it["halves"]] == ["leave", "leave"], it.get("halves"))

	check("two half leaves of different types (real applications): box L purple, the day's details name both halves", _two_types_show_leave)

	def _cancelled_leave_reverts():
		frappe.db.delete("Leave Application", {"employee": emp, "from_date": day})
		_leave_app(emp, day, "Casual", "First Half", docstatus=2, status="Cancelled")
		frappe.get_doc({"doctype": "Attendance", "employee": emp, "attendance_date": day, "status": "Absent",
			"docstatus": 1, "company": frappe.db.get_value("Employee", emp, "company"),
			"name": "CLT-ATT-" + frappe.generate_hash(length=6)}).db_insert()
		it = _month_day(emp, day)
		_assert(it["look"]["tone"] == "red" and it["look"]["marks"] == ["cross"], it.get("look"))
		_assert(not it.get("leave_halves"), it.get("leave_halves"))

	check("a cancelled leave is not read: the day goes back to its own status (Absent, red)", _cancelled_leave_reverts)

	def _requests():
		from alpinos.attendance_widget import _get_request_days

		def req(state, docstatus, half=0, reason="On Duty"):
			d = frappe.get_doc({
				"doctype": "Attendance Request", "name": "CLT-AR-" + frappe.generate_hash(length=6),
				"employee": emp, "from_date": day, "to_date": day, "half_day": half,
				"half_day_date": day if half else None, "reason": reason,
				"docstatus": docstatus, "workflow_state": state,
				"company": frappe.db.get_value("Employee", emp, "company"),
			})
			d.db_insert()
			return d.name

		r1 = req("Rejected", 0)
		_assert(day not in _get_request_days(emp, day, day), "rejected request read")
		req("Approved", 2)
		_assert(day not in _get_request_days(emp, day, day), "cancelled request read")
		req("Approved", 1, reason="Work From Home")
		_assert(day not in _get_request_days(emp, day, day), "a WFH request is a WFH day, not R")
		r4 = req("Approved", 1, half=1)
		_assert(_get_request_days(emp, day, day).get(day) == "half", _get_request_days(emp, day, day))
		frappe.db.set_value("Attendance", {"employee": emp, "attendance_date": day}, "status", "Half Day")
		it = _month_day(emp, day)
		_assert(it["look"] == {"tone": "yellow", "marks": ["half", "R"], "label": "Half Day"}, it.get("look"))
		frappe.db.delete("Attendance Request", {"name": r4})
		req("Approved", 1)
		frappe.db.set_value("Attendance", {"employee": emp, "attendance_date": day}, "status", "Present")
		it = _month_day(emp, day)
		_assert(it["look"] == {"tone": "green", "marks": ["check", "R"], "label": "Present"}, it.get("look"))
		_assert(r1)

	check("Attendance Request: approved Present ✓ R green, approved Half Day ½ R yellow; rejected, cancelled, WFH not read", _requests)


def _page():
	def _read(rel):
		with open(os.path.join(APP, rel), encoding="utf-8") as f:
			return f.read()

	js, html, css = _read("patches/my_workday.js"), _read("patches/my_workday.html"), _read("patches/my_workday.css")

	def _one_colour():
		render = js[js.index("function renderCalendar"):js.index("function loadMonth")]
		_assert("linear-gradient" not in render and "HALF_TINT" not in js, "two-colour half day still drawn")
		_assert("1st half to 2nd half" not in html, "legend still explains the split")
		legend = html + js[js.index('q("#mw-lg-wfh")'):]   # the WFH swatch carries the house icon, so the script fills it
		for ink in ("#166534", "#c2410c", "#b91c1c", "#6d28d9", "#a16207", "#1d4ed8", "#475569"):
			_assert(ink in js and ink in legend, f"sheet colour {ink} missing")

	check("page: one colour per day (no half-day gradient), the sheet's colours in cells and legend", _one_colour)

	def _l_by_date():
		render = js[js.index("function renderCalendar"):js.index("function loadMonth")]
		_assert('<span class="dn">\' + d + "</span>" + byDate' in render, "L not right after the date")
		_assert('m !== "L"' in render, "L also drawn top-right")
		_assert("it.leave_halves" in js and "h.period" in js, "the day's details do not name the two halves")
		_assert(".mw-day .mk" in css, "symbol style")

	check("page: L right after the date, other symbols top-right, the day's details name both half leaves", _l_by_date)

	def _click_bar():
		render = js[js.index("function renderCalendar"):js.index("function loadMonth")]
		_assert('id="mw-sel"' in html, "no Selected Date bar under the calendar")
		_assert(html.index('id="mw-cal"') < html.index('id="mw-sel"') < html.index('class="mw-legend"'), "bar not right under the days")
		_assert("tooltip(" not in js and '" title="\' + esc(' not in render, "day still carries hover text")
		_assert('addEventListener("click", pick)' in render and "selectDay(view.sel === el.dataset.key ? null" in render, "click does not open / close the bar")
		sel = js[js.index("function selectDay"):js.index("function renderCalendar")]
		_assert("lk.label" in sel and "dayDetails(it, key)" in sel, "bar lacks the Final Status or the details")
		_assert(".mw-day.sel" in css and ".mw-selbar" in css and "cursor: pointer" in css, "click styles")

	check("page: clicking a day opens its details under the calendar (status, both half leaves, In / Out); no hover text", _click_bar)
