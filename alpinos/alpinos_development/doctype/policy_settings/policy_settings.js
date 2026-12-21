// Policy Settings: the one-time initial rollout (Employee Policy Management 9).
//
// Run once, after HR has published the policies that already apply. Until then publishing
// sends no announcement and first-login onboarding stays off. The rollout fields are the
// system's (policy_settings.py restores them), so the form has nothing to save.

const PS_API = "alpinos.policy_management.api.";

frappe.ui.form.on("Policy Settings", {
	refresh(frm) {
		frm.disable_save();
		ps.help(frm);
		const done = cint(frm.doc.initial_rollout_completed);
		const can = frappe.user.has_role("HR Manager") || frappe.user.has_role("System Manager");
		if (!done && can) {
			frm.add_custom_button(__("Run Initial Rollout"), () => ps.preview(frm)).addClass("btn-primary");
		}
		if (done) {
			frm.set_intro(
				__("The initial rollout was completed on {0} by {1}. New and updated policies now follow the normal announcement and acknowledgement process.",
					[frappe.datetime.str_to_user(frm.doc.rollout_completed_on), frappe.utils.escape_html(frm.doc.rollout_completed_by || "")]),
				"green"
			);
		} else {
			frm.set_intro(__("The initial rollout has not been run yet. Announcement emails and first-login onboarding start after it."), "orange");
		}
	},
});

const ps = {
	esc: (v) => frappe.utils.escape_html(v == null ? "" : String(v)),

	help(frm) {
		const field = frm.fields_dict.rollout_help;
		if (!field) return;
		const items = [
			__("Publish every policy that already applies to employees before running the rollout."),
			__("Every employee who is active at that moment is marked as an existing employee."),
			__("For each published, visible policy that is already effective, the policy is marked as read for every applicable employee: Completed for mandatory policies, Not Required for the others."),
			__("These records show the source <b>System – Initial Rollout</b> and no acknowledgement date, so they are never mistaken for an employee's own acknowledgement."),
			__("No announcement email, acknowledgement email or dashboard alert is sent for them."),
			__("After the rollout, new policies and new versions follow the normal process: announcement email on the day the policy is published, acknowledgement within three working days for mandatory policies, and first-login onboarding for new joiners."),
			__("The rollout can be run only once."),
		];
		field.$wrapper.html(`<div style="font-size:13px;color:var(--text-color);line-height:1.6">
			<p style="margin-bottom:6px">${__("What the initial rollout does")}</p>
			<ul style="padding-left:18px;margin-bottom:0">${items.map((i) => `<li>${i}</li>`).join("")}</ul></div>`);
	},

	async preview(frm) {
		const r = await frappe.call({ method: PS_API + "rollout_preview", freeze: true });
		const p = r.message || {};
		if (p.done) {
			frm.reload_doc();
			return;
		}
		const policies = p.policies || [];
		const rows = policies.length
			? policies.map((x) => `<tr><td>${ps.esc(x.policy_name)}</td><td>${ps.esc(x.version)}</td><td>${ps.esc(x.company)}</td></tr>`).join("")
			: `<tr><td colspan="3" style="color:var(--text-muted)">${__("No published, visible policy is effective yet.")}</td></tr>`;
		const d = new frappe.ui.Dialog({
			title: __("Run Initial Rollout"),
			size: "large",
			fields: [{ fieldtype: "HTML", fieldname: "body" }],
			primary_action_label: __("Run Initial Rollout"),
			primary_action: async () => {
				d.hide();
				const res = await frappe.call({
					method: PS_API + "run_rollout",
					freeze: true,
					freeze_message: __("Running the initial rollout..."),
				});
				frappe.msgprint({ title: __("Initial Rollout Completed"), message: ps.esc((res.message || {}).summary || ""), indicator: "green" });
				frm.reload_doc();
			},
			secondary_action_label: __("Go Back"),
			secondary_action: () => d.hide(),
		});
		d.fields_dict.body.$wrapper.html(`<div style="font-size:13px;color:var(--text-color)">
			<p>${__("<b>{0}</b> active employees will be marked as existing employees.", [cint(p.employees)])}</p>
			<p>${__("<b>{0}</b> policies are included, and <b>{1}</b> acknowledgement records will be marked as read by the system. No email is sent.", [policies.length, cint(p.records)])}</p>
			<div style="overflow-x:auto;border:1px solid var(--border-color);border-radius:8px;margin:10px 0">
				<table class="table table-sm" style="margin:0;font-size:12.5px"><thead><tr>
					<th>${__("Policy")}</th><th>${__("Version")}</th><th>${__("Company")}</th></tr></thead>
				<tbody>${rows}</tbody></table></div>
			<p style="color:var(--text-muted)">${__("This can be run only once. Policies published after it follow the normal announcement and acknowledgement process.")}</p></div>`);
		d.show();
	},
};
