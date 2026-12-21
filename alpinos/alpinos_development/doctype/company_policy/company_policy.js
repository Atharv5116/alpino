// Company Policy: HR's policy form (Employee Policy Management 4.1-4.8, 14, 18.2).
//
// The actions follow the status (4.4): a draft is published; a published policy is updated
// (its content and attachments open for the next version), deactivated, previewed and its
// announcements reviewed. Emails are never sent from here: the system sends and retries them
// on its own (4.3), so the form only shows their status. The read-only states mirror the
// server's lock in company_policy.py, so HR is not sent into an error.

const CP_API = "alpinos.policy_management.api.";
const CP_HR_API = "alpinos.policy_management.hr_api.";
const CP_CRITERIA = "Selected Employees Based on Criteria";
const CP_CRITERIA_TABLES = [
	["departments", "department"],
	["designations", "designation"],
	["employment_types", "employment_type"],
];
// 18.4 Policy Announcement Status colours
const CP_ANNOUNCEMENT_COLOURS = {
	"Not Scheduled": "gray", Scheduled: "blue", Processing: "blue", Sent: "green",
	"Partially Sent": "orange", Failed: "red", Cancelled: "gray",
};
const CP_VERSION_COLOURS = { Scheduled: "blue", Active: "green", Superseded: "gray", Inactive: "red", Cancelled: "gray" };
const CP_RECIPIENT_COLOURS = { Queued: "blue", Sent: "green", Failed: "red", Skipped: "gray", Cancelled: "gray" };

frappe.ui.form.on("Company Policy", {
	refresh(frm) {
		frm.set_query("policy_category", () => ({ filters: { is_active: 1 } }));
		// Table MultiSelect: the query sits on the table field itself.
		frm.set_query("departments", () => ({ filters: frm.doc.company ? { company: frm.doc.company } : {} }));
		cp.style();
		cp.lock(frm);
		cp.intro(frm);
		cp.buttons(frm);
		cp.announcement_pill(frm);
		cp.render_versions(frm);
	},

	company: (frm) => cp.count_soon(frm),
	applicable_to: (frm) => cp.count_soon(frm),
	departments: (frm) => cp.count_soon(frm),
	designations: (frm) => cp.count_soon(frm),
	employment_types: (frm) => cp.count_soon(frm),
	departments_remove: (frm) => cp.count_soon(frm),
	designations_remove: (frm) => cp.count_soon(frm),
	employment_types_remove: (frm) => cp.count_soon(frm),

	preview_applicable_employees(frm) {
		if (!frm.doc.company) {
			frappe.msgprint(__("Select the Company first."));
			return;
		}
		cp.preview_employees(cp.criteria(frm.doc), frm.doc.policy_name);
	},
});

const cp = {
	esc: (v) => frappe.utils.escape_html(v == null ? "" : String(v)),
	date: (v) => (v ? frappe.datetime.str_to_user(v) : ""),
	pill: (label, colour) => (label ? `<span class="indicator-pill ${colour || "gray"} cp-pill">${cp.esc(__(label))}</span>` : ""),

	style() {
		if (document.getElementById("cp-style")) return;
		const css = `
			.cp-table-wrap { overflow-x: auto; border: 1px solid var(--border-color); border-radius: 8px; background: var(--fg-color); }
			.cp-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
			.cp-table th { background: var(--subtle-fg, var(--bg-color)); color: var(--text-muted); font-weight: 600; text-align: left;
				padding: 7px 10px; border-bottom: 1px solid var(--border-color); white-space: nowrap; }
			.cp-table td { padding: 7px 10px; border-bottom: 1px solid var(--border-color); color: var(--text-color); vertical-align: top; }
			.cp-table tbody tr:last-child td { border-bottom: 0; }
			.cp-table .num { text-align: right; white-space: nowrap; }
			.cp-table .nowrap { white-space: nowrap; }
			.cp-muted { color: var(--text-muted); }
			.cp-pill { white-space: nowrap; }
			.cp-count { font-size: 13px; margin-bottom: 10px; color: var(--text-color); }
			.cp-warn { background: var(--bg-orange, #fff4e5); color: var(--text-on-orange, #8a4b0f); border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; font-size: 13px; }
			.cp-ann { border: 1px solid var(--border-color); border-radius: 10px; margin-bottom: 12px; background: var(--fg-color); }
			.cp-ann-h { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 10px 12px; border-bottom: 1px solid var(--border-color); }
			.cp-ann-h b { color: var(--text-color); }
			.cp-ann-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px 16px; padding: 10px 12px; font-size: 12.5px; }
			.cp-ann-grid .k { color: var(--text-muted); font-size: 11.5px; }
			.cp-ann-grid .v { color: var(--text-color); }
			.cp-ann details { padding: 0 12px 10px; }
			.cp-ann summary { cursor: pointer; font-size: 12.5px; color: var(--text-color); padding: 4px 0 8px; }
			.cp-prev-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 10px 18px; margin-bottom: 14px; }
			.cp-prev-grid .k { color: var(--text-muted); font-size: 11.5px; }
			.cp-prev-grid .v { color: var(--text-color); font-weight: 500; }
			.cp-prev-desc { border-top: 1px solid var(--border-color); padding-top: 12px; margin-bottom: 14px; color: var(--text-color); }
			.cp-att { display: flex; align-items: center; gap: 10px; padding: 8px 10px; border: 1px solid var(--border-color); border-radius: 8px; margin-bottom: 6px; }
			.cp-att .n { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-color); }
			.cp-frame { width: 100%; height: 60vh; border: 1px solid var(--border-color); border-radius: 8px; margin-top: 8px; background: var(--bg-color); }
			.cp-empty { color: var(--text-muted); padding: 14px 4px; font-size: 13px; }
			.cp-confirm p { margin-bottom: 8px; color: var(--text-color); }
		`;
		$(`<style id="cp-style">${css}</style>`).appendTo("head");
	},

	is_published: (frm) => frm.doc.status === "Published",
	// The version employees see now: Company Policy Version is named {policy}-V{n}.
	current_version(frm) {
		const m = (frm.doc.current_version || "").match(/-V(\d+)$/);
		return m ? `${m[1]}.0` : "";
	},
	updating: (frm) => frm.doc.status === "Published" && cint(frm.doc.update_in_progress),

	// ------------------------------------------------------------------- read-only states
	lock(frm) {
		if (frm.doc.status === "Inactive") {
			// An inactive policy cannot be changed at all.
			frm.disable_form();
			return;
		}
		const published = cp.is_published(frm);
		const content_locked = published && !cint(frm.doc.update_in_progress);
		frm.set_df_property("company", "read_only", published ? 1 : 0);
		frm.set_df_property("description", "read_only", content_locked ? 1 : 0);
		frm.set_df_property("attachments", "read_only", content_locked ? 1 : 0);
	},

	intro(frm) {
		frm.set_intro("");
		if (frm.is_new()) return;
		const next = `${cint(frm.doc.version_count) + 1}.0`;
		if (frm.doc.status === "Draft") {
			frm.set_intro(__("Draft: not visible to employees and no email is sent. Click Publish Policy to publish version {0}.", [next]), "blue");
		} else if (cp.updating(frm)) {
			const current = cp.current_version(frm);
			frm.set_intro(
				__("Preparing version {0}. Change the description or attachments (and the Effective From date of the new version if needed), then click Publish Update.", [next]) +
					" " + (current
					? __("Employees keep version {0} until the new version becomes effective.", [current])
					: __("No version is effective yet.")),
				"orange"
			);
		} else if (frm.doc.status === "Published") {
			frm.set_intro(
				__("Published. The description and attachments are locked; click Update Policy to prepare version {0}. Visibility, assignment, Mandatory Acknowledgement and Effective From changes are saved without a new version and apply straight away.",
					[next]),
				"green"
			);
		} else if (frm.doc.status === "Inactive") {
			frm.set_intro(__("Inactive: removed from every employee's Policies page. Its versions, acknowledgements and announcements are kept for reference."), "red");
		}
	},

	// --------------------------------------------------------------------------- actions
	buttons(frm) {
		if (frm.is_new()) return;
		const status = frm.doc.status;
		if (status === "Draft") {
			frm.add_custom_button(__("Publish Policy"), () => cp.publish(frm)).addClass("btn-primary");
		} else if (cp.updating(frm)) {
			frm.add_custom_button(__("Publish Update"), () => cp.publish(frm)).addClass("btn-primary");
			frm.add_custom_button(__("Cancel Update"), () => cp.cancel_update(frm));
		} else if (status === "Published") {
			frm.add_custom_button(__("Update Policy"), () => cp.start_update(frm));
			frm.add_custom_button(__("Deactivate Policy"), () => cp.deactivate(frm));
		}
		if (status !== "Draft") {
			frm.add_custom_button(__("View Announcement History"), () => cp.announcement_history(frm));
		}
		frm.add_custom_button(__("Preview Policy"), () => cp.preview_policy(frm));
	},

	confirm(title, html, label, action) {
		const d = new frappe.ui.Dialog({
			title,
			fields: [{ fieldtype: "HTML", fieldname: "body" }],
			primary_action_label: label,
			primary_action: () => {
				d.hide();
				action();
			},
			secondary_action_label: __("Go Back"),
			secondary_action: () => d.hide(),
		});
		d.fields_dict.body.$wrapper.html(`<div class="cp-confirm">${html}</div>`);
		d.show();
		return d;
	},

	call(method, args, freeze_message) {
		return frappe.call({ method, args, freeze: true, freeze_message: freeze_message || __("Please wait...") });
	},

	async publish(frm) {
		if (frm.is_dirty() || frm.is_new()) {
			await frm.save();
		}
		const r = await frappe.call({ method: CP_HR_API + "publish_summary", args: { policy: frm.doc.name } });
		const s = r.message;
		if (!s) return;
		if (s.is_update && !s.content_changed) {
			frappe.msgprint({
				title: __("No New Version"),
				message: __("Nothing in the description or attachments has changed, so there is no new version to publish. Click Cancel Update to go back, or change the content first."),
				indicator: "orange",
			});
			return;
		}
		const date = cp.date(s.effective_from);
		// Before the one-time Initial Rollout (9) a published policy reaches nobody.
		const waits_for_rollout = s.show_to_employees && !s.rollout_done;
		const lines = [];
		lines.push(__("<b>{0}</b> will be published as version <b>{1}</b>.", [cp.esc(s.policy_name), s.next_version]));
		if (s.effective_now && waits_for_rollout) {
			lines.push(__("It is effective from {0} and is meant for <b>{1}</b> employees.", [date, s.count]));
		} else if (s.effective_now) {
			lines.push(__("It is effective from {0}, so it applies straight away to <b>{1}</b> employees.", [date, s.count]));
		} else if (s.is_update && s.current_version) {
			lines.push(__("It becomes effective on {0}. Until then employees keep version {1}.", [date, cp.esc(s.current_version)]));
		} else {
			lines.push(__("It becomes applicable on {0} to the employees matching the criteria ({1} today). Until then employees do not see it.", [date, s.count]));
		}
		if (s.replaces_scheduled) {
			lines.push(__("Version {0}, which was due to become effective on {1}, is replaced by this one.",
				[cp.esc(s.replaces_scheduled), cp.date(s.replaces_scheduled_from)]));
		}
		if (!s.show_to_employees) {
			lines.push(__("Show to Employees is off: employees will not see it and no announcement email is sent."));
		} else if (waits_for_rollout) {
			lines.push(__("No announcement email is sent until the Initial Rollout is run."));
		} else if (s.effective_now) {
			lines.push(__("The announcement email is sent to these employees now."));
		} else {
			lines.push(__("The announcement email is sent to these employees now. It tells them the policy is effective from {0}.", [date]));
		}
		// A policy already effective at the rollout is marked read by it, so nobody is asked to acknowledge.
		if (!(waits_for_rollout && s.effective_now)) {
			lines.push(s.mandatory
				? __("Employees must acknowledge it within three working days.")
				: __("Acknowledgement is not mandatory, except for new joiners completing their onboarding."));
		}
		let html = lines.map((l) => `<p>${l}</p>`).join("");
		if (!s.count) {
			html = `<div class="cp-warn">${__("No active employee matches the assignment criteria. Nobody receives this policy until an employee matches.")}</div>` + html;
		}
		if (waits_for_rollout) {
			let note = `<b>${__("Employees will not see this policy yet.")}</b> ` +
				__("The one-time Initial Rollout has not been run. After publishing, an HR Manager must open Policy Settings and click Run Initial Rollout.");
			if (s.effective_now) {
				note += " " + __("The rollout marks this policy as already read. If employees must read and confirm it, keep it as a Draft and publish it after the rollout.");
			}
			html = `<div class="cp-warn cp-rollout">${note}</div>` + html;
		}
		const label = s.is_update ? __("Publish Update") : __("Publish Policy");
		cp.confirm(label, html, label, async () => {
			await cp.call(CP_API + "publish", { policy: frm.doc.name }, __("Publishing..."));
			if (waits_for_rollout) {
				frappe.show_alert({
					message: __("Version {0} published. Employees will not see it until the Initial Rollout is run in Policy Settings.", [s.next_version]),
					indicator: "orange",
				}, 10);
			} else {
				frappe.show_alert({ message: __("Version {0} published", [s.next_version]), indicator: "green" });
			}
			frm.reload_doc();
		});
	},

	async start_update(frm) {
		if (frm.is_dirty()) await frm.save();
		await cp.call(CP_API + "start_update", { policy: frm.doc.name });
		frappe.show_alert({ message: __("Change the description or attachments, then click Publish Update."), indicator: "blue" }, 7);
		frm.reload_doc();
	},

	cancel_update(frm) {
		cp.confirm(
			__("Cancel Update"),
			`<p>${__("Discard the changes made for the new version and go back to the published version {0}?", [cp.esc(frm.doc.policy_version || "")])}</p>`,
			__("Discard Changes"),
			async () => {
				await cp.call(CP_API + "cancel_update", { policy: frm.doc.name });
				frm.reload_doc();
			}
		);
	},

	deactivate(frm) {
		cp.confirm(
			__("Deactivate Policy"),
			`<p>${__("Deactivate <b>{0}</b>? It is removed from every employee's Policies page, pending acknowledgements and reminders stop and no more emails are sent. Its history is kept. An inactive policy cannot be published again.",
				[cp.esc(frm.doc.policy_name)])}</p>`,
			__("Deactivate"),
			async () => {
				await cp.call(CP_API + "deactivate", { policy: frm.doc.name });
				frappe.show_alert({ message: __("Policy deactivated"), indicator: "red" });
				frm.reload_doc();
			}
		);
	},

	// ------------------------------------------------------------- applicable employees
	criteria(doc) {
		const out = { company: doc.company, applicable_to: doc.applicable_to || "All Employees" };
		for (const [table, field] of CP_CRITERIA_TABLES) {
			out[table] = out.applicable_to === CP_CRITERIA ? (doc[table] || []).map((r) => r[field]).filter(Boolean) : [];
		}
		return out;
	},

	count_soon(frm) {
		clearTimeout(frm.__cp_count_timer);
		frm.__cp_count_timer = setTimeout(() => cp.count(frm), 350);
	},

	count(frm) {
		if (!frm.doc.company || frm.doc.status === "Inactive") return;
		const c = cp.criteria(frm.doc);
		frappe.call({
			method: CP_API + "preview_employees",
			args: {
				company: c.company, applicable_to: c.applicable_to, departments: c.departments,
				designations: c.designations, employment_types: c.employment_types, count_only: 1,
			},
			callback: (r) => {
				if (!r.message) return;
				// Display only: the server counts again on save.
				frm.doc.total_applicable_employees = r.message.count;
				frm.refresh_field("total_applicable_employees");
			},
		});
	},

	async preview_employees(c, title) {
		const r = await frappe.call({
			method: CP_API + "preview_employees",
			args: {
				company: c.company, applicable_to: c.applicable_to, departments: c.departments,
				designations: c.designations, employment_types: c.employment_types,
			},
			freeze: true,
		});
		const data = r.message || { count: 0, rows: [] };
		const rows = data.rows || [];
		const head = [__("Employee ID"), __("Employee Name"), __("Company"), __("Department"), __("Designation"),
			__("Employment Type"), __("Employee Status"), __("Email Address")];
		let body;
		if (!rows.length) {
			body = `<div class="cp-warn">${__("No active employee matches the selected criteria. The policy would reach nobody if published now.")}</div>`;
		} else {
			body = `<div class="cp-table-wrap"><table class="cp-table"><thead><tr>${head.map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows
				.map((e) => `<tr>
					<td class="nowrap"><a href="/app/employee/${encodeURIComponent(e.employee)}" target="_blank">${cp.esc(e.employee)}</a></td>
					<td>${cp.esc(e.employee_name)}</td><td>${cp.esc(e.company)}</td><td>${cp.esc(e.department)}</td>
					<td>${cp.esc(e.designation)}</td><td>${cp.esc(e.employment_type)}</td><td>${cp.esc(e.status)}</td>
					<td>${e.email ? cp.esc(e.email) : `<span class="cp-muted">${__("No email")}</span>`}</td></tr>`)
				.join("")}</tbody></table></div>`;
		}
		const d = new frappe.ui.Dialog({
			title: title ? __("Applicable Employees: {0}", [title]) : __("Applicable Employees"),
			size: "extra-large",
			fields: [{ fieldtype: "HTML", fieldname: "body" }],
		});
		d.fields_dict.body.$wrapper.html(
			`<div class="cp-count">${__("Total Applicable Employees: <b>{0}</b>", [data.count])}</div>${body}`
		);
		d.show();
	},

	// ------------------------------------------------------------------ preview policy
	preview_policy(frm) {
		const doc = frm.doc;
		const c = cp.criteria(doc);
		let criteria = __("All Employees");
		if (c.applicable_to === CP_CRITERIA) {
			const parts = [];
			if (c.departments.length) parts.push(`${__("Department")}: ${c.departments.join(", ")}`);
			if (c.designations.length) parts.push(`${__("Designation")}: ${c.designations.join(", ")}`);
			if (c.employment_types.length) parts.push(`${__("Employment Type")}: ${c.employment_types.join(", ")}`);
			criteria = parts.join("; ");
		}
		const item = (k, v) => `<div><div class="k">${k}</div><div class="v">${v || "-"}</div></div>`;
		const status = cp.updating(frm) ? cp.pill(__("Update in Progress"), "orange")
			: cp.pill(doc.status, { Draft: "gray", Published: "green", Inactive: "red" }[doc.status]);
		const grid = [
			item(__("Policy Name"), cp.esc(doc.policy_name)),
			item(__("Policy Category"), cp.esc(doc.policy_category)),
			item(__("Company"), cp.esc(doc.company)),
			item(__("Effective From"), cp.date(doc.effective_from)),
			item(__("Policy Version"), cp.esc(doc.policy_version || __("Not published yet"))),
			item(__("Status"), status),
			item(__("Mandatory Acknowledgement"), doc.mandatory_acknowledgement ? __("Yes") : __("No")),
			item(__("Show to Employees"), doc.show_to_employees ? __("Yes") : __("No")),
			item(__("Applicable To"), cp.esc(criteria)),
		].join("");
		const atts = (doc.attachments || []).filter((a) => a.attachment);
		const list = atts.length
			? atts.map((a, i) => {
				const name = a.file_name || a.attachment.split("/").pop();
				const pdf = /\.pdf$/i.test(name) || /\.pdf$/i.test(a.attachment);
				return `<div class="cp-att"><span class="n">${cp.esc(name)}</span>
					${pdf ? `<button class="btn btn-xs btn-default cp-show" data-i="${i}">${__("Preview")}</button>` : ""}
					<a class="btn btn-xs btn-default" href="${encodeURI(a.attachment)}" target="_blank" rel="noopener">${__("Open")}</a></div>`;
			}).join("")
			: `<div class="cp-empty">${__("No attachments yet.")}</div>`;
		const d = new frappe.ui.Dialog({
			title: __("Preview Policy"),
			size: "extra-large",
			fields: [{ fieldtype: "HTML", fieldname: "body" }],
		});
		const $b = d.fields_dict.body.$wrapper;
		$b.html(`<div class="cp-prev-grid">${grid}</div>
			<div class="cp-prev-desc">${doc.description || `<span class="cp-muted">${__("No description.")}</span>`}</div>
			<div class="cp-muted" style="margin-bottom:6px">${__("Attachments")}</div>${list}<div class="cp-frame-slot"></div>`);
		$b.on("click", ".cp-show", (e) => {
			const a = atts[cint($(e.currentTarget).attr("data-i"))];
			$b.find(".cp-frame-slot").html(`<iframe class="cp-frame" src="${encodeURI(a.attachment)}"></iframe>`);
		});
		d.show();
	},

	// ------------------------------------------------------------ announcement history
	async announcement_history(frm) {
		const r = await frappe.call({ method: CP_API + "announcement_history", args: { policy: frm.doc.name }, freeze: true });
		const rows = r.message || [];
		const kv = (k, v) => `<div><div class="k">${k}</div><div class="v">${v === "" || v == null ? "-" : v}</div></div>`;
		const html = rows.length
			? rows.map((a) => {
				const type = a.announcement_type === "Revised Effective Date"
					? `${__("Revised Effective Date")} (${__("was {0}", [cp.date(a.previous_effective_from)])})`
					: __("Announcement");
				const recips = (a.recipients || []).map((x) => `<tr>
					<td class="nowrap">${cp.esc(x.employee)}</td><td>${cp.esc(x.employee_name)}</td>
					<td>${x.email ? cp.esc(x.email) : `<span class="cp-muted">${__("No email")}</span>`}</td>
					<td>${cp.pill(x.status, CP_RECIPIENT_COLOURS[x.status])}</td>
					<td class="nowrap">${cp.date(x.sent_on)}</td><td class="num">${cint(x.retries)}</td>
					<td>${cp.esc(x.error || "")}</td></tr>`).join("");
				return `<div class="cp-ann">
					<div class="cp-ann-h"><b>${__("Version {0}", [cp.esc(a.version)])}</b><span class="cp-muted">${cp.esc(type)}</span>
						${cp.pill(a.announcement_status, CP_ANNOUNCEMENT_COLOURS[a.announcement_status])}</div>
					<div class="cp-ann-grid">
						${kv(__("Policy Name"), cp.esc(frm.doc.policy_name))}
						${kv(__("Company"), cp.esc(frm.doc.company))}
						${kv(__("Effective From"), cp.date(a.effective_from))}
						${kv(__("Scheduled Email Date"), cp.date(a.scheduled_email_date))}
						${kv(__("Sent On"), cp.date(a.sent_on))}
						${kv(__("Sent By"), cp.esc(a.sent_by || (a.sent_on ? __("System") : "")))}
						${kv(__("Total Recipients"), cint(a.total_recipients))}
						${kv(__("Successful Emails"), cint(a.successful_emails))}
						${kv(__("Failed Emails"), cint(a.failed_emails))}
					</div>
					${(a.recipients || []).length ? `<details><summary>${__("Employee-wise status ({0})", [a.recipients.length])}</summary>
						<div class="cp-table-wrap"><table class="cp-table"><thead><tr>
							<th>${__("Employee")}</th><th>${__("Name")}</th><th>${__("Email")}</th><th>${__("Status")}</th>
							<th>${__("Sent On")}</th><th class="num">${__("Retries")}</th><th>${__("Error")}</th>
						</tr></thead><tbody>${recips}</tbody></table></div></details>` : ""}
				</div>`;
			}).join("")
			: `<div class="cp-empty">${__("No announcement yet. The announcement is created when a published, visible version becomes effective.")}</div>`;
		const d = new frappe.ui.Dialog({
			title: __("Announcement History: {0}", [frm.doc.policy_name]),
			size: "extra-large",
			fields: [{ fieldtype: "HTML", fieldname: "body" }],
		});
		d.fields_dict.body.$wrapper.html(
			`<div class="cp-muted" style="margin-bottom:10px;font-size:12.5px">${__("Announcement emails are sent and retried automatically by the system.")}</div>${html}`
		);
		d.show();
	},

	announcement_pill(frm) {
		const field = frm.fields_dict.announcement_status;
		const status = frm.doc.announcement_status;
		if (!field || !status) return;
		field.$wrapper.find(".control-value").html(cp.pill(status, CP_ANNOUNCEMENT_COLOURS[status]));
	},

	// ----------------------------------------------------------------- version history
	render_versions(frm) {
		const field = frm.fields_dict.version_history;
		if (!field) return;
		const $w = field.$wrapper;
		if (frm.is_new() || !cint(frm.doc.version_count)) {
			$w.html(`<div class="cp-empty">${__("No version yet. Version 1.0 is created when the policy is published.")}</div>`);
			return;
		}
		// History is kept for reference (14.2): open the section once there is something in it.
		const section = frm.fields_dict.versions_section;
		if (section && section.collapse && section.is_collapsed && section.is_collapsed()) section.collapse(false);
		$w.html(`<div class="cp-empty">${__("Loading...")}</div>`);
		frappe.call({
			method: CP_API + "version_history",
			args: { policy: frm.doc.name },
			callback: (r) => {
				const rows = r.message || [];
				const body = rows.map((v) => `<tr>
					<td class="nowrap"><b>${cp.esc(v.version)}</b></td>
					<td>${cp.pill(v.status, CP_VERSION_COLOURS[v.status])}</td>
					<td class="nowrap">${cp.date(v.effective_from)}</td>
					<td class="nowrap">${cp.date(v.published_on)}</td>
					<td>${cp.esc(v.published_by)}</td>
					<td class="nowrap">${cp.date(v.activated_on)}</td>
					<td class="nowrap">${cp.date(v.superseded_on)}</td>
					<td>${cp.esc(v.criteria || v.applicable_to)}</td>
					<td>${cp.pill(v.announcement_status, CP_ANNOUNCEMENT_COLOURS[v.announcement_status])}</td>
					<td class="nowrap">
						<a href="/app/company-policy-version/${encodeURIComponent(v.name)}">${__("Open")}</a>
						&middot; <a href="/app/policy-acknowledgement?policy_version=${encodeURIComponent(v.name)}">${__("Acknowledgements")}</a>
					</td></tr>`).join("");
				$w.html(`<div class="cp-table-wrap"><table class="cp-table"><thead><tr>
					<th>${__("Version")}</th><th>${__("Status")}</th><th>${__("Effective From")}</th><th>${__("Published On")}</th>
					<th>${__("Published By")}</th><th>${__("Activated On")}</th><th>${__("Superseded On")}</th>
					<th>${__("Assignment Criteria")}</th><th>${__("Announcement")}</th><th></th>
				</tr></thead><tbody>${body}</tbody></table></div>`);
			},
		});
	},
};
