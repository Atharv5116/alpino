// Policy Management: HR's list of company policies (Employee Policy Management 4.8).
// One row per policy with every listed column and filter; a row opens the Company Policy
// form, where it is published, updated or deactivated. The Total Applicable Employees count
// opens the same employee preview as the form (4.2.6).
// Server: alpinos.policy_management.api.policy_list, preview_employees; hr_api.page_context.

const PM_API = "alpinos.policy_management.api.";
const PM_CRITERIA = "Selected Employees Based on Criteria";
const PM_STATUS_COLOURS = { Draft: "gray", Published: "green", Inactive: "red" };
// 18.4 Policy Announcement Status colours
const PM_ANNOUNCEMENT_COLOURS = {
	"Not Scheduled": "gray", Scheduled: "blue", Processing: "blue", Sent: "green",
	"Partially Sent": "orange", Failed: "red", Cancelled: "gray",
};

frappe.pages["policy-management"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Policy Management"), single_column: true });
	wrapper.policy_management = new PolicyManagementPage(page, $(wrapper));
};

frappe.pages["policy-management"].on_page_show = function (wrapper) {
	const pm = wrapper.policy_management;
	if (pm) pm.load();
};

class PolicyManagementPage {
	constructor(page, $wrapper) {
		this.page = page;
		this.rows = [];
		this.seq = 0;
		this.style();
		this.$w = $(`<div class="pmg">
			<div class="pmg-bar"><span class="pmg-count"></span></div>
			<div class="pmg-wrap"><table class="pmg-table"><thead></thead><tbody></tbody></table></div>
		</div>`).appendTo(page.main);
		this.page.set_primary_action(__("New Policy"), () => frappe.new_doc("Company Policy"), "add");
		this.page.add_inner_button(__("Policy Category"), () => frappe.set_route("List", "Policy Category"));
		// Policy Settings (the one-time initial rollout) is not in the sidebar: reached from here,
		// by those who may run it.
		if (frappe.user.has_role("HR Manager") || frappe.user.has_role("System Manager")) {
			this.page.add_inner_button(__("Policy Settings"), () => frappe.set_route("Form", "Policy Settings"));
		}
		this.make_filters();
		// Phones: twelve filters would fill the screen, so they fold behind a Filters button.
		$(this.page.wrapper).addClass("pmg-page pmg-filters-hidden");
		this.$w.on("click", ".pmg-ftoggle", () => $(this.page.wrapper).toggleClass("pmg-filters-hidden"));
		this.render_head();
		this.$w.on("click", "tbody tr[data-name]", (e) => {
			if ($(e.target).closest(".pmg-preview, a").length) return;
			frappe.set_route("Form", "Company Policy", $(e.currentTarget).attr("data-name"));
		});
		this.$w.on("click", ".pmg-preview", (e) => {
			e.stopPropagation();
			const row = this.rows.find((r) => r.name === $(e.currentTarget).attr("data-name"));
			if (row) this.preview(row);
		});
	}

	style() {
		if (document.getElementById("pmg-style")) return;
		$(`<style id="pmg-style">
			.pmg { --pmg-brand: #005c2a; padding: 2px 15px 24px; }
			.pmg .pmg-ftoggle { display: none; margin-left: auto; }
			.pmg .pmg-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 2px 0 10px; font-size: 12.5px; color: var(--text-muted); }
			.pmg .pmg-chip { display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px; font-size: 12px;
				background: linear-gradient(135deg, color-mix(in srgb, var(--pmg-brand) 10%, var(--fg-color)), color-mix(in srgb, var(--pmg-brand) 4%, var(--fg-color)));
				color: var(--text-color); border: 1px solid color-mix(in srgb, var(--pmg-brand) 18%, var(--border-color)); }
			.pmg .pmg-chip b { color: var(--pmg-brand); font-weight: 600; }
			[data-theme="dark"] .pmg .pmg-chip b { color: color-mix(in srgb, var(--pmg-brand) 45%, #ffffff); }
			.pmg .pmg-wrap { border: 1px solid var(--border-color); border-radius: 10px; overflow: auto; background: var(--fg-color);
				max-height: calc(100vh - 250px); }
			.pmg .pmg-table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 12.5px; }
			.pmg .pmg-table th { position: sticky; top: 0; z-index: 2; background: var(--subtle-fg, var(--bg-color)); color: var(--text-muted);
				font-weight: 600; text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border-color); white-space: nowrap; }
			.pmg .pmg-table td { padding: 8px 10px; border-bottom: 1px solid var(--border-color); color: var(--text-color); vertical-align: middle; background: var(--fg-color); }
			.pmg .pmg-table tbody tr:last-child td { border-bottom: 0; }
			.pmg .pmg-table tbody tr[data-name] { cursor: pointer; }
			.pmg .pmg-table tbody tr[data-name]:hover td { background: var(--bg-color); }
			.pmg .pmg-table .sticky { position: sticky; left: 0; z-index: 1; border-right: 1px solid var(--border-color); min-width: 190px; max-width: 260px; }
			.pmg .pmg-table th.sticky { z-index: 3; }
			.pmg .pmg-name { font-weight: 600; color: var(--text-color); }
			.pmg .pmg-id { font-size: 11px; color: var(--text-muted); }
			.pmg .nowrap { white-space: nowrap; }
			.pmg .num { text-align: right; white-space: nowrap; }
			.pmg .pmg-muted { color: var(--text-muted); }
			.pmg .pmg-list { min-width: 170px; max-width: 240px; white-space: normal; }
			.pmg .pmg-tag { display: inline-block; font-size: 10.5px; margin-top: 3px; }
			.pmg .pmg-preview { display: inline-flex; align-items: center; gap: 4px; padding: 1px 8px; border-radius: 999px; cursor: pointer;
				border: 1px solid color-mix(in srgb, var(--pmg-brand) 25%, var(--border-color)); color: var(--text-color); background: transparent; font-size: 12px; }
			.pmg .pmg-preview:hover { background: color-mix(in srgb, var(--pmg-brand) 10%, var(--fg-color)); }
			.pmg .pmg-empty { text-align: center; padding: 48px 16px; color: var(--text-muted); }
			.pmg-dlg .cp-table-wrap { overflow-x: auto; border: 1px solid var(--border-color); border-radius: 8px; }
			.pmg-dlg table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
			.pmg-dlg th { background: var(--subtle-fg, var(--bg-color)); color: var(--text-muted); font-weight: 600; text-align: left; padding: 7px 10px;
				border-bottom: 1px solid var(--border-color); white-space: nowrap; }
			.pmg-dlg td { padding: 7px 10px; border-bottom: 1px solid var(--border-color); color: var(--text-color); }
			.pmg-dlg .warn { background: var(--bg-orange, #fff4e5); color: var(--text-on-orange, #8a4b0f); border-radius: 8px; padding: 10px 12px; font-size: 13px; }
			@media (max-width: 640px) {
				.pmg-page.pmg-filters-hidden .page-form { display: none !important; }
				.pmg .pmg-ftoggle { display: inline-flex; }
				.pmg .pmg-wrap { max-height: none; }
				.pmg .pmg-table .sticky { min-width: 150px; max-width: 170px; }
			}
		</style>`).appendTo("head");
	}

	// ---------------------------------------------------------------------- filters
	make_filters() {
		const changed = () => {
			clearTimeout(this.timer);
			this.timer = setTimeout(() => this.load(), 300);
		};
		const add = (df) => {
			const f = this.page.add_field(Object.assign({ change: changed }, df));
			return f;
		};
		this.filters = {
			policy_name: add({ fieldtype: "Data", fieldname: "policy_name", label: __("Policy Name") }),
			company: add({ fieldtype: "Link", fieldname: "company", label: __("Company"), options: "Company" }),
			policy_category: add({ fieldtype: "Link", fieldname: "policy_category", label: __("Policy Category"), options: "Policy Category" }),
			applicable_to: add({ fieldtype: "Select", fieldname: "applicable_to", label: __("Applicable To"),
				options: ["", "All Employees", PM_CRITERIA] }),
			department: add({ fieldtype: "Link", fieldname: "department", label: __("Department"), options: "Department" }),
			designation: add({ fieldtype: "Link", fieldname: "designation", label: __("Designation"), options: "Designation" }),
			employment_type: add({ fieldtype: "Link", fieldname: "employment_type", label: __("Employment Type"), options: "Employment Type" }),
			status: add({ fieldtype: "Select", fieldname: "status", label: __("Policy Status"), options: ["", "Draft", "Published", "Inactive"] }),
			effective_from_from: add({ fieldtype: "Date", fieldname: "effective_from_from", label: __("Effective Date From") }),
			effective_from_to: add({ fieldtype: "Date", fieldname: "effective_from_to", label: __("Effective Date To") }),
			mandatory_acknowledgement: add({ fieldtype: "Select", fieldname: "mandatory_acknowledgement",
				label: __("Mandatory Acknowledgement"), options: ["", "Yes", "No"] }),
			announcement_status: add({ fieldtype: "Select", fieldname: "announcement_status", label: __("Announcement Status"),
				options: ["", ...Object.keys(PM_ANNOUNCEMENT_COLOURS)] }),
		};
		// Labels double as placeholders, as on Frappe's own list pages.
		Object.values(this.filters).forEach((f) => {
			if (f.$input && f.df.fieldtype !== "Select") f.$input.attr("placeholder", f.df.label);
		});
	}

	filter_values() {
		const out = {};
		for (const [key, field] of Object.entries(this.filters)) {
			const v = field.get_value();
			if (v === null || v === undefined || v === "") continue;
			out[key] = key === "mandatory_acknowledgement" ? (v === "Yes" ? 1 : 0) : v;
		}
		return out;
	}

	// ------------------------------------------------------------------------- data
	load() {
		const seq = ++this.seq;
		const filters = this.filter_values();
		frappe.call({
			method: "alpinos.policy_management.hr_api.page_context",
			args: { company: filters.company || null },
			callback: (r) => {
				if (r.message && r.message.color) this.$w[0].style.setProperty("--pmg-brand", r.message.color);
			},
		});
		frappe.call({
			method: PM_API + "policy_list",
			args: { filters },
			callback: (r) => {
				if (seq !== this.seq) return; // a newer filter change is on its way
				this.rows = r.message || [];
				this.render(Object.keys(filters).length > 0);
			},
		});
	}

	// ----------------------------------------------------------------------- render
	render_head() {
		const cols = [
			__("Policy Name"), __("Company"), __("Policy Category"), __("Applicable To"), __("Department"), __("Designation"),
			__("Employment Type"), __("Total Applicable Employees"), __("Policy Version"), __("Effective From"),
			__("Show to Employees"), __("Mandatory Acknowledgement"), __("Policy Status"), __("Scheduled Email Date"),
			__("Announcement Status"), __("Announcement Sent On"), __("Published On"), __("Published By"),
		];
		this.$w.find("thead").html(`<tr>${cols.map((c, i) => `<th class="${i === 0 ? "sticky" : ""}">${c}</th>`).join("")}</tr>`);
	}

	render(filtered) {
		const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
		const date = (v) => (v ? frappe.datetime.str_to_user(v) : "");
		const dash = '<span class="pmg-muted">-</span>';
		const list = (values) => (values && values.length ? esc(values.join(", ")) : dash);
		const pill = (label, colour) => `<span class="indicator-pill ${colour || "gray"}">${esc(__(label))}</span>`;
		const yes = (v) => (cint(v) ? __("Yes") : __("No"));
		const $b = this.$w.find("tbody").empty();
		if (!this.rows.length) {
			const msg = filtered ? __("No policies match these filters.") : __("No policies yet. Click New Policy to create the first one.");
			$b.html(`<tr><td colspan="18" class="pmg-empty">${msg}</td></tr>`);
		}
		const html = this.rows.map((r) => {
			const criteria = r.applicable_to === PM_CRITERIA;
			const status = pill(r.status, PM_STATUS_COLOURS[r.status]) +
				(r.status === "Published" && cint(r.update_in_progress)
					? `<div class="pmg-tag">${pill(__("Update in Progress"), "orange")}</div>` : "");
			return `<tr data-name="${esc(r.name)}">
				<td class="sticky"><div class="pmg-name">${esc(r.policy_name)}</div><div class="pmg-id">${esc(r.name)}</div></td>
				<td class="nowrap">${esc(r.company)}</td>
				<td class="nowrap">${esc(r.policy_category) || dash}</td>
				<td class="nowrap">${criteria ? __("Selected (Criteria)") : __("All Employees")}</td>
				<td class="pmg-list">${criteria ? list(r.department) : dash}</td>
				<td class="pmg-list">${criteria ? list(r.designation) : dash}</td>
				<td class="pmg-list">${criteria ? list(r.employment_type) : dash}</td>
				<td class="num"><button class="pmg-preview" data-name="${esc(r.name)}" title="${esc(__("Preview Applicable Employees"))}">
					${cint(r.total_applicable_employees)} <span class="pmg-muted">${__("view")}</span></button></td>
				<td class="nowrap">${esc(r.policy_version) || dash}</td>
				<td class="nowrap">${date(r.effective_from) || dash}</td>
				<td class="nowrap">${yes(r.show_to_employees)}</td>
				<td class="nowrap">${yes(r.mandatory_acknowledgement)}</td>
				<td class="nowrap">${status}</td>
				<td class="nowrap">${date(r.scheduled_email_date) || dash}</td>
				<td class="nowrap">${r.announcement_status ? pill(r.announcement_status, PM_ANNOUNCEMENT_COLOURS[r.announcement_status]) : dash}</td>
				<td class="nowrap">${date(r.announcement_sent_on) || dash}</td>
				<td class="nowrap">${date(r.published_on) || dash}</td>
				<td class="nowrap">${r.published_by ? esc(frappe.user.full_name(r.published_by)) : dash}</td>
			</tr>`;
		}).join("");
		if (html) $b.html(html);
		const count = (s) => this.rows.filter((r) => r.status === s).length;
		const active = Object.keys(this.filter_values()).length;
		this.$w.find(".pmg-bar").html(
			`<span class="pmg-chip"><b>${this.rows.length}</b> ${this.rows.length === 1 ? __("policy") : __("policies")}</span>
			<span class="pmg-chip">${__("Published")} <b>${count("Published")}</b></span>
			<span class="pmg-chip">${__("Draft")} <b>${count("Draft")}</b></span>
			<span class="pmg-chip">${__("Inactive")} <b>${count("Inactive")}</b></span>
			<button class="btn btn-xs btn-default pmg-ftoggle">${active ? __("Filters ({0})", [active]) : __("Filters")}</button>`
		);
	}

	// ------------------------------------------------------- applicable employees (4.2.6)
	async preview(row) {
		const criteria = row.applicable_to === PM_CRITERIA;
		const r = await frappe.call({
			method: PM_API + "preview_employees",
			args: {
				company: row.company,
				applicable_to: row.applicable_to,
				departments: criteria ? row.department : [],
				designations: criteria ? row.designation : [],
				employment_types: criteria ? row.employment_type : [],
			},
			freeze: true,
		});
		const data = r.message || { count: 0, rows: [] };
		const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
		const head = [__("Employee ID"), __("Employee Name"), __("Company"), __("Department"), __("Designation"),
			__("Employment Type"), __("Employee Status"), __("Email Address")];
		const body = (data.rows || []).length
			? `<div class="cp-table-wrap"><table><thead><tr>${head.map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${data.rows
				.map((e) => `<tr><td>${esc(e.employee)}</td><td>${esc(e.employee_name)}</td><td>${esc(e.company)}</td>
					<td>${esc(e.department)}</td><td>${esc(e.designation)}</td><td>${esc(e.employment_type)}</td>
					<td>${esc(e.status)}</td><td>${e.email ? esc(e.email) : `<span style="color:var(--text-muted)">${__("No email")}</span>`}</td></tr>`)
				.join("")}</tbody></table></div>`
			: `<div class="warn">${__("No active employee matches the selected criteria.")}</div>`;
		const d = new frappe.ui.Dialog({
			title: __("Applicable Employees: {0}", [row.policy_name]),
			size: "extra-large",
			fields: [{ fieldtype: "HTML", fieldname: "body" }],
		});
		d.$wrapper.addClass("pmg-dlg");
		d.fields_dict.body.$wrapper.html(
			`<div style="margin-bottom:10px;font-size:13px">${__("Total Applicable Employees: <b>{0}</b>", [data.count])}</div>${body}`
		);
		d.show();
	}
}
