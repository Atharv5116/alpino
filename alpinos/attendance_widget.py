from __future__ import annotations

from typing import Optional

import frappe
from frappe.utils import add_days, flt, get_datetime, getdate, now_datetime

from erpnext.setup.doctype.employee.employee import get_holiday_list_for_employee

from alpinos.company_scope.helpers import assert_company


def _get_employee_for_user(user):
    return frappe.db.get_value("Employee", {"user_id": user}, "name", order_by="name asc")


def _employee_no_biometric(employee):
    """True when the Employee has 'No Biometric' ticked (self check-in via the workspace dialog)."""
    if not employee:
        return False
    return bool(frappe.db.get_value("Employee", employee, "custom_no_biometric"))


def _approved_wfh_today(employee):
    """True when the employee has an approved Work From Home Request for today
    (the check-in geo-fence is skipped and a daily task update is collected on checkout)."""
    if not employee or not frappe.db.exists("DocType", "Work From Home Request"):
        return False
    return bool(
        frappe.db.exists(
            "Work From Home Request",
            {
                "employee": employee,
                "date": getdate(now_datetime()),
                "status": ["in", ["Approved", "Live"]],
            },
        )
    )


def _web_checkin_config():
    """(enabled, radius_km) for the eSSL Settings web/mobile check-in rules."""
    enabled = frappe.db.get_single_value("eSSL Settings", "enable_web_checkin_rules")
    radius = flt(frappe.db.get_single_value("eSSL Settings", "web_checkin_radius_km")) or 1.0
    return bool(enabled), radius


def _web_checkin_rules_active(employee):
    """Web check-in rules apply to BIOMETRIC companies (No Biometric un-ticked) when the
    eSSL Settings toggle is on. No-Biometric employees use the photo flow instead."""
    if not employee or _employee_no_biometric(employee):
        return False
    enabled, _ = _web_checkin_config()
    return enabled


def _shift_location_coords(employee, when):
    """Latitude/longitude of the employee's active Shift Location for `when` (or None)."""
    rows = frappe.db.sql(
        """
        SELECT shift_location FROM `tabShift Assignment`
        WHERE employee = %(emp)s AND docstatus = 1 AND status = 'Active'
            AND IFNULL(shift_location, '') != ''
            AND start_date <= %(d)s AND (end_date >= %(d)s OR end_date IS NULL)
        ORDER BY start_date DESC LIMIT 1
        """,
        {"emp": employee, "d": getdate(when)},
    )
    if not rows:
        return None
    return frappe.db.get_value("Shift Location", rows[0][0], ["latitude", "longitude"], as_dict=True)


def _validate_letters_only(value, field_label="Reason"):
    """Reason must be words of letters and spaces only (no digits or special characters)."""
    import re

    if not re.fullmatch(r"[A-Za-z]+(?:\s+[A-Za-z]+)*", (value or "").strip()):
        frappe.throw(
            f"{field_label} must contain letters and spaces only (no numbers or special characters)."
        )


def _save_checkin_image(checkin_name, image):
    """Decode a base64 data-URL captured from the camera and attach it to the checkin."""
    if not image:
        return
    import base64

    data = image
    if "," in data:
        data = data.split(",", 1)[1]
    try:
        content = base64.b64decode(data)
    except Exception:
        return
    from frappe.utils.file_manager import save_file

    _file = save_file(
        f"checkin_{checkin_name}.jpg", content, "Employee Checkin", checkin_name, is_private=1
    )
    frappe.db.set_value(
        "Employee Checkin", checkin_name, "custom_checkin_image", _file.file_url, update_modified=False
    )


def _get_today_range():
    today = getdate(now_datetime())
    start = get_datetime(today)
    end = add_days(start, 1)
    return start, end


def _get_today_last_checkin(employee):
    start, end = _get_today_range()
    return frappe.get_all(
        "Employee Checkin",
        filters={"employee": employee, "time": ["between", [start, end]]},
        fields=["name", "log_type", "time"],
        order_by="time desc",
        limit=1,
    )


def _get_today_first_checkin(employee):
    start, end = _get_today_range()
    return frappe.get_all(
        "Employee Checkin",
        filters={"employee": employee, "log_type": "IN", "time": ["between", [start, end]]},
        fields=["name", "log_type", "time"],
        order_by="time asc",
        limit=1,
    )


def _get_today_last_checkout(employee):
    start, end = _get_today_range()
    return frappe.get_all(
        "Employee Checkin",
        filters={"employee": employee, "log_type": "OUT", "time": ["between", [start, end]]},
        fields=["name", "log_type", "time"],
        order_by="time desc",
        limit=1,
    )


def _get_today_last_dashboard_log(employee):
    """Latest check-in/out today that came from the dashboard (no device_id).
    eSSL/biometric punches set device_id; dashboard logs don't. Filtered in Python so both
    NULL and empty-string device_id count as dashboard."""
    start, end = _get_today_range()
    logs = frappe.get_all(
        "Employee Checkin",
        filters={"employee": employee, "time": ["between", [start, end]]},
        fields=["name", "log_type", "time", "device_id"],
        order_by="time desc",
    )
    for log in logs:
        if not log.get("device_id"):
            return [log]
    return []


@frappe.whitelist()
def get_status():
    # company-scope: n/a (own records)
    employee = _get_employee_for_user(frappe.session.user)
    no_bio = _employee_no_biometric(employee)
    web_rules = _web_checkin_rules_active(employee)
    base = {
        "no_biometric": no_bio,
        "web_checkin_rules": web_rules,
        "approved_wfh": _approved_wfh_today(employee),
    }
    if not employee:
        return {"status": "NONE", "last_time": None, "elapsed_seconds": 0, **base}
    today_in = _get_today_first_checkin(employee)
    if not today_in:
        return {"status": "NONE", "last_time": None, "elapsed_seconds": 0, **base}

    in_time = today_in[0]["time"]
    if no_bio:
        last = _get_today_last_checkin(employee)
        last_out = _get_today_last_checkout(employee)

        if last and last[0]["log_type"] == "IN":
            return {"status": "IN", "last_time": in_time, "elapsed_seconds": None, **base}

        if last_out:
            elapsed_seconds = int((last_out[0]["time"] - in_time).total_seconds())
            return {
                "status": "OUT",
                "last_time": last_out[0]["time"],
                "elapsed_seconds": max(elapsed_seconds, 0),
                **base,
            }

        return {"status": "NONE", "last_time": None, "elapsed_seconds": 0, **base}
    else:
        # biometric employee: the web timer reflects dashboard actions only; only a dashboard
        # checkout stops it, and it stays OUT for the rest of the day.
        last_dash = _get_today_last_dashboard_log(employee)
        if last_dash and last_dash[0]["log_type"] == "OUT":
            elapsed_seconds = int((last_dash[0]["time"] - in_time).total_seconds())
            return {
                "status": "OUT",
                "last_time": last_dash[0]["time"],
                "elapsed_seconds": max(elapsed_seconds, 0),
                **base,
            }
        return {"status": "IN", "last_time": in_time, "elapsed_seconds": None, **base}


@frappe.whitelist()
def get_monthly_attendance(year: Optional[int] = None, month: Optional[int] = None):
	"""Monthly attendance summary for the logged-in employee: per-day status, check-in/out
	times, holiday/WFH flags, worked minutes, and late/early flags vs shift."""
	# company-scope: n/a (own records)
	employee = _get_employee_for_user(frappe.session.user)
	if not employee:
		return {"days": {}}

	today = getdate(now_datetime())
	try:
		year = int(year) if year not in (None, "") else today.year
		month = int(month) if month not in (None, "") else today.month
	except (TypeError, ValueError):
		year, month = today.year, today.month

	# Validate to avoid "day is out of range for month"
	year = max(2000, min(2100, year))
	# Clamp month to valid range (frontend or API might send 0 or 13)
	if month < 1:
		month += 12
		year -= 1
	if month > 12:
		year += (month - 1) // 12
		month = ((month - 1) % 12) + 1
	year = max(2000, min(2100, year))

	start_date = getdate(f"{year}-{month:02d}-01")
	if month == 12:
		next_month = getdate(f"{year + 1}-01-01")
	else:
		next_month = getdate(f"{year}-{month + 1:02d}-01")
	end_date = add_days(next_month, -1)

	details = _get_attendance_details(employee, start_date, end_date)
	attendance_times = _get_attendance_times_map(employee, start_date, end_date)
	checkins = _get_checkins_map(employee, start_date, end_date)
	holiday_info = _get_holiday_info(employee, start_date, end_date)
	holidays = set(holiday_info)
	regularized = _get_regularized_days(employee, start_date, end_date)
	leave_days = _get_leave_days(employee, start_date, end_date)
	wfh_days = _get_wfh_days(employee, start_date, end_date)
	outside_geo = _get_outside_geo_map(employee, start_date, end_date)
	request_days = _get_request_days(employee, start_date, end_date)
	emp = frappe.db.get_value("Employee", employee, ["date_of_joining", "relieving_date"], as_dict=True) or {}
	joined = getdate(emp.get("date_of_joining")) if emp.get("date_of_joining") else None
	relieved = getdate(emp.get("relieving_date")) if emp.get("relieving_date") else None

	result = {}
	threshold_cache = {}
	shift_cache = {}
	current = start_date
	while current <= end_date:
		date_str = current.strftime("%Y-%m-%d")
		att = details.get(current)
		status = (att or {}).get("status")
		lv = leave_days.get(current)
		wf = wfh_days.get(current)
		leave_type = (att or {}).get("leave_type") or None
		if not status and current in holidays:
			status = "Holiday"
		if not status and lv and not lv["half"]:
			# an approved full-day leave not marked yet (a day ahead, or today): show it
			status, leave_type = "On Leave", lv["leave_type"]

		# The ATTENDANCE record is the source of truth for both times, and the punch only
		# fills a gap it leaves. That ordering is the rule the calendar is meant to follow:
		# a day's out-time arrives the next day, once auto-attendance has written it, and
		# any correction HR made on the Attendance record therefore outranks the raw punch
		# instead of being overwritten by it.
		#
		# The punch is still read, because "next day from Attendance" never arrives at all
		# in three cases and the day would otherwise keep a dash forever: no Attendance row
		# (a Sunday auto-attendance skips as a holiday), an Attendance that was never
		# submitted (_get_attendance_times_map filters docstatus 1), and a submitted
		# Attendance whose out_time is still null because the OUT punch landed after
		# auto-attendance ran.
		#
		# For the out-time that fallback is limited to days already past. On TODAY the out
		# is left blank until Attendance carries it, so the calendar does not start showing
		# a live out-time the moment someone punches -- which is the behaviour the rule
		# describes. The in-time has no such limit: today's check-in shows straight away.
		#
		# worked_minutes, the late/early flags and the day colouring all key off these two,
		# so this decides more than the label.
		#
		# Restored 09-10. Merging the Changes(HP) batch brought UAT's punch-first ordering
		# across with the rest of the file and undid this, which main had chosen
		# deliberately on 12-09 (290afa3), four days AFTER the punch-first change it
		# reverses. The calendar is the one place these two branches disagree on purpose.
		ci = checkins.get(current, {})
		fallback = attendance_times.get(current, {})
		check_in_str = fallback.get("in_time") or ci.get("check_in")
		check_out_str = fallback.get("out_time")
		if not check_out_str and current < today:
			check_out_str = ci.get("check_out")

		worked_minutes = None
		late_coming = 0
		late_minutes = None
		early_leaving = 0
		required_minutes = None
		in_min = _clock_minutes(check_in_str)
		out_min = _clock_minutes(check_out_str)
		in_sec, out_sec = _clock_seconds(check_in_str), _clock_seconds(check_out_str)
		if in_sec is not None and out_sec is not None and out_sec > in_sec:
			worked_minutes = int((out_sec - in_sec) / 60)

		# Every time on the day is read against THAT day's shift: the one its Attendance was
		# marked under, else the employee's assigned / default shift at the punch.
		shift = None
		if check_in_str or (att or {}).get("status") == "Half Day" or (lv and lv["half"]) or (wf and wf["half"]):
			shift = _day_shift(employee, current, (att or {}).get("shift"), shift_cache)
		halves = _day_halves(att, lv, wf, in_min, out_min, shift)
		if shift and in_min is not None:
			late_minutes, late_coming = _lateness(in_min, shift, halves)
		if shift and out_min is not None and in_min is not None and worked_minutes is not None:
			if _from_shift_start(out_min, shift) < shift["span"]:
				early_leaving = 1
		if worked_minutes is not None:
			required_minutes = _full_day_minutes(shift["name"] if shift else None, current, threshold_cache)

		geo = outside_geo.get(current) if not wf else None

		# Two half-day leaves on this date (first + second half): a whole day of leave. The
		# box shows L; the hover names each half's leave type.
		two = (lv or {}).get("two_halves")
		if two:
			halves = [{"kind": "leave", "label": f"Leave ({h['leave_type']})"} for h in two]

		need_full = required_minutes
		if need_full is None:
			need_full = 240 if current.weekday() == 5 else 480
		leave_full = bool(two) or status == "On Leave" or bool(lv and not lv["half"])
		look = _day_look({
			"day": current,
			"today": today,
			"status": status,
			"employed": (not joined or current >= joined) and (not relieved or current <= relieved),
			"leave_full": leave_full,
			"leave_half": not leave_full and any(h["kind"] == "leave" for h in (halves or [])),
			"leave_first": bool(halves) and halves[0]["kind"] == "leave",
			"wfh": bool(wf) or status == "Work From Home",
			"wfh_half": bool(wf and wf["half"]),
			"holiday": current in holidays,
			"weekly_off": bool((holiday_info.get(current) or {}).get("weekly_off")),
			"punches": "both" if worked_minutes is not None else ("one" if (check_in_str or check_out_str) else "none"),
			"worked": worked_minutes,
			"need_full": need_full,
			"need_half": _half_day_minutes(shift["name"] if shift else None, current, need_full, threshold_cache),
			"request": request_days.get(current),
			"late": bool(late_coming and check_in_str),
			"geo": bool(geo),
		})

		result[date_str] = {
			"status": status,
			"check_in": check_in_str,
			"check_out": check_out_str,
			"holiday": 1 if current in holidays else 0,
			"holiday_name": (holiday_info.get(current) or {}).get("description"),
			"weekly_off": 1 if (holiday_info.get(current) or {}).get("weekly_off") else 0,
			"regularized": 1 if current in regularized else 0,
			"wfh": 1 if wf else 0,
			"wfh_half": 1 if wf and wf["half"] else 0,
			"leave_type": leave_type or (lv["leave_type"] if lv else None),
			"halves": halves,
			"worked_minutes": worked_minutes,
			"required_minutes": required_minutes,
			"late_coming": late_coming,
			"late_minutes": late_minutes,
			"early_leaving": early_leaving,
			"shift": shift["name"] if shift else None,
			"shift_start": shift["start_label"] if shift else None,
			"shift_end": shift["end_label"] if shift else None,
			"late_grace": shift["grace"] if shift else None,
			"late_marking": 1 if shift and shift["late_on"] else 0,
			"out_of_geo": 1 if geo else 0,
			"geo_reason": (geo or {}).get("reason") if geo else None,
			"look": look,
			"leave_halves": two or None,
		}
		current = add_days(current, 1)

	return {
		"start_date": start_date.strftime("%Y-%m-%d"),
		"end_date": end_date.strftime("%Y-%m-%d"),
		"days": result,
	}


# ---------------------------------------------------------------------------------------
# Half days, shift-wise times and outside geo-fence punches for the calendar
# ---------------------------------------------------------------------------------------

HALF_LABEL = {"present": "Present", "absent": "Absent", "wfh": "WFH", "open": "Working"}


def _clock_seconds(value):
	"""'HH:MM[:SS[.ffffff]]' (or a datetime / time) to seconds after midnight."""
	if value in (None, ""):
		return None
	if hasattr(value, "hour"):
		return value.hour * 3600 + value.minute * 60 + value.second
	s = str(value).strip()
	if "T" in s:
		s = s.split("T")[-1]
	if " " in s:
		s = s.split(" ")[-1]
	parts = s.split(".")[0].split(":")
	try:
		return int(parts[0]) * 3600 + int(parts[1]) * 60 + (int(parts[2]) if len(parts) > 2 else 0)
	except (ValueError, IndexError):
		return None


def _clock_minutes(value):
	sec = _clock_seconds(value)
	return None if sec is None else sec // 60


def _td_minutes(value):
	if value is None:
		return None
	if hasattr(value, "total_seconds"):
		return int(value.total_seconds() // 60) % 1440
	return _clock_minutes(value)


def _shift_row(name, cache):
	key = ("shift", name)
	if key not in cache:
		row = frappe.db.get_value(
			"Shift Type", name,
			["name", "start_time", "end_time", "enable_late_entry_marking", "late_entry_grace_period"],
			as_dict=True,
		)
		if row:
			start, end = _td_minutes(row.start_time), _td_minutes(row.end_time)
			if start is None or end is None:
				row = None
			else:
				span = (end - start) % 1440 or 1440   # an overnight shift wraps past midnight
				row = {
					"name": row.name,
					"start": start,
					"span": span,
					"start_label": f"{start // 60:02d}:{start % 60:02d}",
					"end_label": f"{end // 60:02d}:{end % 60:02d}",
					"late_on": bool(row.enable_late_entry_marking),
					"grace": int(row.late_entry_grace_period or 0),
				}
		cache[key] = row
	return cache[key]


def _day_shift(employee, day, attendance_shift, cache):
	name = attendance_shift
	if not name:
		try:
			from hrms.hr.doctype.shift_assignment.shift_assignment import get_employee_shift

			found = get_employee_shift(employee, get_datetime(f"{day} 12:00:00"), True)
			if found and found.get("shift_type"):
				name = found["shift_type"].name
		except Exception:
			name = None
	return _shift_row(name, cache) if name else None


def _from_shift_start(minute, shift):
	"""Minutes from the shift's start to `minute`, read on the shift's own clock (so a punch
	just after midnight on a night shift is not 20 hours early)."""
	d = minute - shift["start"]
	if d < -720:
		d += 1440
	elif d > 1080 and shift["span"] < 1080:
		d -= 1440
	return d


def _lateness(in_min, shift, halves=None):
	"""(minutes late, 1/0 late) for the day's first punch.

	Counted from the shift's start, or from the middle of the shift when the first half was
	leave, WFH or absent (the employee was due in the office only for the second half).
	Late follows the Shift Type: only when HR switched late-entry marking on, and only past
	that shift's own grace period."""
	due = 0
	if halves and halves[0]["kind"] in ("leave", "wfh", "absent"):
		due = shift["span"] / 2
	minutes = int(max(_from_shift_start(in_min, shift) - due, 0))
	return minutes, (1 if shift["late_on"] and minutes > shift["grace"] else 0)


def _period(value):
	v = (value or "").strip().lower()
	if v.startswith("first"):
		return "first"
	if v.startswith("second"):
		return "second"
	return None


def _worked_half(in_min, out_min, shift):
	""""first" / "second": the half of the shift the punches cover more of; None without a
	punch or a shift. With no OUT yet, the day is read as half a shift from the IN."""
	if in_min is None or not shift:
		return None
	half = shift["span"] / 2
	a = _from_shift_start(in_min, shift)
	b = _from_shift_start(out_min, shift) if out_min is not None else a + half
	if b <= a:
		b = a + half
	first = max(0, min(b, half) - max(a, 0))
	second = max(0, min(b, shift["span"]) - max(a, half))
	return "first" if first >= second else "second"


def _day_halves(att, lv, wf, in_min, out_min, shift):
	"""[first half, second half] for a half day, each {"kind", "label"}; None for a whole day.

	A half-day Leave or WFH is placed on the half its application names (First / Second
	Half). Older applications that name none are placed by the punches against the day's
	shift: the half the employee was in for is the worked half, so the leave / WFH is the
	other. A Half Day marked for short hours (no leave) is read the same way: the half the
	employee was not there for is the Absent one.
	"""
	att = att or {}
	status = att.get("status")
	marked_half = status == "Half Day"

	leave_half = None
	if marked_half and att.get("leave_type"):
		leave_half = {"kind": "leave", "label": f"Leave ({att['leave_type']})",
			"period": _period((lv or {}).get("period"))}
	elif lv and lv["half"] and status in (None, "", "Half Day", "Present", "Work From Home"):
		leave_half = {"kind": "leave", "label": f"Leave ({lv['leave_type']})", "period": _period(lv.get("period"))}

	wfh_half = None
	if wf and wf["half"] and status not in ("On Leave", "Absent"):
		wfh_half = {"kind": "wfh", "label": HALF_LABEL["wfh"], "period": _period(wf.get("period"))}

	if not (leave_half or wfh_half or marked_half):
		return None

	worked = _worked_half(in_min, out_min, shift)

	if leave_half and wfh_half:
		special, other = leave_half, dict(wfh_half)
	elif leave_half or wfh_half:
		special = leave_half or wfh_half
		if marked_half and (att.get("half_day_status") or "") == "Absent":
			other = {"kind": "absent"}
		elif status or in_min is not None:
			other = {"kind": "present"}
		else:
			other = {"kind": "open"}       # not marked yet: the other half is still to be worked
	else:
		# Half Day for short hours: one half worked, the other Absent
		if (att.get("half_day_status") or "") == "Present":
			return None
		special, other = {"kind": "absent", "label": "Absent", "period": None}, {"kind": "present"}
		special["period"] = "first" if worked == "second" else "second"

	period = special.get("period")
	if not period and other.get("period"):
		period = "second" if other["period"] == "first" else "first"
	if not period:
		# the leave / WFH half is the one the punches do not cover; first when there are none
		period = "first" if worked != "first" else "second"
	special_out = {"kind": special["kind"], "label": special["label"]}
	other_out = {"kind": other["kind"], "label": other.get("label") or HALF_LABEL[other["kind"]]}
	return [special_out, other_out] if period == "first" else [other_out, special_out]


def _get_holiday_info(employee, from_date, to_date):
	"""{date: {description, weekly_off}} from the employee's holiday list."""
	holiday_list = get_holiday_list_for_employee(employee, raise_exception=False)
	if not holiday_list:
		return {}
	rows = frappe.get_all(
		"Holiday",
		filters={"parent": holiday_list, "holiday_date": ["between", [from_date, to_date]]},
		fields=["holiday_date", "description", "weekly_off"],
	)
	out = {}
	for r in rows:
		text = frappe.utils.strip_html(r.description or "").strip()
		out[getdate(r.holiday_date)] = {"description": text, "weekly_off": r.weekly_off}
	return out


def _get_regularized_days(employee, from_date, to_date):
	"""Dates whose check-in or check-out an approved correction request edited.

	Only the dates of rows with Edit Check-in / Edit Check-out ticked, on requests that are
	approved (submitted, and Approved where the workflow is on), and never On Duty -- the same
	edits the monthly limit of 4 counts. An On Duty or plain WFH request is not a correction."""
	state = "AND IFNULL(p.workflow_state, '') IN ('', 'Approved')" if frappe.db.has_column("Attendance Request", "workflow_state") else ""
	rows = frappe.db.sql(
		f"""SELECT DISTINCT d.attendance_date FROM `tabAttendance Request Detail` d
		    JOIN `tabAttendance Request` p ON p.name = d.parent AND d.parenttype = 'Attendance Request'
		    WHERE p.employee = %s AND p.docstatus = 1 AND IFNULL(p.reason, '') != 'On Duty' {state}
		      AND (d.edit_check_in = 1 OR d.edit_check_out = 1)
		      AND d.attendance_date BETWEEN %s AND %s""",
		(employee, from_date, to_date),
	)
	return {getdate(r[0]) for r in rows}


def _get_attendance_details(employee, from_date, to_date):
	records = frappe.get_all(
		"Attendance",
		filters={
			"employee": employee,
			"attendance_date": ["between", [from_date, to_date]],
			"docstatus": 1,
		},
		fields=["attendance_date", "status", "leave_type", "leave_application", "half_day_status", "shift"],
	)
	return {getdate(d.attendance_date): d for d in records}


def _get_leave_days(employee, from_date, to_date):
	"""Approved leave per date: {date: {leave_type, half, period}}."""
	has_period = frappe.db.has_column("Leave Application", "custom_half_day_period")
	fields = ["name", "leave_type", "from_date", "to_date", "half_day", "half_day_date"]
	if has_period:
		fields.append("custom_half_day_period")
	apps = frappe.get_all(
		"Leave Application",
		filters={
			"employee": employee,
			"docstatus": 1,
			"status": "Approved",
			"from_date": ["<=", to_date],
			"to_date": [">=", from_date],
		},
		fields=fields,
		order_by="from_date asc",
	)
	out = {}
	for a in apps:
		day = max(getdate(a.from_date), getdate(from_date))
		last = min(getdate(a.to_date), getdate(to_date))
		half_on = getdate(a.half_day_date) if a.half_day and a.half_day_date else (
			getdate(a.from_date) if a.half_day and a.from_date == a.to_date else None
		)
		while day <= last:
			entry = {
				"name": a.name,
				"leave_type": a.leave_type,
				"half": day == half_on,
				"period": a.get("custom_half_day_period") if day == half_on else None,
			}
			out[day] = _with_other_half(out.get(day), entry)
			day = add_days(day, 1)
	return out


_HALF_ORDER = {"First Half": 0, "Second Half": 1}


def _with_other_half(prev, entry):
	"""The day's leave once `entry` is added to `prev`.

	A first-half and a second-half application on one date are a whole day of leave; the
	day keeps both halves (`two_halves`, first half first) so the calendar can name each
	type. Read as the Attendance Summary reads them (attendance_summary_helpers.two_halves):
	the same half applied twice (older data) is still one half, and a full-day application
	wins over a half."""
	if not prev:
		return entry
	if prev["half"] and entry["half"]:
		if prev.get("period") and prev.get("period") == entry.get("period"):
			return entry
		halves = sorted(
			[{"period": h.get("period"), "leave_type": h["leave_type"]} for h in (prev, entry)],
			key=lambda h: _HALF_ORDER.get(h["period"], 2),
		)
		return {"name": entry["name"], "leave_type": halves[0]["leave_type"], "half": False, "period": None, "two_halves": halves}
	if not prev["half"] and entry["half"]:
		return prev
	return entry


def _get_wfh_days(employee, from_date, to_date):
	"""Approved Work From Home per date, across the request's whole range: {date: {half, period}}.

	A half-day request is half on its first date (the requests carry one half-day flag and no
	separate half-day date)."""
	if not frappe.db.exists("DocType", "Work From Home Request"):
		return {}
	meta = frappe.get_meta("Work From Home Request")
	fields = ["date"] + [f for f in ("to_date", "half_day", "custom_half_day_period") if meta.has_field(f)]
	rows = frappe.get_all(
		"Work From Home Request",
		filters={
			"employee": employee,
			"status": ["in", ["Approved", "Live"]],
			"date": ["<=", to_date],
		},
		fields=fields,
	)
	out = {}
	for r in rows:
		first = getdate(r.date)
		last = getdate(r.get("to_date") or r.date)
		if last < getdate(from_date):
			continue
		day = max(first, getdate(from_date))
		while day <= min(last, getdate(to_date)):
			half = bool(r.get("half_day")) and day == first
			if day not in out or not half:
				out[day] = {"half": half, "period": r.get("custom_half_day_period") if half else None}
			day = add_days(day, 1)
	return out


def _get_outside_geo_map(employee, from_date, to_date):
	"""Punches flagged outside the shift location's geo-fence (the flag HR's
	"Outside Geo-Location Check-ins" list reads): {date: {"reason", "log_type"}}."""
	if not frappe.db.has_column("Employee Checkin", "custom_outside_location"):
		return {}
	fields = ["time", "log_type"] + [
		f for f in ("custom_outside_reason", "custom_checkin_type")
		if frappe.db.has_column("Employee Checkin", f)
	]
	rows = frappe.get_all(
		"Employee Checkin",
		filters={
			"employee": employee,
			"custom_outside_location": 1,
			"time": ["between", [from_date, add_days(to_date, 1)]],
		},
		fields=fields,
		order_by="time asc",
	)
	out = {}
	for r in rows:
		day = getdate(r.time)
		if day > getdate(to_date) or day in out:
			continue
		out[day] = {
			"reason": r.get("custom_outside_reason") or r.get("custom_checkin_type") or "",
			"log_type": r.log_type,
		}
	return out


def _full_day_minutes(shift_name, day, cache):
	"""Minutes of work that make `day` a full day under `shift_name`; None when unknown.

	Changes(HP) HRMS #22: the calendar measured every Saturday against a fixed four hours, so
	Reena Sheta's HO Saturdays (10 and 17 Oct: 3h59m, marked Present against HO's own
	3.75-hour Saturday threshold) were painted as short. The line now comes from the
	thresholds HR set on the employee's Shift Type -- the half-day and absent pair, and
	Saturday's own pair on a Saturday, read as the Attendance Summary reads them. A day is
	full at the higher of the two, as in attendance_summary_helpers._whs.

	A shift that sets no threshold gets None, and the calendar keeps its old 8h / 4h. The
	summary's other fallback, span x full-day percentage, is not used here: "Warehouse
	Production - Day" is an 08:00-22:00 window with no thresholds, and 97% of it would have
	painted ten-hour days as short.
	"""
	if not shift_name:
		return None
	from alpinos.alpinos_development.report.attendance_summary.attendance_summary_helpers import (
		_shift_thresholds,
	)

	half_t, absent_t = _shift_thresholds(shift_name, getdate(day).weekday() == 5, cache)
	hours = max(half_t, absent_t)
	return int(round(hours * 60)) if hours else None


def _half_day_minutes(shift_name, day, full_minutes, cache):
	"""Minutes that make `day` at least a half day: the Shift Type's absent threshold (below
	it the day is Absent), else half of the full day."""
	if shift_name:
		from alpinos.alpinos_development.report.attendance_summary.attendance_summary_helpers import (
			_shift_thresholds,
		)

		half_t, absent_t = _shift_thresholds(shift_name, getdate(day).weekday() == 5, cache)
		if half_t and absent_t:
			return int(round(min(half_t, absent_t) * 60))
	return int(full_minutes / 2) if full_minutes else None


def _get_request_days(employee, from_date, to_date):
	"""Dates an approved Attendance Request marks: {date: "full" | "half"}.

	Approved = submitted, and Approved where the workflow is on; a rejected or cancelled
	request is never read, so the day keeps its own look. Work From Home requests are WFH
	days, not here. A request with Check-in / Check-out rows marks those rows' dates, any
	other its From-To range; its Half Day Date is a half."""
	state = "AND IFNULL(p.workflow_state, '') IN ('', 'Approved')" if frappe.db.has_column("Attendance Request", "workflow_state") else ""
	reqs = frappe.db.sql(
		f"""SELECT p.name, p.from_date, p.to_date, p.half_day, p.half_day_date
		    FROM `tabAttendance Request` p
		    WHERE p.employee = %s AND p.docstatus = 1 AND IFNULL(p.reason, '') != 'Work From Home' {state}
		      AND ((p.from_date <= %s AND IFNULL(p.to_date, p.from_date) >= %s)
		        OR EXISTS (SELECT 1 FROM `tabAttendance Request Detail` d WHERE d.parent = p.name
		                   AND d.parenttype = 'Attendance Request' AND d.attendance_date BETWEEN %s AND %s))""",
		(employee, to_date, from_date, from_date, to_date),
		as_dict=True,
	)
	if not reqs:
		return {}
	detail = {}
	for r in frappe.get_all(
		"Attendance Request Detail",
		filters={"parent": ["in", [r.name for r in reqs]], "parenttype": "Attendance Request"},
		fields=["parent", "attendance_date"],
	):
		if r.attendance_date:
			detail.setdefault(r.parent, set()).add(getdate(r.attendance_date))
	lo, hi = getdate(from_date), getdate(to_date)
	out = {}
	for r in reqs:
		days = detail.get(r.name)
		if not days:
			days, d = set(), max(getdate(r.from_date), lo)
			while d <= min(getdate(r.to_date or r.from_date), hi):
				days.add(d)
				d = add_days(d, 1)
		half_on = getdate(r.half_day_date or r.from_date) if r.half_day else None
		for d in days:
			if lo <= d <= hi:
				out[d] = "half" if d == half_on and out.get(d) != "full" else "full"
	return out


# ---------------------------------------------------------------------------------------
# The day's look (Hetvi 9 Dec 2026, DASHBOARD CALENDAR.xlsx): one colour and the sheet's
# symbols for each day. The half-day two-colour split is gone; a half day reads from its
# symbols (L, ½, 🏠) instead.
#   tone:  green / orange / red / purple / yellow / blue / neutral / none
#   marks: "L" (drawn right after the date), then "half", "wfh", "check", "warn", "cross", "R", "H"
#   label: the sheet's Final Status, shown on hover
# ---------------------------------------------------------------------------------------


def _look(tone, marks, label):
	return {"tone": tone, "marks": marks, "label": label}


def _day_look(f):
	"""The look of one day from its facts `f` (built in get_monthly_attendance)."""
	if not f["employed"]:
		return _look("none", [], "")
	day, today, status = f["day"], f["today"], f["status"] or ""
	leave = "full" if f["leave_full"] else ("half" if f["leave_half"] else None)
	wfh = None if not f["wfh"] else ("half" if f["wfh_half"] else "full")
	holiday_label = "Week Off" if f["weekly_off"] else "Holiday"

	if day > today:
		if leave == "full":
			return _look("purple", ["L"], "Scheduled Leave")
		if leave == "half":
			return _look("purple", ["L", "half"] + (["wfh"] if wfh else []), "Scheduled Half Day Leave")
		if wfh:
			return _look("blue", ["half", "wfh"] if wfh == "half" else ["wfh"], "Scheduled WFH" if wfh == "full" else "Scheduled Half Day WFH")
		if f["holiday"]:
			return _look("neutral", ["H"], holiday_label)
		return _look("none", [], "")

	if leave == "full":
		return _look("purple", ["L"], "Full Day Leave")

	req = f["request"]
	if req and status in ("", "Present", "Half Day", "Work From Home"):
		if req == "half" or status == "Half Day":
			return _look("yellow", ["half", "R"], "Half Day")
		return _look("green", ["check", "R"], "Present")

	punches, worked = f["punches"], f["worked"]
	pending = day == today and punches != "both"   # today, still at work or not in yet

	def met(need):
		return worked is not None and need is not None and worked + 1 >= need

	full, half = f["need_full"], f["need_half"]

	if f["holiday"]:
		if punches == "none" or pending:
			return _look("neutral", ["H"], holiday_label)
		if punches == "one":
			return _look("orange", ["warn"], "Holiday / Week Off – Missing Punch")
		if met(full):
			return _look("green", ["check"], "Worked on Holiday / Week Off")
		return _look("orange", ["warn"], "Holiday / Week Off – Hours Shortage")

	if leave == "half" and wfh:
		marks = ["L", "half", "wfh"]
		both_ok = ("Half Day Leave + Half Day WFH" if f["leave_first"] else "Half Day WFH + Half Day Leave")
		if pending:
			return _look("yellow", marks, both_ok)
		if punches == "none":
			return _look("red", marks + ["cross"], "Half Day Leave + Half Day Absent")
		if punches == "one":
			return _look("orange", marks + ["warn"], "Leave + WFH Missing Punch")
		if met(half):
			return _look("yellow", marks, both_ok)
		return _look("orange", marks + ["warn"], "Leave + WFH Hours Shortage")

	if leave == "half":
		marks = ["L", "half"]
		if pending:
			return _look("yellow", marks, "Half Day Leave")
		if punches == "none":
			return _look("red", marks + ["cross"], "Half Day Leave + Half Day Absent")
		if punches == "one":
			return _look("orange", marks + ["warn"], "Half Day Leave + Missing Check-Out")
		if met(full):
			return _look("yellow", marks + ["check"], "Half Day Leave + Excess Working Hours")
		if met(half):
			return _look("yellow", marks, "Half Day Present + Half Day Leave")
		return _look("orange", marks + ["warn"], "Half Day Leave + Hours Shortage")

	if wfh == "full":
		if pending:
			return _look("blue", ["wfh"], "WFH")
		if punches == "none":
			return _look("red", ["wfh", "cross"], "WFH – Absent")
		if punches == "one":
			return _look("orange", ["wfh", "warn"], "WFH – Missing Check-Out")
		if met(full):
			return _look("blue", ["wfh", "check"], "WFH – Present")
		return _look("orange", ["wfh", "warn"], "WFH – Hours Shortage")

	if wfh == "half":
		marks = ["half", "wfh"]
		if pending:
			return _look("blue", marks, "Half Day WFH")
		if punches == "none":
			return _look("red", marks + ["cross"], "Absent – Half Day WFH Approved")
		if punches == "one":
			return _look("orange", marks + ["warn"], "Half Day WFH – Missing Punch")
		if met(full):
			return _look("green", marks + ["check"], "Half Day Office + Half Day WFH")
		return _look("orange", marks + ["warn"], "Half Day WFH – Hours Shortage")

	if pending:
		return _look("none", [], "")
	if punches == "none":
		if status == "Absent":
			return _look("red", ["cross"], "Absent")
		if status == "Present":
			return _look("green", ["check"], "Present")   # marked Present without punches
		if status == "Half Day":
			return _look("orange", ["warn"], "Half Day – Hours Shortage")
		return _look("none", [], "")                    # not marked yet
	if punches == "one":
		return _look("orange", ["warn"], "Missing Check-Out")
	if met(full):
		label = "Present"
		if f["late"]:
			label += " + Late Entry"
		if f["geo"]:
			label += " + Geo Violation"
		return _look("green", ["check"], label)
	if met(half):
		return _look("orange", ["warn"], "Half Day – Hours Shortage")
	return _look("orange", ["warn"], "Absent – Hours Shortage")


def _get_attendance_times_map(employee, from_date, to_date):
	"""Fallback: in_time/out_time from Attendance when Employee Checkin has no data."""
	records = frappe.get_all(
		"Attendance",
		filters={
			"employee": employee,
			"attendance_date": ["between", [from_date, to_date]],
			"docstatus": 1,
		},
		fields=["attendance_date", "in_time", "out_time"],
	)
	out = {}
	for d in records:
		dt = getdate(d["attendance_date"])
		in_t, out_t = d.get("in_time"), d.get("out_time")
		if in_t is not None or out_t is not None:
			out[dt] = {
				"in_time": in_t.strftime("%H:%M:%S") if hasattr(in_t, "strftime") else (str(in_t).split(" ")[-1][:8] if in_t else None),
				"out_time": out_t.strftime("%H:%M:%S") if hasattr(out_t, "strftime") else (str(out_t).split(" ")[-1][:8] if out_t else None),
			}
	return out


def _get_checkins_map(employee, from_date, to_date):
	records = frappe.get_all(
		"Employee Checkin",
		filters={"employee": employee, "time": ["between", [from_date, add_days(to_date, 1)]]},
		fields=["time", "log_type"],
		order_by="time asc",
	)

	result = {}
	for log in records:
		t = log.get("time")
		if t is None:
			continue
		log_date = getdate(t)
		# Handle both datetime and string (e.g. ISO from JSON)
		if hasattr(t, "strftime"):
			log_time = t.strftime("%H:%M:%S")
		else:
			t_str = str(t).strip()
			if " " in t_str:
				log_time = t_str.split(" ")[-1][:8]  # "HH:MM:SS" or "HH:MM:SS.ffffff"
			elif "T" in t_str:
				log_time = t_str.split("T")[-1][:8]
			else:
				log_time = t_str[:8] if len(t_str) >= 8 else t_str
		if ":" not in log_time:
			continue
		if log_date not in result:
			result[log_date] = {"check_in": None, "check_out": None}

		if log["log_type"] == "IN":
			if not result[log_date]["check_in"]:
				result[log_date]["check_in"] = log_time
		else:
			result[log_date]["check_out"] = log_time

	return result


@frappe.whitelist()
def check_in(latitude=None, longitude=None, image=None, checkin_type=None, checkin_reason=None):
    # company-scope: n/a (own records)
    if not frappe.has_permission("Employee Checkin", "create"):
        frappe.throw("You do not have permission to Check In.")

    employee = _get_employee_for_user(frappe.session.user)
    if not employee:
        frappe.throw("No Employee linked to this user.")
    today_last = _get_today_last_checkin(employee)
    if _employee_no_biometric(employee):
        if today_last:
            frappe.throw("You can only Check In once per day.")
    else:
        if today_last and today_last[0]["log_type"] == "IN":
            frappe.throw("You are already Checked In.")

    # No-Biometric companies must capture a live photo at check-in.
    if _employee_no_biometric(employee) and not image:
        frappe.throw("A live photo is required to Check In.")

    values = {"doctype": "Employee Checkin", "employee": employee, "log_type": "IN"}

    # optional geolocation (coerce to float for the distance calc)
    if latitude is not None:
        values["latitude"] = flt(latitude)
    if longitude is not None:
        values["longitude"] = flt(longitude)

    # biometric + web check-in rules: restrict to the Shift Location radius and require a
    # type (+ reason for 'Other'); skipped on an approved-WFH day.
    if _web_checkin_rules_active(employee) and not _approved_wfh_today(employee):
        enabled, radius_km = _web_checkin_config()
        coords = _shift_location_coords(employee, now_datetime())
        if coords and coords.get("latitude") is not None and (latitude is not None and longitude is not None):
            from hrms.hr.utils import get_distance_between_coordinates

            distance_m = get_distance_between_coordinates(
                flt(coords.latitude), flt(coords.longitude), flt(latitude), flt(longitude)
            )
            if distance_m <= radius_km * 1000.0:
                frappe.throw(
                    "Please use biometric device to checkin"
                )

        # Changes(HP) HRMS #14: "Other" was removed from the check-in reasons, and with it
        # the free-text reason that only "Other" asked for. Refused here too, so a caller
        # going straight at the endpoint cannot put it back.
        checkin_type = (checkin_type or "").strip()
        if checkin_type not in ("Client/Vendor", "Shoot", "Meeting"):
            frappe.throw("Please select a valid check-in type.")
        values["custom_checkin_type"] = checkin_type

    doc = frappe.get_doc(values)
    doc.insert()
    _save_checkin_image(doc.name, image)
    return {"status": "IN", "time": doc.time}


@frappe.whitelist()
def is_within_shift_location(latitude, longitude):
    # company-scope: n/a (own records)
    employee = _get_employee_for_user(frappe.session.user)
    if not employee:
        return {"within_location": False}

    if _employee_no_biometric(employee):
        return {"within_location": False}

    if _web_checkin_rules_active(employee):
        enabled, radius_km = _web_checkin_config()
        coords = _shift_location_coords(employee, now_datetime())
        if coords and coords.get("latitude") is not None and (latitude is not None and longitude is not None):
            from hrms.hr.utils import get_distance_between_coordinates

            distance_m = get_distance_between_coordinates(
                flt(coords.latitude), flt(coords.longitude), flt(latitude), flt(longitude)
            )
            if distance_m <= radius_km * 1000.0:
                return {"within_location": True}

    return {"within_location": False}


@frappe.whitelist()
def get_today_wfh_request():
	# company-scope: n/a (own records)
	employee = _get_employee_for_user(frappe.session.user)
	if not employee:
		return None
	today = getdate(now_datetime())
	result = frappe.db.get_value(
		"Work From Home Request",
		{"employee": employee, "date": today, "status": ["in", ["Draft", "Approved", "Live"]]},
		["name", "status"],
		as_dict=True, order_by="name asc"
	)
	if not result:
		return None
	tasks = frappe.get_all(
		"Work From Home Task",
		filters={"parent": result.name},
		fields=["task_name", "status"],
		order_by="idx asc",
	)
	result["tasks"] = tasks
	return result


@frappe.whitelist()
def save_wfh_tasks(wfh_request, tasks):
	tasks = frappe.parse_json(tasks)
	doc = frappe.get_doc("Work From Home Request", wfh_request)
	assert_company(doc, ptype="write")
	doc.tasks = []
	for t in tasks:
		doc.append("tasks", {"task_name": t.get("task_name"), "status": t.get("status")})
	doc.save(ignore_permissions=True)
	return True


@frappe.whitelist()
def check_out(latitude=None, longitude=None, checkout_reason=None, outside_reason=None, outside_remarks=None, image=None):
    # company-scope: n/a (own records)
    if not frappe.has_permission("Employee Checkin", "create"):
        frappe.throw("You do not have permission to Check Out.")

    employee = _get_employee_for_user(frappe.session.user)
    if not employee:
        frappe.throw("No Employee linked to this user.")
    # allow a dashboard checkout as long as there's any check-in today (the last log's
    # type is irrelevant; an eSSL OUT may be latest but the employee still checks out here).
    if not _get_today_first_checkin(employee):
        frappe.throw("You must Check In today before Check Out.")

    # No-Biometric companies must capture a live photo at check-out and can only check out once.
    if _employee_no_biometric(employee):
        if not image:
            frappe.throw("A live photo is required to Check Out.")
        last_out = _get_today_last_checkout(employee)
        if last_out:
            frappe.throw("You have already Checked Out today.")

    values = {"doctype": "Employee Checkin", "employee": employee, "log_type": "OUT"}

    # optional geolocation (coerce to float for the distance calc)
    if latitude is not None:
        values["latitude"] = flt(latitude)
    if longitude is not None:
        values["longitude"] = flt(longitude)

    # biometric + web check-in rules: within the radius the employee must check out on the
    # device too, so the dashboard is only for outside-office checkouts. Skipped on WFH days.
    if _web_checkin_rules_active(employee) and not _approved_wfh_today(employee):
        enabled, radius_km = _web_checkin_config()
        coords = _shift_location_coords(employee, now_datetime())
        if coords and coords.get("latitude") is not None and (latitude is not None and longitude is not None):
            from hrms.hr.utils import get_distance_between_coordinates

            distance_m = get_distance_between_coordinates(
                flt(coords.latitude), flt(coords.longitude), flt(latitude), flt(longitude)
            )
            if distance_m <= radius_km * 1000.0:
                frappe.throw(
                    "Please use biometric device to check out"
                )

    # Structured outside-location reason (Client/Vendor, Shoot, Meeting, Other + remarks).
    reason = (str(outside_reason).strip() if outside_reason else "")
    remarks = (str(outside_remarks).strip() if outside_remarks else "")
    if reason:
        values["custom_outside_reason"] = reason
        if remarks:
            values["custom_outside_remarks"] = remarks
        # Also satisfy the geofence override's "reason required" check + keep a readable trail.
        values["checkout_reason"] = f"{reason}: {remarks}" if (reason == "Other" and remarks) else reason
    elif checkout_reason is not None and str(checkout_reason).strip():
        values["checkout_reason"] = str(checkout_reason).strip()

    doc = frappe.get_doc(values)
    doc.insert()
    _save_checkin_image(doc.name, image)
    in_time = _get_today_first_checkin(employee)[0]["time"]
    elapsed_seconds = int((doc.time - in_time).total_seconds())
    
    # Check if there's a Work From Home Request for today (Approved or Draft)
    today = getdate(now_datetime())
    wfh_request = frappe.db.get_value(
        "Work From Home Request",
        {
            "employee": employee,
            "date": today,
            "status": ["in", ["Draft", "Approved", "Live"]]
        },
        "name", order_by="name asc"
    )
    
    return {
        "status": "OUT", 
        "time": doc.time, 
        "elapsed_seconds": max(elapsed_seconds, 0),
        "wfh_request": wfh_request,
        "show_task_dialog": bool(wfh_request)
    }

@frappe.whitelist()
def log_frontend_action(action, log_type=None, details=None):
    employee = _get_employee_for_user(frappe.session.user)
    try:
        frappe.get_doc({
            "doctype": "Employee Checkin Log",
            "employee": employee,
            "user": frappe.session.user,
            "action": action,
            "log_type": log_type,
            "details": details,
            "ip_address": getattr(frappe.request, "remote_addr", ""),
            "request_path": getattr(frappe.request, "path", "")
        }).insert(ignore_permissions=True)
    except Exception:
        pass
