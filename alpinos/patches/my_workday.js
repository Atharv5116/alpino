const root = root_element;
const q = (s) => root.querySelector(s);
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
// The calendar keeps the earlier My Attendance Calendar look: each day is coloured by its
// working hours, a half day fades from the first half's colour into the second's, and WFH /
// regularized days carry a symbol instead of a colour of their own.
const TINT = {
  full: ["#ecfdf5", "#a7f3d0"], short: ["#fff3e0", "#ffb74d"], absent: ["#fef2f2", "#fca5a5"],
  leave: ["#f5f3ff", "#ddd6fe"], holiday: ["#f1f5f9", "#cbd5e1"], none: ["#f9fafb", "#e5e7eb"],
};
// a WFH half is a working half
const HALF_TINT = { present: "#d1fae5", wfh: "#d1fae5", absent: "#fee2e2", leave: "#ede9fe", open: "#f3f4f6" };
function circ(fill, stroke, inner) {
  return '<svg viewBox="0 0 14 14" fill="none"><circle cx="7" cy="7" r="6.5" fill="' + fill + '" stroke="' + stroke + '" stroke-width="0.8"/>' + inner + "</svg>";
}
const ICON = {
  full: circ("#e2e8f0", "#94a3b8", '<path d="M4 7l2 2 4-4" stroke="#16a34a" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>'),
  short: circ("#ffedd5", "#fdba74", '<text x="7" y="10.5" text-anchor="middle" font-size="8" fill="#c2410c" font-weight="700">!</text>'),
  absent: circ("#fee2e2", "#fca5a5", '<path d="M4.5 4.5l5 5M9.5 4.5l-5 5" stroke="#dc2626" stroke-width="1.4" stroke-linecap="round"/>'),
  half: circ("#fef9c3", "#fde047", '<text x="7" y="10" text-anchor="middle" font-size="9" fill="#854d0e">½</text>'),
  leave: circ("#ede9fe", "#c4b5fd", '<text x="7" y="10" text-anchor="middle" font-size="9" fill="#6d28d9">L</text>'),
  holiday: circ("#e2e8f0", "#94a3b8", '<text x="7" y="10" text-anchor="middle" font-size="9" fill="#475569">H</text>'),
  wfh: circ("#dbeafe", "#93c5fd", '<path d="M3 7.5L7 4l4 3.5" stroke="#2563eb" stroke-width="1" stroke-linecap="round"/><path d="M4.5 7.5v3h2V9h1v1.5h2v-3" stroke="#2563eb" stroke-width="0.9" stroke-linecap="round" stroke-linejoin="round"/>'),
  reg: circ("#cffafe", "#67e8f9", '<text x="7" y="10" text-anchor="middle" font-size="8.5" fill="#0e7490" font-weight="700">R</text>'),
  geo: circ("#fce7f3", "#f9a8d4", '<path d="M7 3.1a2.4 2.4 0 0 0-2.4 2.4c0 1.8 2.4 4.5 2.4 4.5s2.4-2.7 2.4-4.5A2.4 2.4 0 0 0 7 3.1z" fill="#db2777"/><circle cx="7" cy="5.5" r="0.85" fill="#fff"/>'),
};

const todayKey = frappe.datetime.get_today();
let workday = null;
const monthData = {};

function esc(s) {
  return (s == null ? "" : String(s)).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}
function pad2(n) { return (n < 10 ? "0" : "") + n; }
function hm(min) {
  if (min == null || isNaN(min)) return "";
  min = Math.round(min);
  const h = Math.floor(min / 60), m = min % 60;
  return h ? (m ? h + "h " + pad2(m) + "m" : h + "h") : m + "m";
}
function hhmm(t) {
  if (!t) return "";
  let s = String(t).trim();
  if (s.indexOf("T") !== -1) s = s.split("T")[1];
  if (s.indexOf(" ") !== -1) s = s.split(" ").pop();
  const p = s.split(":");
  return p.length >= 2 ? pad2(parseInt(p[0], 10)) + ":" + p[1] : s;
}
function ampm(t) {
  const v = hhmm(t);
  if (!v) return "";
  let [h, m] = v.split(":").map((x) => parseInt(x, 10));
  const ap = h >= 12 ? "PM" : "AM";
  h = h % 12 || 12;
  return pad2(h) + ":" + pad2(m) + " " + ap;
}
function keyOf(y, m, d) { return y + "-" + pad2(m) + "-" + pad2(d); }
function dmy(key) { return key ? key.slice(8, 10) + "-" + key.slice(5, 7) + "-" + key.slice(0, 4) : ""; }
function dayLabel(key) { const p = key.split("-"); return parseInt(p[2], 10) + " " + MON[parseInt(p[1], 10) - 1]; }
function shiftText(o) { return o && o.shift ? o.shift + " Shift" + (o.shift_start ? ", " + ampm(o.shift_start) + " to " + ampm(o.shift_end) : "") : ""; }
function leaveName(t) { return /leave|off/i.test(t || "") ? t : (t || "") + " Leave"; }

/* ------------------------------------------------------------------ check in / out
   Carried over from the "Employee Check In / Out" widget: the same server calls, camera
   capture for no-biometric companies, geo-fence rule, check-in type, WFH task update and the
   outside-office checkout reason. */
let startTime = null, timer = null, latitude = null, longitude = null;
let noBiometric = false, capturedImage = null, webCheckinRules = false, approvedWFH = false;
let checkinType = null, checkinReason = null;
const stateEl = q("#mw-state"), timerEl = q("#mw-timer");
q("#mw-btn-in").addEventListener("click", checkIn);
q("#mw-btn-out").addEventListener("click", checkOut);

function setState(text, kind) {
  stateEl.textContent = text;
  stateEl.title = text;
  stateEl.className = "mw-st " + (kind || "");
}
function btn(which, disabled) {
  const el = q(which === "btn-in" ? "#mw-btn-in" : "#mw-btn-out");
  el.disabled = !!disabled;
}
function formatDuration(ms) {
  ms = Math.max(ms || 0, 0);
  const h = String(Math.floor(ms / 3600000)).padStart(2, "0");
  const m = String(Math.floor((ms % 3600000) / 60000)).padStart(2, "0");
  const s = String(Math.floor((ms % 60000) / 1000)).padStart(2, "0");
  return `${h}:${m}:${s}`;
}
function startTimer(t) {
  startTime = t;
  if (timer) clearInterval(timer);
  timer = setInterval(() => { timerEl.textContent = formatDuration(new Date() - startTime); }, 1000);
}
function stopTimer() { if (timer) clearInterval(timer); }
function setPausedTimer(seconds) { timerEl.textContent = formatDuration((seconds || 0) * 1000); }
function resetUI() {
  const lv = workday && workday.today && workday.today.leave;
  if (lv && !lv.half) setState("On Leave", "leave"); else setState("Not Checked In", "none");
  btn("btn-in", false); btn("btn-out", true); timerEl.textContent = "00:00:00";
}
function showError(err) {
  let msg = err;
  try { msg = JSON.parse(err).message || err; } catch (e) {}
  setState(String(msg).slice(0, 60), "error");
  btn("btn-in", true); btn("btn-out", true); stopTimer(); timerEl.textContent = "00:00:00";
}

function loadStatus() {
  frappe.call({
    method: "alpinos.attendance_widget.get_status",
    silent: true,
    callback(r) {
      if (r.exc) { resetUI(); return; }
      const m = r.message || {};
      noBiometric = !!m.no_biometric; webCheckinRules = !!m.web_checkin_rules; approvedWFH = !!m.approved_wfh;
      if (m.status === "IN") {
        setState("Checked In", "in"); btn("btn-in", true); btn("btn-out", false);
        if (m.last_time) startTimer(new Date(m.last_time));
        return;
      }
      if (m.status === "OUT") {
        stopTimer(); setState("Checked Out", "out"); btn("btn-in", true); btn("btn-out", true);
        setPausedTimer(m.elapsed_seconds);
        return;
      }
      resetUI();
    },
  });
}

function fetchLocation(callback) {
  if (!navigator.geolocation) {
    frappe.msgprint({ message: "Geolocation is not supported by your current browser", title: "Geolocation Error", indicator: "red" });
    if (callback) callback();
    return;
  }
  frappe.dom.freeze("Fetching your geolocation...");
  navigator.geolocation.getCurrentPosition(
    function (position) {
      latitude = position.coords.latitude; longitude = position.coords.longitude;
      frappe.dom.unfreeze();
      if (callback) callback();
    },
    function (error) {
      frappe.dom.unfreeze();
      let msg = "Unable to retrieve your location";
      if (error) msg += `<br><br>ERROR(${error.code}): ${error.message}`;
      frappe.msgprint({ message: msg, title: "Geolocation Error", indicator: "red" });
      if (callback) callback();
    }
  );
}

// Live camera only: gallery upload is intentionally not offered. Needs HTTPS (or localhost).
function openCameraDialog(onCapture, onCancel) {
  let stream = null;
  function stopStream() { if (stream) { stream.getTracks().forEach((t) => t.stop()); stream = null; } }
  const d = new frappe.ui.Dialog({
    title: "Capture Live Photo",
    primary_action_label: "Capture",
    primary_action() {
      const video = d.$body.find("video.cam-video")[0];
      const canvas = d.$body.find("canvas.cam-canvas")[0];
      if (!video || !video.videoWidth) { frappe.msgprint("Camera is not ready yet. Please wait a moment and try again."); return; }
      canvas.width = video.videoWidth; canvas.height = video.videoHeight;
      canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
      const dataUrl = canvas.toDataURL("image/jpeg", 0.8);
      stopStream(); d.hide(); onCapture(dataUrl);
    },
    secondary_action_label: "Cancel",
    secondary_action() { stopStream(); d.hide(); if (onCancel) onCancel(); },
  });
  d.$body.html(`
    <p style="color:#64748b;font-size:13px;margin-bottom:8px;">Position your face in the frame and click <b>Capture</b>. Live camera only, uploading from the gallery is not allowed.</p>
    <video class="cam-video" autoplay playsinline muted style="width:100%;border-radius:8px;background:#000;max-height:340px;object-fit:contain;"></video>
    <canvas class="cam-canvas" style="display:none;"></canvas>
    <div class="cam-error" style="color:#b91c1c;font-size:13px;margin-top:8px;display:none;"></div>`);
  d.onhide = function () { stopStream(); };
  d.show();
  const video = d.$body.find("video.cam-video")[0];
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    d.$body.find(".cam-error").text("Live camera is not supported by this browser/device.").show();
    return;
  }
  navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" }, audio: false })
    .then((s) => { stream = s; video.srcObject = s; })
    .catch((err) => {
      d.$body.find(".cam-error").text("Unable to access the camera: " + ((err && err.message) || err) + ". The camera needs permission and an HTTPS (or localhost) connection.").show();
    });
}

function afterPunch() { loadStatus(); loadWorkday(); delete monthData[monthKey(new Date())]; loadMonth(view.y, view.m, true); loadDays(); }

function checkIn() {
  frappe.call({ method: "alpinos.attendance_widget.log_frontend_action", args: { action: "WIDGET_CHECKIN_CLICK", log_type: "IN", details: "User clicked Check In button on My Workday." }, silent: true });
  btn("btn-in", true);
  const submitCheckin = function () {
    frappe.call({
      method: "alpinos.attendance_widget.check_in",
      args: { latitude: latitude, longitude: longitude, image: capturedImage, checkin_type: checkinType, checkin_reason: checkinReason },
      callback(r) {
        capturedImage = null; checkinType = null; checkinReason = null;
        if (r.exc) { showError(r.exc); btn("btn-in", false); return; }
        frappe.show_alert({ message: "Checked In", indicator: "green" });
        afterPunch();
      },
    });
  };
  fetchLocation(function () {
    if (!latitude || !longitude) { btn("btn-in", false); return; }
    if (noBiometric) {
      openCameraDialog(function (img) { capturedImage = img; submitCheckin(); }, function () { btn("btn-in", false); });
    } else if (webCheckinRules && !approvedWFH) {
      frappe.call({
        method: "alpinos.attendance_widget.is_within_shift_location",
        args: { latitude: latitude, longitude: longitude },
        callback(r) {
          if (r.message && r.message.within_location) {
            frappe.dom.unfreeze();
            btn("btn-in", false);
            frappe.throw("Please use biometric device to checkin");
          } else {
            showCheckinTypeDialog(function (sel) { checkinType = sel.type; checkinReason = sel.reason; submitCheckin(); }, function () { btn("btn-in", false); });
          }
        },
      });
    } else {
      submitCheckin();
    }
  });
}

// HRMS #14: three reasons only, no free text on check-in.
function showCheckinTypeDialog(onConfirm, onCancel) {
  const d = new frappe.ui.Dialog({
    title: "Check In",
    primary_action_label: "Check In",
    primary_action() {
      const type = (d.$body.find(".checkin-type-select").val() || "").trim();
      if (!type) { frappe.msgprint("Please select a check-in type."); return; }
      d.hide(); onConfirm({ type: type, reason: null });
    },
    secondary_action_label: "Cancel",
    secondary_action() { d.hide(); if (onCancel) onCancel(); },
  });
  d.$body.html(`
    <p style="color:#64748b;margin-bottom:12px;font-size:13px;">Select the reason for check-in.</p>
    <select class="form-control checkin-type-select" style="margin-bottom:10px;">
      <option value="">Select the reason</option><option value="Client/Vendor">Client/Vendor</option><option value="Shoot">Shoot</option><option value="Meeting">Meeting</option>
    </select>`);
  d.show();
}

function checkOut() {
  frappe.call({ method: "alpinos.attendance_widget.log_frontend_action", args: { action: "WIDGET_CHECKOUT_CLICK", log_type: "OUT", details: "User clicked Check Out button on My Workday before any confirm dialogs." }, silent: true });
  frappe.confirm("Are you sure you want to check out?", function () {
    btn("btn-out", true);
    const afterCapture = function () {
      fetchLocation(function () {
        const proceedCheckout = function () {
          frappe.call({
            method: "alpinos.attendance_widget.get_today_wfh_request",
            silent: true,
            callback(r) {
              if (r.message) {
                showWFHTaskDialog(r.message, function (tasks) {
                  frappe.call({
                    method: "alpinos.attendance_widget.save_wfh_tasks",
                    args: { wfh_request: r.message.name, tasks: JSON.stringify(tasks) },
                    callback(sr) {
                      if (sr.exc) { frappe.msgprint("Could not save tasks. Please try again."); btn("btn-out", false); return; }
                      doCheckOut();
                    },
                  });
                }, function () { btn("btn-out", false); });
              } else {
                doCheckOut();
              }
            },
          });
        };
        // Biometric employees inside the office radius check out on the device.
        if (webCheckinRules && !noBiometric && !approvedWFH) {
          frappe.call({
            method: "alpinos.attendance_widget.is_within_shift_location",
            args: { latitude: latitude, longitude: longitude },
            callback(res) {
              if (res.message && res.message.within_location) { frappe.msgprint("Please use biometric device to check out"); btn("btn-out", false); return; }
              proceedCheckout();
            },
          });
        } else {
          proceedCheckout();
        }
      });
    };
    if (noBiometric) openCameraDialog(function (img) { capturedImage = img; afterCapture(); }, function () { btn("btn-out", false); });
    else afterCapture();
  }, function () { btn("btn-out", false); });
}

function getExcMessage(exc) {
  if (!exc) return "";
  let parsed = exc;
  if (typeof exc === "string") { try { parsed = JSON.parse(exc); } catch (e) { return (exc || "").toLowerCase(); } }
  if (Array.isArray(parsed)) { const last = parsed[parsed.length - 1]; return (typeof last === "string" ? last : (last && last.message) || "").toLowerCase(); }
  return ((parsed && parsed.message) || String(parsed)).toLowerCase();
}
function doCheckOut(outside) {
  const args = { latitude: latitude, longitude: longitude };
  if (capturedImage) args.image = capturedImage;
  if (outside && outside.reason) { args.outside_reason = outside.reason; if (outside.remarks) args.outside_remarks = outside.remarks; }
  frappe.call({
    method: "alpinos.attendance_widget.check_out",
    args: args,
    silent: true,
    callback(r) {
      if (r.exc) { handleCheckoutError(r); return; }
      capturedImage = null;
      frappe.show_alert({ message: "Checked Out", indicator: "green" });
      stopTimer(); setPausedTimer(r.message ? r.message.elapsed_seconds : 0);
      afterPunch();
    },
    error(r) { handleCheckoutError(r); },
  });
}
function handleCheckoutError(r) {
  if (!r) { btn("btn-out", false); return; }
  const errMsg = getExcMessage(r.exc);
  if (errMsg.indexOf("provide a reason") !== -1 || errMsg.indexOf("outside the office location") !== -1) {
    frappe.hide_msgprint();
    showCheckoutReasonDialog(function (outside) { doCheckOut(outside); });
    btn("btn-out", false);
    return;
  }
  showError(r.exc); btn("btn-out", false);
}
function showCheckoutReasonDialog(onConfirm) {
  const d = new frappe.ui.Dialog({
    title: "Reason for Check Out (Outside Office)",
    primary_action_label: "Check Out",
    primary_action() {
      const reason = (d.$body.find(".checkout-reason-select").val() || "").trim();
      const remarks = (d.$body.find(".checkout-remarks-input").val() || "").trim();
      if (!reason) { frappe.msgprint("Please select a reason for checking out from outside the office location."); return; }
      if (reason === "Other" && !remarks) { frappe.msgprint("Please add an explanation for 'Other'."); return; }
      d.hide(); onConfirm({ reason: reason, remarks: remarks });
    },
    secondary_action_label: "Cancel",
    secondary_action() { d.hide(); btn("btn-out", false); },
  });
  d.$body.html(`
    <p style="color:#64748b;margin-bottom:12px;font-size:13px;">You are checking out from outside the office location. Please select a reason.</p>
    <select class="form-control checkout-reason-select" style="margin-bottom:10px;">
      <option value="">Select reason...</option><option value="Client/Vendor">Client/Vendor</option><option value="Shoot">Shoot</option><option value="Meeting">Meeting</option><option value="Other">Other</option>
    </select>
    <textarea class="form-control checkout-remarks-input" rows="2" placeholder="Explanation / remarks (required for 'Other')" style="display:none;"></textarea>`);
  d.$body.find(".checkout-reason-select").on("change", function () { d.$body.find(".checkout-remarks-input").toggle($(this).val() === "Other"); });
  d.show();
}
function showWFHTaskDialog(wfhData, onConfirm, onCancel) {
  const statusOptions = `<option value="">Select...</option><option value="Completed">Completed</option><option value="In Progress">In Progress</option><option value="Pending">Pending</option>`;
  const d = new frappe.ui.Dialog({
    title: "Work From Home: Daily Task Update",
    primary_action_label: "Save & Check Out",
    primary_action() {
      const tasks = []; let valid = true;
      d.$body.find(".wfh-task-row").each(function () {
        const taskName = $(this).find(".wfh-task-name").val().trim();
        const status = $(this).find(".wfh-task-status").val();
        if (!taskName && !status) return;
        if (!taskName) { frappe.msgprint("Task Name is required for all rows."); valid = false; return false; }
        if (!status) { frappe.msgprint("Status is required for all rows."); valid = false; return false; }
        tasks.push({ task_name: taskName, status: status });
      });
      if (!valid) return;
      if (!tasks.length) { frappe.msgprint("Please add at least one task before checking out."); return; }
      d.hide(); onConfirm(tasks);
    },
    secondary_action_label: "Cancel",
    secondary_action() { d.hide(); onCancel(); },
  });
  d.$body.html(`
    <p style="color:#64748b;margin-bottom:14px;font-size:13px;">You have a Work From Home request for today. Please update your task details before checking out.</p>
    <table class="table table-bordered table-condensed" style="margin-bottom:8px;">
      <thead style="background:#f8fafc;"><tr><th style="width:55%">Task Name <span style="color:red">*</span></th><th style="width:35%">Status <span style="color:red">*</span></th><th style="width:10%"></th></tr></thead>
      <tbody class="wfh-task-body"></tbody>
    </table>
    <button class="btn btn-xs btn-default wfh-add-row" style="margin-top:4px;">+ Add Row</button>`);
  function addRow(taskName, status) {
    const $row = $(`<tr class="wfh-task-row"><td><input type="text" class="form-control input-xs wfh-task-name" placeholder="Enter task name"></td><td><select class="form-control input-xs wfh-task-status">${statusOptions}</select></td><td style="text-align:center;vertical-align:middle;"><button class="btn btn-xs btn-danger wfh-remove-row" title="Remove">\xd7</button></td></tr>`);
    if (taskName) $row.find(".wfh-task-name").val(taskName);
    if (status) $row.find(".wfh-task-status").val(status);
    d.$body.find(".wfh-task-body").append($row);
  }
  if (wfhData.tasks && wfhData.tasks.length) wfhData.tasks.forEach((t) => addRow(t.task_name, t.status)); else addRow();
  d.$body.on("click", ".wfh-remove-row", function () { $(this).closest("tr").remove(); if (!d.$body.find(".wfh-task-row").length) addRow(); });
  d.$body.on("click", ".wfh-add-row", function () { addRow(); });
  d.show();
}

/* ---------------------------------------------------------- today, counts, people */
function loadWorkday() {
  frappe.call({
    method: "alpinos.my_workday.get_workday",
    silent: true,
    callback(r) {
      if (r.exc) return;
      workday = r.message || {};
      renderToday(); renderCounts(); renderMoments(); renderPulse();
    },
  });
}

// The earlier card, plus the check-in time and where it was made.
function renderToday() {
  const t = workday.today, box = q("#mw-att-info"), geo = q("#mw-geo");
  const fi = t && t.first_in;
  if (!fi) { box.style.display = "none"; return; }
  q("#mw-in").textContent = ampm(fi.time);
  if (t.wfh && fi.source === "Web") { geo.textContent = "WFH approved"; geo.className = "mw-pill dot purple"; }
  else if (fi.outside) { geo.textContent = "Outside geo-fence"; geo.className = "mw-pill dot orange"; }
  else { geo.textContent = "Inside geo-fence"; geo.className = "mw-pill dot green"; }
  box.style.display = "";
}

// Attendance Regularization and every leave balance as number cards, all in one row.
function renderCounts() {
  const g = workday.regularization, rows = workday.leave_balances || [];
  let html = "";
  if (g) {
    html += '<div class="mw-nc" data-go="reg" title="New Attendance Request"><div class="t">Attendance Regularization</div><div class="v">' +
      (g.exempt ? "No limit" : esc(g.left) + "<small>of " + esc(g.cap) + " left</small>") + "</div></div>";
  }
  rows.forEach((r) => {
    html += '<div class="mw-nc" data-go="leave" title="Leave balance"><div class="t">' + esc(leaveName(r.leave_type)) + '</div><div class="v">' + esc(r.left) + "</div></div>";
  });
  const box = q("#mw-counts");
  box.innerHTML = html;
  box.style.display = html ? "" : "none";
  box.querySelectorAll(".mw-nc").forEach((el) => el.addEventListener("click", () => {
    if (el.dataset.go === "reg") frappe.new_doc("Attendance Request");
    else frappe.set_route("query-report", "Employee Leave Balance", workday && workday.employee ? { employee: workday.employee } : {});
  }));
}

function row(name, sub, right) {
  return '<div class="mw-row"><div class="l"><b>' + esc(name) + "</b>" + (sub ? "<span>" + esc(sub) + "</span>" : "") + '</div><div class="r">' + right + "</div></div>";
}
function renderMoments() {
  const m = workday.moments || {}, bd = m.birthdays || [], an = m.anniversaries || [];
  q("#mw-bd-count").textContent = bd.length;
  q("#mw-an-count").textContent = an.length;
  q("#mw-bd").innerHTML = bd.length ? bd.map((r) => row(r.employee_name, r.designation, "<span>" + esc(dayLabel(r.date)) + "</span>")).join("")
    : '<div class="mw-empty">No birthdays this month</div>';
  q("#mw-an").innerHTML = an.length ? an.map((r) => row(r.employee_name, r.designation,
    "<span>" + esc(dayLabel(r.date)) + '</span><span class="y">' + r.years + (r.years === 1 ? " yr" : " yrs") + "</span>")).join("")
    : '<div class="mw-empty">No work anniversaries this month</div>';
}
function renderPulse() {
  const p = workday.pulse || {}, lv = p.on_leave || [], wf = p.on_wfh || [];
  q("#mw-pl-lv").textContent = lv.length;
  q("#mw-pl-wf").textContent = wf.length;
  const where = (r) => [r.designation, r.branch || r.department].filter(Boolean).join(", ");
  const dates = (r) => {
    const a = r.from_date, b = r.to_date;
    return "<span>" + esc(!b || b === a ? dmy(a) : dmy(a) + " to " + dmy(b)) + "</span>" +
      (r.part && r.part !== "Full Day" ? '<span class="p">' + esc(r.part) + "</span>" : "");
  };
  q("#mw-onleave").innerHTML = lv.length ? lv.map((r) => row(r.employee_name, where(r), dates(r))).join("") : '<div class="mw-empty">No one on leave today</div>';
  q("#mw-onwfh").innerHTML = wf.length ? wf.map((r) => row(r.employee_name, where(r), dates(r))).join("") : '<div class="mw-empty">No one on WFH today</div>';
}

/* --------------------------------------------------------------------- the month */
const view = { y: 0, m: 0 };
function monthKey(d) { return d.getFullYear() + "-" + pad2(d.getMonth() + 1); }
function fetchMonth(y, m, cb) {
  const k = y + "-" + pad2(m);
  if (monthData[k]) { cb(monthData[k]); return; }
  frappe.call({
    method: "alpinos.attendance_widget.get_monthly_attendance",
    args: { year: y, month: m },
    silent: true,
    callback(r) { if (r.exc) return; monthData[k] = (r.message && r.message.days) || {}; cb(monthData[k]); },
  });
}

function shortHours(it, key) {
  if (it.worked_minutes == null) return false;
  const need = it.required_minutes != null ? it.required_minutes : (new Date(key + "T00:00:00").getDay() === 6 ? 240 : 480);
  return it.worked_minutes + 1 < need;
}

// What a day looks like: its colour from the working hours, its icon, and the WFH /
// regularized symbols. The rules for the day (halves, late from the day's shift, geo-fence,
// regularized) all come from the server.
function dayLook(it, key) {
  const look = { tint: "none", icon: "", wfh: !!it.wfh, reg: !!it.regularized };
  const s = it.status;
  if (it.holiday && (!s || s === "Holiday")) return Object.assign(look, { tint: "holiday", icon: "holiday" });
  if (it.halves && it.halves.length === 2) return Object.assign(look, { half: true, icon: "half" });
  if (s === "On Leave") return Object.assign(look, { tint: "leave", icon: "leave" });
  if (s === "Absent") return Object.assign(look, it.check_in ? { tint: "short", icon: "short" } : { tint: "absent", icon: "absent" });
  if (s === "Half Day") return Object.assign(look, { tint: "short", icon: "half" });
  if (it.check_in) {
    if (!it.check_out) return key < todayKey ? Object.assign(look, { tint: "short", icon: "short" }) : look;   // today: still at work
    return Object.assign(look, shortHours(it, key) ? { tint: "short", icon: "short" } : { tint: "full", icon: "full" });
  }
  if (s === "Present" || s === "Work From Home") return Object.assign(look, { tint: "full", icon: "full" });
  return look;
}

function tooltip(it, key, look) {
  const parts = [key, look.half ? "Half day" : (it.status || "Not marked")];
  if (it.check_in || it.check_out) parts.push("In: " + (hhmm(it.check_in) || "—") + " Out: " + (hhmm(it.check_out) || "—"));
  if (it.worked_minutes != null) parts.push(hm(it.worked_minutes) + " worked" + (it.required_minutes ? " of " + hm(it.required_minutes) : ""));
  const extra = [];
  if (look.half) extra.push("First half: " + it.halves[0].label + ", Second half: " + it.halves[1].label);
  else if (it.status === "On Leave" && it.leave_type) extra.push(leaveName(it.leave_type));
  if (it.wfh) extra.push("Work From Home" + (it.wfh_half ? " (half day)" : ""));
  if (it.regularized) extra.push("Regularized");
  if (it.late_coming && it.check_in) extra.push("Late " + hm(it.late_minutes) + " after shift start");
  if (it.out_of_geo) extra.push("Punch outside the geo-fence" + (it.geo_reason ? " (" + it.geo_reason + ")" : ""));
  if (it.holiday) extra.push(it.weekly_off ? "Weekly Off" : (it.holiday_name || "Holiday"));
  if (it.shift) extra.push(shiftText(it));
  return parts.join(" — ") + (extra.length ? " — " + extra.join(". ") + "." : "");
}

function renderCalendar(days) {
  const cal = q("#mw-cal");
  const first = new Date(view.y, view.m - 1, 1), total = new Date(view.y, view.m, 0).getDate();
  let html = "";
  for (let i = 0; i < first.getDay(); i++) html += '<div class="mw-day blank"></div>';
  for (let d = 1; d <= total; d++) {
    const key = keyOf(view.y, view.m, d), it = days[key] || {};
    const look = dayLook(it, key);
    let style;
    if (look.half) {
      const a = HALF_TINT[it.halves[0].kind] || HALF_TINT.open, b = HALF_TINT[it.halves[1].kind] || HALF_TINT.open;
      style = "background:linear-gradient(105deg," + a + " 0%," + a + " 38%," + b + " 62%," + b + " 100%);border-color:#d1d5db";
    } else {
      style = "background:" + TINT[look.tint][0] + ";border-color:" + TINT[look.tint][1];
    }
    const late = it.late_coming && it.check_in;
    const icons = (look.wfh ? '<span title="Work From Home">' + ICON.wfh + "</span>" : "") +
      (look.reg ? '<span title="Regularized">' + ICON.reg + "</span>" : "") +
      (it.out_of_geo ? '<span title="Punch outside the geo-fence">' + ICON.geo + "</span>" : "") +
      (look.icon ? ICON[look.icon] : '<span style="color:#9ca3af">—</span>');
    let body = "";
    if (it.holiday && !it.weekly_off && it.holiday_name) body += '<span class="nm">' + esc(it.holiday_name) + "</span>";
    const badges = late ? '<em class="bdg late">&#128340; Late ' + esc(hm(it.late_minutes)) + "</em>" : "";
    if (badges) body += '<span class="bdgs">' + badges + "</span>";
    if (it.check_in || it.check_out) body += '<span class="tm">' + esc((hhmm(it.check_in) || "—") + " → " + (hhmm(it.check_out) || "—")) + "</span>";
    const cls = "mw-day" + (key === todayKey ? " today" : "") + (late ? " late" : "");
    html += '<div class="' + cls + '" data-key="' + key + '" style="' + style + '" title="' + esc(tooltip(it, key, look)) + '">' +
      '<span class="hd"><span class="dn">' + d + '</span><span class="ic">' + icons + "</span></span>" + body + "</div>";
  }
  cal.innerHTML = html;
}

function loadMonth(y, m, force) {
  view.y = y; view.m = m;
  q("#mw-month").textContent = MONTHS[m - 1] + " " + y;
  if (force) delete monthData[y + "-" + pad2(m)];
  fetchMonth(y, m, renderCalendar);
}
q("#mw-prev").addEventListener("click", () => { const d = new Date(view.y, view.m - 2, 1); loadMonth(d.getFullYear(), d.getMonth() + 1); });
q("#mw-next").addEventListener("click", () => { const d = new Date(view.y, view.m, 1); loadMonth(d.getFullYear(), d.getMonth() + 1); });

/* --------------------------------------------------------------- days this month */
function loadDays() {
  const y = parseInt(todayKey.slice(0, 4), 10), m = parseInt(todayKey.slice(5, 7), 10);
  fetchMonth(y, m, (days) => renderDays(days, y, m));
}
function renderDays(days, y, m) {
  const total = new Date(y, m, 0).getDate();
  const c = { present: 0, leave: 0, wfh: 0, absent: 0, remaining: 0, unmarked: 0 };
  let workedSum = 0, workedN = 0, late15 = 0, late30 = 0, working = 0;
  for (let d = 1; d <= total; d++) {
    const key = keyOf(y, m, d), it = days[key] || {};
    if (it.holiday && (!it.status || it.status === "Holiday")) continue;
    working++;
    if (key > todayKey) {
      // approved leave ahead is leave, not a day still to work
      if (it.status === "On Leave") c.leave++;
      else if (it.halves && it.halves.length === 2) it.halves.forEach((h) => { c[h.kind === "leave" ? "leave" : "remaining"] += 0.5; });
      else c.remaining++;
      continue;
    }
    if (it.halves && it.halves.length === 2) {
      it.halves.forEach((h) => { c[h.kind === "open" ? "remaining" : h.kind] += 0.5; });
    } else if (it.status === "Present") c[it.wfh && !it.wfh_half ? "wfh" : "present"]++;
    else if (it.status === "Work From Home") c.wfh++;
    else if (it.status === "On Leave") c.leave++;
    else if (it.status === "Absent") c.absent++;
    else if (it.status === "Half Day") { c.present += 0.5; c.absent += 0.5; }
    else if (key === todayKey) c[it.check_in ? "present" : "remaining"]++;
    else c.unmarked++;
    // Avg Working Hours: full weekdays only. Saturdays have their own shorter hours and a half day
    // is half a day, so mixing them in would pull the average below what a full day needs.
    const weekday = new Date(key + "T00:00:00").getDay() !== 6;
    const fullDay = !(it.halves && it.halves.length === 2) && (it.status === "Present" || it.status === "Work From Home");
    if (key < todayKey && weekday && fullDay && it.worked_minutes) {
      workedSum += it.worked_minutes; workedN++;
    }
    if (it.late_coming) { if ((it.late_minutes || 0) < 30) late15++; else late30++; }
  }
  const parts = [["Present", c.present, "#2e9e5b"], ["Leave", c.leave, "#8b5cf6"], ["Work From Home", c.wfh, "#3b82f6"], ["Absent", c.absent, "#cc2929"], ["Remaining", c.remaining, "#d9d9d9"]];
  if (c.unmarked) parts.push(["Not marked", c.unmarked, "#b0b0b0"]);
  q("#mw-total").textContent = working;
  const svg = q("#mw-donut"), keys = q("#mw-keys"), NS = "http://www.w3.org/2000/svg";
  svg.innerHTML = ""; keys.innerHTML = "";
  const r = 48, C = 2 * Math.PI * r, gap = 1.6;
  let at = 0;
  svg.setAttribute("aria-label", MONTHS[m - 1] + " " + y + " working days: " + parts.map((p) => p[0] + " " + p[1]).join(", ") + " of " + working);
  parts.forEach((p) => {
    const len = working ? (p[1] / working) * C : 0;
    if (len > 0) {
      const el = document.createElementNS(NS, "circle");
      el.setAttribute("class", "s"); el.setAttribute("cx", 60); el.setAttribute("cy", 60); el.setAttribute("r", r);
      el.setAttribute("stroke", p[2]); el.setAttribute("stroke-dasharray", Math.max(len - gap, 0.5) + " " + C); el.setAttribute("stroke-dashoffset", -at);
      const t = document.createElementNS(NS, "title"); t.textContent = p[0] + ": " + p[1] + " of " + working + " days";
      el.appendChild(t); svg.appendChild(el);
    }
    at += len;
    const k = document.createElement("div"); k.className = "k";
    k.innerHTML = `<i style="background:${p[2]}"></i>${p[0]}<b>${p[1]}<small>${p[1] === 1 ? "day" : "days"}</small></b>`;
    keys.appendChild(k);
  });
  q("#mw-avg").textContent = workedN ? hm(workedSum / workedN) : "0h";
  q("#mw-late15").textContent = late15;
  q("#mw-late30").textContent = late30;
}

/* ------------------------------------------------------------------------ start */
q("#mw-lg-wfh").innerHTML = ICON.wfh + "Work From Home";
q("#mw-lg-reg").innerHTML = ICON.reg + "Regularized";
q("#mw-lg-geo").innerHTML = ICON.geo + "Outside geo-fence";
loadStatus();
loadWorkday();
loadMonth(parseInt(todayKey.slice(0, 4), 10), parseInt(todayKey.slice(5, 7), 10));
loadDays();
