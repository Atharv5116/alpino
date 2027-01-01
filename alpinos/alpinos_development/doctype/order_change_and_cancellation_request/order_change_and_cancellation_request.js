// Copyright (c) 2026, Alpinos and contributors
// For license information, please see license.txt

// The Request Detail Page (spec 13.9, 13.10). A request is read-only once sent: decisions are
// taken in the Accounts View and statuses are written by the server. This form links the
// documents (new tab), shows previous values in red, lists the request's activity and offers
// Retry on an approved request whose execution failed.
(function () {
	const DT = "Order Change and Cancellation Request";
	const OR = () => (window.alpinos && alpinos.order_requests) || {};
	const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
	const show = (v) => (OR().show_value ? OR().show_value(v) : esc(v));
	const link = (dt, n) => (OR().doc_link ? OR().doc_link(dt, n) : esc(n));
	// fields that are the server's own bookkeeping (payload, tokens, delinked invoice numbers)
	const INTERNAL = ["scope_type", "proposed_payload", "affected_records", "invoice_link_pending",
		"invoice_relinked_at", "previous_invoices", "client_token"];

	function formatter(table, field, fn) {
		return { table, field, fn };
	}

	const FORMATTERS = [
		formatter("change_details", "previous_value", (v) =>
			v === null || v === undefined || v === "" ? "" : `<span style="color: var(--red-600, #c92a2a);">${show(v)}</span>`),
		formatter("change_details", "proposed_value", (v) => show(v)),
		formatter("change_details", "applied_value", (v) => show(v)),
		formatter("linked_documents", "document_id", (v, df, options, row) =>
			v && row && row.document_type ? link(row.document_type, v) : esc(v)),
		formatter("cancellation_details", "document_id", (v, df, options, row) =>
			v && row && row.document_type ? link(row.document_type, v) : esc(v)),
	];

	function set_formatters(frm) {
		FORMATTERS.forEach(({ table, field, fn }) => {
			const grid = frm.fields_dict[table] && frm.fields_dict[table].grid;
			if (!grid) return;
			const map = frappe.meta.docfield_map && frappe.meta.docfield_map[grid.doctype];
			if (map && map[field]) map[field].formatter = fn;
			const df = frappe.meta.get_docfield(grid.doctype, field, frm.doc.name);
			if (df) df.formatter = fn;
			try {
				grid.update_docfield_property(field, "formatter", fn);
			} catch (e) {
				// no rows yet
			}
		});
		["change_details", "linked_documents", "cancellation_details"].forEach((t) => frm.refresh_field(t));
	}

	function set_intro(frm) {
		const d = frm.doc;
		const parts = [];
		if (d.requested_from && d.reference_document) {
			parts.push(`${__("Raised from")}: ${esc(__(d.requested_from))} ${link(d.requested_from, d.reference_document)}`);
		}
		[["Sales Order", d.sales_order], ["Pick List", d.pick_list], ["Delivery Note", d.delivery_note]].forEach(([dt, n]) => {
			if (n) parts.push(`${esc(__(dt))}: ${link(dt, n)}`);
		});
		let html = parts.join(" &nbsp;|&nbsp; ");
		let color = "blue";
		if (d.request_status === "Execution Failed") {
			color = "red";
			html = `<div><b>${__("Execution Failed")}</b>: ${esc(d.execution_failure_reason || "")}${
				d.failed_document ? ` (${esc(d.failed_document)})` : ""
			}</div><div>${html}</div>`;
		} else if (d.request_status === "Rejected" && d.rejection_reason) {
			color = "orange";
			html = `<div><b>${__("Rejection Reason")}</b>: ${esc(d.rejection_reason)}</div><div>${html}</div>`;
		}
		frm.set_intro(html, color);
	}

	function render_activity(frm) {
		const field = frm.fields_dict.activity_html;
		if (!field) return;
		const $w = field.$wrapper;
		$w.html(`<div class="text-muted small">${__("Loading...")}</div>`);
		frappe
			.xcall("alpinos.order_requests.logs.get_request_activity", { request: frm.doc.name })
			.then((rows) => {
				rows = rows || [];
				if (!rows.length) {
					$w.html(`<div class="text-muted small">${__("No activity recorded yet.")}</div>`);
					return;
				}
				const when = OR().when || ((v) => v);
				const who = OR().who || ((v) => v);
				const body = rows
					.map((r) => `<tr>
						<td style="white-space:nowrap;">${esc(when(r.performed_at))}</td>
						<td>${esc(r.activity)}</td>
						<td>${esc(who(r.performed_by))}</td>
						<td>${r.reference_doctype && r.reference_name ? `${esc(__(r.reference_doctype))} ${link(r.reference_doctype, r.reference_name)}` : ""}</td>
						<td>${show(r.details)}</td>
					</tr>`)
					.join("");
				$w.html(`<div style="overflow-x:auto;"><table class="table table-bordered table-condensed" style="font-size:12px; margin:0;">
					<thead><tr><th>${__("Date and Time")}</th><th>${__("Activity")}</th><th>${__("Performed By")}</th>
					<th>${__("Document")}</th><th>${__("Details")}</th></tr></thead><tbody>${body}</tbody></table></div>`);
				if (OR().protect_masked) OR().protect_masked($w);
			})
			.catch(() => $w.html(""));
	}

	function add_retry(frm) {
		const d = frm.doc;
		if (d.request_status !== "Execution Failed" || d.accounts_decision !== "Approved") return;
		if (!(OR().can_retry_request && OR().can_retry_request(d))) return;
		frm.add_custom_button(__("Retry"), () => {
			frappe.confirm(__("Retry the approved request {0}?", [esc(d.name)]), () => {
				frappe.call({
					method: "alpinos.order_requests.api.retry_request",
					args: { name: d.name },
					freeze: true,
					freeze_message: __("Retrying..."),
					callback: (r) => {
						if (r.exc) return;
						const m = r.message || {};
						if (m.ok) {
							frappe.show_alert({ message: __("Request {0} executed", [d.name]), indicator: "green" }, 6);
						} else {
							frappe.msgprint({ title: __("Retry"), indicator: "red", message: esc(m.message || "") });
						}
						frm.reload_doc();
					},
				});
			});
		});
	}

	frappe.ui.form.on(DT, {
		refresh(frm) {
			frm.disable_save();
			const internal = frappe.user.has_role("System Manager");
			INTERNAL.forEach((f) => frm.fields_dict[f] && frm.toggle_display(f, internal));
			set_formatters(frm);
			set_intro(frm);
			add_retry(frm);
			render_activity(frm);
			if (OR().protect_masked) OR().protect_masked($(frm.wrapper));
		},
	});
})();
