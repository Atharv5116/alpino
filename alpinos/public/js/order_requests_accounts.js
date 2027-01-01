// SO / PL / DN Change & Cancellation, spec Section 10: the requests side of the Order Fulfilment
// Report's Accounts View (server: alpinos.order_requests.api).
//
//   alpinos.order_requests_accounts.card_html(counts)
//       the fourth card of the Accounts View (counts: get_request_counts, or its "pending" part)
//   alpinos.order_requests_accounts.mount(page, $container, opts)
//       opts.filters  {dispatch_from, dispatch_to, channel} to start from
//       opts.on_back  called with the current {dispatch_from, dispatch_to, channel} on Back
//   alpinos.order_requests_accounts.show_export_exclusions(r, proceed, label)
//       spec 12.8 message for get_export_exclusions; with `proceed`, a Continue button runs it
//
// Three cards (pending / approved / rejected) with request and order counts, the filters of 10.4
// and one row per fulfilment record (SOR-.../1 for an order in parts) holding all its requests.
// Pending: a row checkbox selects all its requests, each Request ID has its own; Approve All /
// Reject All act on the selection only. The eye opens the Request Details modal: the requests of
// the row with a checkbox each, the changes or cancellation scope of every ticked request under its
// own ID, Approve All / Reject All for the ticked ones, and each request on its own.
// Approved: Retry on a Change Request whose execution failed (spec 17.13); a failed Cancellation
// is retried by the department from its own document page.
frappe.provide("alpinos.order_requests_accounts");

(function () {
	const API = "alpinos.order_requests.api.";
	const PENDING = "Pending Accounts Approval";
	const FAILED = "Execution Failed";
	const CANCELLATION = "Cancellation";
	const NEW_REQUEST_MSG = __(
		"A new request has been received against this order. Kindly review the latest request details."
	);
	const EXCLUDED_MSG = __(
		"Some records have been excluded from the Accounts Format Report because Change or Cancellation Requests are pending or awaiting execution. Kindly resolve the applicable requests before downloading these records."
	);
	const ROUTE = {
		"Sales Order": "sales-order-entry-view",
		"Pick List": "pick_list_entry",
		"Delivery Note": "delivery_note_entry",
	};
	const STATUS_COLOR = {
		"Pending Accounts Approval": "orange",
		Rejected: "red",
		Approved: "blue",
		"Changes Applied": "green",
		"Pending Warehouse Cancellation": "yellow",
		"Pending Sales Order Cancellation": "yellow",
		"Cancellation Completed": "green",
		"Execution Failed": "red",
	};
	// spec 10.13: approved is not the same as done
	const EXECUTION = {
		Approved: ["Awaiting Execution", "orange"],
		"Pending Warehouse Cancellation": ["Awaiting Warehouse Cancellation", "orange"],
		"Pending Sales Order Cancellation": ["Awaiting Sales Order Cancellation", "orange"],
		"Changes Applied": ["Completed", "green"],
		"Cancellation Completed": ["Completed", "green"],
		"Execution Failed": ["Failed", "red"],
	};

	const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
	const multi = (v) => esc(v).replace(/\n/g, "<br>");
	const dash = "—";
	const doc_url = (dt, name) =>
		`/app/${ROUTE[dt] || frappe.router.slug(dt)}/${encodeURIComponent(name)}`;
	// a link for the Admin / BA team only, text for everyone else (order_requests.js)
	const req_link = (name) => alpinos.order_requests.request_link(name);
	const link = (url, text) => `<a href="${url}" target="_blank" rel="noopener">${esc(text)}</a>`;
	const so_link = (ref) => link(doc_url("Sales Order", String(ref).replace(/\/\d+$/, "")), ref);
	const fmt_date = (v) => (v ? frappe.datetime.str_to_user(String(v).slice(0, 10)) : "");
	const fmt_dt = (v) =>
		v ? frappe.datetime.str_to_user(String(v).split(".")[0]).replace(/(\d{1,2}:\d{2}):\d{2}$/, "$1") : "";
	const pill = (s) => (s ? `<span class="indicator-pill ${STATUS_COLOR[s] || "gray"}">${esc(__(s))}</span>` : "");
	const exec_pill = (s) => {
		const e = EXECUTION[s];
		return e ? `<span class="indicator-pill ${e[1]}">${esc(__(e[0]))}</span>` : pill(s);
	};
	const trunc = (v) => (v ? `<span class="orq-trunc" title="${esc(v)}">${esc(v)}</span>` : dash);
	const norm_channel = (v) => (!v ? "" : /e-?com/i.test(v) ? "E-Com" : "Offline");
	const plural = (n, one, many) => (n === 1 ? one : many);
	const kv_table = (pairs) =>
		`<table class="table table-bordered orq-kv-table"><tbody>${pairs
			.map(([k, v]) => `<tr><td>${esc(k)}</td><td><b>${esc(v)}</b></td></tr>`)
			.join("")}</tbody></table>`;

	// a server message as text, keeping only its /app/ links (request and document references)
	function safe_msg(html) {
		if (html == null || html === "") return "";
		const doc = new DOMParser().parseFromString(String(html), "text/html");
		const walk = (node) =>
			Array.from(node.childNodes)
				.map((n) => {
					if (n.nodeType === 3) return esc(n.nodeValue);
					if (n.nodeType !== 1) return "";
					const tag = n.tagName.toLowerCase();
					if (tag === "script" || tag === "style") return "";
					if (tag === "br") return "<br>";
					if (tag === "a") {
						const href = n.getAttribute("href") || "";
						return /^\/app\/[\w\-/%.]+$/.test(href) ? link(href, n.textContent) : esc(n.textContent);
					}
					return walk(n);
				})
				.join("");
		return walk(doc.body);
	}

	let style_added = false;
	function add_style() {
		if (style_added) return;
		style_added = true;
		$(`<style>
			.orq { padding: 4px 0 16px; }
			.orq-head { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; }
			.orq-head .orq-heading { font-weight: 600; font-size: 15px; }
			.orq-filters { display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end; margin-bottom: 14px; }
			.orq-filters > div { min-width: 170px; flex: 0 1 200px; }
			.orq-cards { display: flex; flex-wrap: wrap; gap: 14px; margin-bottom: 14px; }
			.ofr-acc-card.orq-card { align-items: center; }
			.ofr-acc-card .orq-card-title { font-size: 12px; font-weight: 600; margin-bottom: 4px; }
			.ofr-acc-card .orq-unit { font-size: 13px; font-weight: 600; }
			.ofr-acc-card.orq-c-pending { color: #6741d9; } .ofr-acc-card.orq-c-pending .ofr-acc-icon { background: #7950f2; }
			.ofr-acc-card.orq-c-approved { color: #2b8a3e; } .ofr-acc-card.orq-c-approved .ofr-acc-icon { background: #2f9e44; }
			.ofr-acc-card.orq-c-rejected { color: #c92a2a; } .ofr-acc-card.orq-c-rejected .ofr-acc-icon { background: #e03131; }
			.orq-actions { display: flex; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; align-items: center; }
			.orq-table { width: 100%; }
			.orq-table th, .orq-table td { padding: 8px 10px; border-bottom: 1px solid var(--border-color, #e2e2e2); white-space: nowrap; font-size: 13px; vertical-align: top; }
			.orq-lines > div { height: 28px; display: flex; align-items: center; gap: 6px; }
			.orq-trunc { display: inline-block; max-width: 200px; overflow: hidden; text-overflow: ellipsis; vertical-align: bottom; white-space: nowrap; }
			.orq-eye { cursor: pointer; color: var(--text-color, #333); }
			.orq-prev { color: #c92a2a; }
			.orq-prop { color: #2b8a3e; font-weight: 600; }
			.orq-tag { font-size: 11px; color: var(--text-muted, #6b7280); border: 1px solid var(--border-color, #e2e2e2); border-radius: 8px; padding: 0 6px; margin-left: 4px; white-space: nowrap; }
			.orq-calc td { background: var(--subtle-fg, #f8f9fa); }
			.orq-m-head { margin-bottom: 12px; font-size: 13px; }
			.orq-m h6 { margin: 18px 0 8px; font-weight: 600; }
			.orq-m-table { width: 100%; font-size: 13px; }
			.orq-m-req { margin-top: 18px; }
			.orq-m-req + .orq-m-req { margin-top: 26px; }
			.orq-m-sep { display: flex; flex-wrap: wrap; gap: 4px 14px; align-items: center; margin-bottom: 6px; padding: 8px 10px;
				border-left: 4px solid var(--primary, #2490ef); border-radius: 4px; background: var(--control-bg, #f3f3f3); font-size: 13px; }
			.orq-m-changes th, .orq-m-changes td { width: 33.33%; }
			.orq-m-none { padding: 18px 8px 4px; }
			.orq-m-table th, .orq-m-table td { padding: 6px 8px; border-bottom: 1px solid var(--border-color, #e2e2e2); vertical-align: top; }
			.orq-m-table th { color: var(--text-muted, #6b7280); font-weight: 600; white-space: nowrap; }
			.orq-kv { display: grid; grid-template-columns: 200px 1fr; gap: 6px 14px; font-size: 13px; }
			.orq-kv > div:nth-child(odd) { color: var(--text-muted, #6b7280); }
			.orq-m-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 18px; padding-top: 12px; border-top: 1px solid var(--border-color, #e2e2e2); }
			.orq-kv-table { width: auto; min-width: 320px; margin-bottom: 10px; }
			.orq-excluded { max-height: 220px; overflow: auto; }
		</style>`).appendTo("head");
	}

	function card_markup(css, attr, title, icon, counts, unit, active) {
		const known = !!counts;
		const n = cint(counts && counts.requests);
		const m = cint(counts && counts.sales_orders);
		const across = known
			? m === 1
				? __("Across 1 Sales Order")
				: __("Across {0} Sales Orders", [m])
			: "";
		return `
			<div class="ofr-acc-card orq-card ${css} ${active ? "active" : ""}" ${attr}>
				<div class="ofr-acc-icon">${frappe.utils.icon(icon, "md")}</div>
				<div>
					<div class="orq-card-title">${esc(title)}</div>
					<div><span class="ofr-acc-num">${known ? n : "-"}</span> <span class="orq-unit">${esc(unit(n))}</span></div>
					<div class="ofr-acc-label">${esc(across)}</div>
				</div>
			</div>`;
	}

	const pending_unit = (n) => plural(n, __("Pending Request"), __("Pending Requests"));
	const request_unit = (n) => plural(n, __("Request"), __("Requests"));

	const pending_names = (row) =>
		(row.requests || []).filter((q) => q.request_status === PENDING).map((q) => q.name);

	function stats(items) {
		const sos = new Set();
		const out = { requests: items.length, change: 0, cancellation: 0 };
		items.forEach((x) => {
			if (x.sales_order) sos.add(x.sales_order);
			if (x.request_type === CANCELLATION) out.cancellation++;
			else out.change++;
		});
		out.sales_orders = sos.size;
		return out;
	}

	// spec 10.9 / 10.10.1: approval confirmation with the counts
	function confirm_approve(items, on_yes) {
		const s = stats(items);
		const one = items.length === 1;
		const d = new frappe.ui.Dialog({
			title: one ? __("Approve Request") : __("Approve Requests"),
			fields: [{ fieldtype: "HTML", fieldname: "info" }],
			primary_action_label: __("Approve"),
			primary_action: () => {
				d.hide();
				on_yes();
			},
		});
		let html;
		if (one) {
			const x = items[0];
			html =
				`<p>${__("Approve {0} Request {1}?", [esc(__(x.request_type)), req_link(x.name)])}</p>` +
				`<p class="text-muted">${
					x.request_type === CANCELLATION
						? __("The cancellation then follows the requested scope.")
						: __("All changes in this request are applied together.")
				}</p>`;
		} else {
			html =
				`<p>${__("Each selected request is processed on its own.")}</p>` +
				kv_table([
					[__("Selected Requests"), s.requests],
					[__("Affected Sales Orders"), s.sales_orders],
					[__("Change Requests"), s.change],
					[__("Cancellation Requests"), s.cancellation],
				]);
		}
		d.fields_dict.info.$wrapper.html(html);
		d.show();
	}

	// spec 3.7 / 10.10.2: one mandatory Rejection Reason, recorded on every selected request
	function ask_reject(items, on_yes) {
		const s = stats(items);
		const one = items.length === 1;
		const d = new frappe.ui.Dialog({
			title: one ? __("Reject Request") : __("Reject Requests"),
			fields: [
				{ fieldtype: "HTML", fieldname: "info" },
				{ fieldtype: "Small Text", fieldname: "reason", label: __("Rejection Reason"), reqd: 1 },
			],
			primary_action_label: __("Reject"),
			primary_action: (v) => {
				const reason = (v.reason || "").trim();
				if (!reason) {
					frappe.msgprint(__("Rejection Reason is mandatory."));
					return;
				}
				d.hide();
				on_yes(reason);
			},
		});
		d.fields_dict.info.$wrapper.html(
			one
				? `<p>${__("Reject {0} Request {1}?", [esc(__(items[0].request_type)), req_link(items[0].name)])}</p>`
				: kv_table([
						[__("Selected Requests"), s.requests],
						[__("Affected Sales Orders"), s.sales_orders],
						[__("Change Requests"), s.change],
						[__("Cancellation Requests"), s.cancellation],
				  ]) + `<p class="text-muted">${__("The reason is recorded against every selected request.")}</p>`
		);
		d.show();
	}

	function new_requests_html(r) {
		const fresh = (r && r.new_requests) || [];
		if (!fresh.length) return "";
		return `<div class="alert alert-warning" style="margin-top:10px;">${esc(r.message || NEW_REQUEST_MSG)}<br>${fresh
			.map((n) => req_link(n))
			.join(", ")}</div>`;
	}

	// spec 10.10.3: result summary
	function show_results(r, action) {
		const results = r.results || [];
		let html = kv_table([
			[__("Selected Requests"), cint(r.selected)],
			[__("Affected Sales Orders"), cint(r.affected_sales_orders)],
			[__("Successfully Processed"), cint(r.processed)],
			[__("Failed"), cint(r.failed)],
			[__("Already Processed by Another Accounts User"), cint(r.already)],
		]);
		const failed = results.filter((x) => x.status === "failed");
		if (failed.length) {
			html += `<h6 style="margin-top:12px;">${__("Failed")}</h6>
				<table class="orq-m-table"><thead><tr><th>${__("Request ID")}</th><th>${__("Request Status")}</th><th>${__("Reason")}</th></tr></thead><tbody>${failed
					.map(
						(x) =>
							`<tr><td>${req_link(x.name)}</td><td>${pill(x.request_status)}</td><td>${safe_msg(x.message)}</td></tr>`
					)
					.join("")}</tbody></table>`;
		}
		const already = results.filter((x) => x.status === "already");
		if (already.length) {
			html += `<h6 style="margin-top:12px;">${__("Already Processed by Another Accounts User")}</h6>
				<div>${already.map((x) => `${req_link(x.name)} ${pill(x.request_status)}`).join("<br>")}</div>`;
		}
		html += new_requests_html(r);
		frappe.msgprint({
			title: action === "approve" ? __("Approval Results") : __("Rejection Results"),
			message: html,
			indicator: cint(r.failed) || cint(r.already) ? "orange" : "green",
		});
	}

	// one request: a short alert when it went through, else its message
	function show_single_result(r, action) {
		const x = (r.results || [])[0] || {};
		const parts = [];
		if (x.status === "processed") {
			frappe.show_alert(
				{
					message:
						action === "approve"
							? __("Request {0} approved: {1}", [x.name, __(x.request_status || "Approved")])
							: __("Request {0} rejected.", [x.name]),
					indicator: "green",
				},
				6
			);
		} else if (x.name) {
			parts.push(`<p>${req_link(x.name)} ${pill(x.request_status)}</p><p>${safe_msg(x.message)}</p>`);
		}
		const fresh = new_requests_html(r);
		if (fresh) parts.push(fresh);
		if (parts.length) {
			frappe.msgprint({
				title: x.status === "already" ? __("Already Processed") : x.status === "failed" ? __("Not Processed") : __("New Request"),
				message: parts.join(""),
				indicator: "orange",
			});
		}
	}

	class RequestsView {
		constructor(page, $container, opts) {
			this.page = page;
			this.$c = $container;
			this.opts = opts || {};
			this.card = "pending";
			this.rows = [];
			this.index = {};
			this.selected = new Set();
			this.known = new Set();
			this.seq = 0;
			this.reload = frappe.utils.debounce(() => this.load(), 150);
			this.render_shell();
			this.reload();
		}

		render_shell() {
			add_style();
			this.$c.html(`
				<div class="orq">
					<div class="orq-head">
						<button class="btn btn-sm btn-default orq-back">${frappe.utils.icon("arrow-left", "sm")} ${__("Back to Invoices")}</button>
						<span class="orq-heading">${__("Change & Cancellation Requests")}</span>
					</div>
					<div class="orq-filters">
						<div class="orq-f-from"></div><div class="orq-f-to"></div><div class="orq-f-channel"></div>
						<div class="orq-f-ctype"></div><div class="orq-f-customer"></div><div class="orq-f-rtype"></div>
						<div class="orq-f-source"></div><div class="orq-f-by"></div><div class="orq-f-rid"></div><div class="orq-f-so"></div>
					</div>
					<div class="orq-cards"></div>
					<div class="orq-actions">
						<button class="btn btn-sm btn-primary orq-approve-all" disabled>${__("Approve All")}</button>
						<button class="btn btn-sm btn-default orq-reject-all" disabled>${__("Reject All")}</button>
						<span class="text-muted small orq-picked"></span>
					</div>
					<div class="alp-scroll alp-card"><table class="orq-table"><thead></thead><tbody></tbody></table></div>
				</div>`);
			const changed = () => this.reload();
			const mk = (cls, df, live = true) =>
				frappe.ui.form.make_control({
					df: Object.assign({}, df, live ? { change: changed } : {}),
					parent: this.$c.find("." + cls),
					render_input: true,
				});
			const today = frappe.datetime.get_today();
			this.f = {
				from: mk("orq-f-from", { fieldtype: "Date", fieldname: "dispatch_from", label: __("Dispatch Date From") }),
				to: mk("orq-f-to", { fieldtype: "Date", fieldname: "dispatch_to", label: __("Dispatch Date To") }),
				channel: mk("orq-f-channel", { fieldtype: "Select", fieldname: "channel", label: __("Channel"), options: "\nOffline\nE-Com" }),
				customer_type: mk("orq-f-ctype", { fieldtype: "Link", fieldname: "customer_type", label: __("Customer Type"), options: "Alpino Customer Type" }),
				customer: mk("orq-f-customer", { fieldtype: "Link", fieldname: "customer", label: __("Customer"), options: "Customer" }),
				request_type: mk("orq-f-rtype", { fieldtype: "Select", fieldname: "request_type", label: __("Request Type"), options: "All\nChange\nCancellation" }),
				request_source: mk("orq-f-source", {
					fieldtype: "Select", fieldname: "request_source", label: __("Request Source"),
					options: "All\nSales Order\nPick List\nDelivery Note",
				}),
				requested_by: mk("orq-f-by", { fieldtype: "Link", fieldname: "requested_by", label: __("Requested By"), options: "User" }),
				request_id: mk("orq-f-rid", { fieldtype: "Data", fieldname: "request_id", label: __("Request ID") }, false),
				sales_order: mk("orq-f-so", { fieldtype: "Data", fieldname: "sales_order", label: __("Sales Order ID") }, false),
			};
			const f = this.opts.filters || {};
			this.f.from.set_input(f.dispatch_from || today);
			this.f.to.set_input(f.dispatch_to || f.dispatch_from || today);
			this.f.channel.set_input(norm_channel(f.channel));
			this.f.request_type.set_input("All");
			this.f.request_source.set_input("All");
			[this.f.request_id, this.f.sales_order].forEach((c) => c.$input.on("input", frappe.utils.debounce(changed, 400)));

			this.$c.on("click", ".orq-back", () => this.opts.on_back && this.opts.on_back(this.base_filters()));
			this.$c.on("click", ".orq-card", (e) => {
				const key = $(e.currentTarget).attr("data-orq");
				if (key && key !== this.card) {
					this.card = key;
					this.rows = [];
					this.load();
				}
			});
			this.$c.on("change", ".orq-pick", (e) => {
				const n = e.target.getAttribute("data-req");
				e.target.checked ? this.selected.add(n) : this.selected.delete(n);
				this.sync_checks();
			});
			this.$c.on("change", ".orq-pick-row", (e) => {
				const row = this.rows[cint(e.target.getAttribute("data-row"))];
				if (row) pending_names(row).forEach((n) => (e.target.checked ? this.selected.add(n) : this.selected.delete(n)));
				this.sync_checks();
			});
			this.$c.on("change", ".orq-all", (e) => {
				this.rows.forEach((row) =>
					pending_names(row).forEach((n) => (e.target.checked ? this.selected.add(n) : this.selected.delete(n)))
				);
				this.sync_checks();
			});
			this.$c.on("click", ".orq-eye", (e) => {
				const row = this.rows[cint($(e.currentTarget).attr("data-row"))];
				if (row) this.open_details(row);
			});
			this.$c.on("click", ".orq-approve", (e) => this.approve_one($(e.currentTarget).attr("data-req")));
			this.$c.on("click", ".orq-reject", (e) => this.reject_one($(e.currentTarget).attr("data-req")));
			this.$c.on("click", ".orq-retry", (e) => this.retry($(e.currentTarget).attr("data-req")));
			this.$c.find(".orq-approve-all").on("click", () => this.approve_selected());
			this.$c.find(".orq-reject-all").on("click", () => this.reject_selected());
		}

		base_filters() {
			const today = frappe.datetime.get_today();
			const from = this.f.from.get_value() || today;
			return {
				dispatch_from: from,
				dispatch_to: this.f.to.get_value() || from,
				channel: this.f.channel.get_value() || "",
			};
		}

		get_filters() {
			const v = (c) => (c.get_value() || "").toString().trim();
			const all = (s) => (s === "All" ? "" : s);
			return Object.assign(this.base_filters(), {
				customer_type: v(this.f.customer_type),
				customer: v(this.f.customer),
				request_type: all(v(this.f.request_type)),
				request_source: all(v(this.f.request_source)),
				requested_by: v(this.f.requested_by),
				request_id: v(this.f.request_id),
				sales_order: v(this.f.sales_order),
			});
		}

		/** Coming back from the invoice table: take its dates and channel. */
		set_filters(f) {
			f = f || {};
			if (f.dispatch_from) this.f.from.set_input(f.dispatch_from);
			if (f.dispatch_to) this.f.to.set_input(f.dispatch_to);
			this.f.channel.set_input(norm_channel(f.channel));
			this.reload();
		}

		load() {
			const seq = ++this.seq;
			const card = this.card;
			return frappe
				.xcall(API + "get_request_view", { filters: this.get_filters(), card })
				.then((r) => {
					if (seq !== this.seq) return;
					this.rows = (r && r.rows) || [];
					this.counts = r && r.counts;
					this.index = {};
					this.rows.forEach((row) =>
						(row.requests || []).forEach((q) => (this.index[q.name] = { req: q, row }))
					);
					this.selected.clear();
					this.render_cards();
					this.render_table();
					if (card === "pending") this.snapshot_known(seq);
				})
				.catch(() => {});
		}

		/** spec 10.11: every pending request of these orders known now; one arriving later is new. */
		snapshot_known(seq) {
			this.known = new Set(Object.keys(this.index));
			const sos = [...new Set(this.rows.map((r) => r.sales_order))];
			if (!sos.length) return;
			frappe
				.xcall(API + "get_pending_count_for", { sales_orders: sos })
				.then((m) => {
					if (seq !== this.seq) return;
					Object.values(m || {}).forEach((list) => (list || []).forEach((n) => this.known.add(n)));
				})
				.catch(() => {});
		}

		seen_ids(extra) {
			return [...new Set([...this.known, ...Object.keys(this.index), ...(extra || [])])];
		}

		render_cards() {
			const c = this.counts || {};
			const card = (key, title, icon, unit) =>
				card_markup(`orq-c-${key}`, `data-orq="${key}"`, title, icon, c[key], unit, this.card === key);
			this.$c.find(".orq-cards").html(
				card("pending", __("Change & Cancellation Requests"), "git-pull-request", pending_unit) +
					card("approved", __("Approved Requests"), "circle-check", request_unit) +
					card("rejected", __("Rejected Requests"), "circle-x", request_unit)
			);
		}

		columns() {
			const pend = this.card === "pending";
			const lines = (row, fn) =>
				`<div class="orq-lines">${(row.requests || []).map((q) => `<div>${fn(q) || dash}</div>`).join("")}</div>`;
			const cols = [];
			if (pend) {
				cols.push({
					head: `<input type="checkbox" class="orq-all" title="${__("Select all")}">`,
					cell: (row, i) => `<input type="checkbox" class="orq-pick-row" data-row="${i}" title="${__("Select all requests of this row")}">`,
				});
			}
			cols.push(
				{ head: __("Sales Order ID"), cell: (row) => link(doc_url("Sales Order", row.sales_order), row.sales_order_display || row.sales_order) },
				{ head: __("Pick List ID"), cell: (row) => (row.pick_list ? link(doc_url("Pick List", row.pick_list), row.pick_list) : dash) },
				{
					head: __("Delivery Note ID"),
					cell: (row) =>
						(row.delivery_notes || []).length
							? row.delivery_notes.map((d) => link(doc_url("Delivery Note", d), d)).join("<br>")
							: dash,
				},
				{
					head: __("Request ID"),
					cell: (row) =>
						lines(row, (q) =>
							(pend && q.request_status === PENDING
								? `<input type="checkbox" class="orq-pick" data-req="${esc(q.name)}">`
								: "") + req_link(q.name)
						),
				},
				{ head: __("Type"), cell: (row) => lines(row, (q) => esc(__(q.request_type))) },
				{ head: __("Customer"), cell: (row) => esc(row.customer_name || row.customer) || dash },
				{ head: __("Customer Type"), cell: (row) => esc(row.customer_type) || dash },
				{ head: __("Channel"), cell: (row) => esc(row.channel) || dash },
				{ head: __("Dispatch Date"), cell: (row) => esc(fmt_date(row.dispatch_date)) || dash },
				{ head: __("Requested From"), cell: (row) => lines(row, (q) => esc(__(q.requested_from))) },
				{ head: __("Requested By"), cell: (row) => lines(row, (q) => esc(q.requested_by_name || q.requested_by)) },
				{ head: __("Requested At"), cell: (row) => lines(row, (q) => esc(fmt_dt(q.requested_at))) },
				{ head: __("Reason"), cell: (row) => lines(row, (q) => trunc(q.reason)) },
				{ head: __("Remarks"), cell: (row) => lines(row, (q) => trunc(q.remarks)) },
				{
					head: __("Request Details"),
					cell: (row, i) =>
						`<a class="orq-eye" data-row="${i}" title="${__("View request details")}">${frappe.utils.icon("eye", "md")}</a>`,
				},
				{ head: __("Invoice Number"), cell: (row) => esc(row.invoice_no) || dash },
				{ head: __("Request Status"), cell: (row) => lines(row, (q) => pill(q.request_status)) }
			);
			if (this.card === "approved") {
				cols.push(
					{ head: __("Approved By"), cell: (row) => lines(row, (q) => esc(q.approved_by)) },
					{ head: __("Approved At"), cell: (row) => lines(row, (q) => esc(fmt_dt(q.approved_at))) },
					{ head: __("Execution Status"), cell: (row) => lines(row, (q) => exec_pill(q.request_status)) },
					{ head: __("Applied / Completed At"), cell: (row) => lines(row, (q) => esc(fmt_dt(q.applied_at))) },
					{ head: __("Execution Failure Reason"), cell: (row) => lines(row, (q) => trunc(q.execution_failure_reason)) },
					// spec 17.13: Accounts retries a failed Change; a failed Cancellation is retried by the
					// department from its own document page
					{
						head: __("Action"),
						cell: (row) =>
							lines(row, (q) =>
								q.request_type !== CANCELLATION && q.request_status === FAILED
									? `<button class="btn btn-xs btn-default orq-retry" data-req="${esc(q.name)}">${__("Retry")}</button>`
									: ""
							),
					}
				);
			} else if (this.card === "rejected") {
				cols.push(
					{ head: __("Rejected By"), cell: (row) => lines(row, (q) => esc(q.rejected_by)) },
					{ head: __("Rejected At"), cell: (row) => lines(row, (q) => esc(fmt_dt(q.rejected_at))) },
					{ head: __("Rejection Reason"), cell: (row) => lines(row, (q) => trunc(q.rejection_reason)) }
				);
			} else {
				cols.push({
					head: __("Action"),
					cell: (row) =>
						lines(row, (q) =>
							q.request_status === PENDING
								? `<button class="btn btn-xs btn-default orq-approve" data-req="${esc(q.name)}">${__("Approve")}</button>
									<button class="btn btn-xs btn-default orq-reject" data-req="${esc(q.name)}">${__("Reject")}</button>`
								: ""
						),
				});
			}
			return cols;
		}

		render_table() {
			const cols = this.columns();
			this.$c.find(".orq-table thead").html(`<tr>${cols.map((c) => `<th>${c.head}</th>`).join("")}</tr>`);
			const $tb = this.$c.find(".orq-table tbody").empty();
			this.$c.find(".orq-actions").toggle(this.card === "pending");
			if (!this.rows.length) {
				$tb.append(`<tr><td colspan="${cols.length}" class="text-muted text-center">${__("No requests for these filters")}</td></tr>`);
			} else {
				$tb.append(this.rows.map((row, i) => `<tr>${cols.map((c) => `<td>${c.cell(row, i)}</td>`).join("")}</tr>`).join(""));
			}
			this.sync_checks();
		}

		sync_checks() {
			this.$c.find(".orq-pick").each((_i, el) => {
				el.checked = this.selected.has(el.getAttribute("data-req"));
			});
			let total = 0;
			this.$c.find(".orq-pick-row").each((_i, el) => {
				const row = this.rows[cint(el.getAttribute("data-row"))];
				const names = row ? pending_names(row) : [];
				const n = names.filter((x) => this.selected.has(x)).length;
				el.disabled = !names.length;
				el.checked = names.length > 0 && n === names.length;
				el.indeterminate = n > 0 && n < names.length;
			});
			this.rows.forEach((row) => (total += pending_names(row).length));
			const all = this.$c.find(".orq-all")[0];
			if (all) {
				all.checked = total > 0 && this.selected.size === total;
				all.indeterminate = this.selected.size > 0 && this.selected.size < total;
			}
			const sel = [...this.selected];
			const sos = new Set(sel.map((n) => this.index[n] && this.index[n].row.sales_order).filter(Boolean));
			this.$c
				.find(".orq-picked")
				.text(
					sel.length
						? __("{0} selected across {1}", [
								plural(sel.length, __("1 request"), __("{0} requests", [sel.length])),
								plural(sos.size, __("1 Sales Order"), __("{0} Sales Orders", [sos.size])),
						  ])
						: __("Select requests to approve or reject")
				);
			this.$c.find(".orq-approve-all, .orq-reject-all").prop("disabled", !sel.length);
		}

		items_of(names) {
			return names
				.filter((n) => this.index[n])
				.map((n) => ({
					name: n,
					request_type: this.index[n].req.request_type,
					sales_order: this.index[n].row.sales_order,
				}));
		}

		/** approve_requests / reject_requests; the table and cards reload afterwards. */
		decide(action, names, reason, extra_seen) {
			const args = { names, seen: this.seen_ids(extra_seen) };
			if (action === "reject") args.reason = reason;
			return frappe
				.xcall(API + (action === "approve" ? "approve_requests" : "reject_requests"), args, "POST", {
					freeze: true,
					freeze_message: action === "approve" ? __("Approving...") : __("Rejecting..."),
				})
				.then((r) => {
					this.load();
					return r;
				});
		}

		approve_selected() {
			const items = this.items_of([...this.selected]);
			if (!items.length) return;
			confirm_approve(items, () =>
				this.decide("approve", items.map((x) => x.name)).then((r) => r && show_results(r, "approve")).catch(() => {})
			);
		}

		reject_selected() {
			const items = this.items_of([...this.selected]);
			if (!items.length) return;
			ask_reject(items, (reason) =>
				this.decide("reject", items.map((x) => x.name), reason).then((r) => r && show_results(r, "reject")).catch(() => {})
			);
		}

		/** spec 17.13: retry the approved changes of a Change Request whose execution failed. */
		retry(name) {
			const x = this.index[name];
			if (!x || x.req.request_type === CANCELLATION || x.req.request_status !== FAILED) return;
			const d = new frappe.ui.Dialog({
				title: __("Retry Request"),
				fields: [{ fieldtype: "HTML", fieldname: "info" }],
				primary_action_label: __("Retry"),
				primary_action: () => {
					d.hide();
					frappe
						.xcall(API + "retry_request", { name }, "POST", { freeze: true, freeze_message: __("Retrying...") })
						.then((r) => {
							if (r && r.ok) {
								frappe.show_alert({ message: __("Changes applied."), indicator: "green" }, 6);
							} else {
								frappe.msgprint({
									title: __("Request {0}", [name]),
									message: `<p>${pill(r && r.request_status)}</p><p>${safe_msg(r && r.message)}</p>`,
									indicator: "orange",
								});
							}
							this.load();
						})
						.catch(() => this.load());
				},
			});
			d.fields_dict.info.$wrapper.html(
				`<p>${__("Retry the approved changes of {0}? The latest document details will be checked again first.", [
					req_link(name),
				])}</p>`
			);
			d.show();
		}

		approve_one(name, ctx) {
			const items = ctx ? ctx_items(ctx, [name]) : this.items_of([name]);
			if (!items.length) return;
			confirm_approve(items, () =>
				this.decide("approve", [name], null, ctx && ctx.names)
					.then((r) => {
						if (!r) return;
						show_single_result(r, "approve");
						if (ctx) this.after_modal_action(ctx, r);
					})
					.catch(() => {})
			);
		}

		reject_one(name, ctx) {
			const items = ctx ? ctx_items(ctx, [name]) : this.items_of([name]);
			if (!items.length) return;
			ask_reject(items, (reason) =>
				this.decide("reject", [name], reason, ctx && ctx.names)
					.then((r) => {
						if (!r) return;
						show_single_result(r, "reject");
						if (ctx) this.after_modal_action(ctx, r);
					})
					.catch(() => {})
			);
		}

		// ── Request Details modal (spec 10.8) ─────────────────────────────────
		open_details(row) {
			const d = new frappe.ui.Dialog({
				title: __("Request Details"),
				size: "extra-large",
				fields: [{ fieldtype: "HTML", fieldname: "body" }],
			});
			const names = (row.requests || []).map((q) => q.name);
			// nothing is ticked at first; a single request has nothing to choose from, so it is shown
			const ctx = { d, row, names, list: [], current: null, picked: new Set(names.length === 1 ? names : []) };
			ctx.$body = d.fields_dict.body.$wrapper;
			ctx.$body.on("click", ".orq-m-eye", (e) => {
				ctx.current = $(e.currentTarget).attr("data-req");
				this.render_modal(ctx);
			});
			ctx.$body.on("change", ".orq-m-pick", (e) => {
				const name = $(e.currentTarget).attr("data-req");
				e.currentTarget.checked ? ctx.picked.add(name) : ctx.picked.delete(name);
				this.show_picked(ctx);
			});
			ctx.$body.on("change", ".orq-m-pick-all", (e) => {
				ctx.picked = new Set(e.currentTarget.checked ? ctx.list.map((q) => q.name) : []);
				this.show_picked(ctx);
			});
			ctx.$body.on("click", ".orq-m-back", () => {
				ctx.current = null;
				this.render_modal(ctx);
			});
			ctx.$body.on("click", ".orq-m-close", () => d.hide());
			ctx.$body.on("click", ".orq-m-approve", (e) => this.approve_one($(e.currentTarget).attr("data-req"), ctx));
			ctx.$body.on("click", ".orq-m-reject", (e) => this.reject_one($(e.currentTarget).attr("data-req"), ctx));
			ctx.$body.on("click", ".orq-m-approve-all", () => this.modal_bulk(ctx, "approve"));
			ctx.$body.on("click", ".orq-m-reject-all", () => this.modal_bulk(ctx, "reject"));
			d.show();
			this.fetch_details(ctx);
		}

		fetch_details(ctx) {
			ctx.$body.html(`<div class="text-muted">${__("Loading...")}</div>`);
			return frappe
				.xcall(API + "get_request_details", { names: ctx.names })
				.then((list) => {
					ctx.list = list || [];
					this.render_modal(ctx);
				})
				.catch(() => ctx.$body.html(""));
		}

		/** spec 10.11: after a decision the modal shows any request received meanwhile. */
		after_modal_action(ctx, r) {
			const fresh = ((r && r.new_requests) || []).filter((n) => !ctx.names.includes(n));
			if (fresh.length) {
				ctx.names = ctx.names.concat(fresh);
				ctx.current = null;
			}
			this.fetch_details(ctx);
		}

		modal_bulk(ctx, action) {
			// spec 10.10: only the ticked requests
			const names = ctx.list.filter((q) => q.request_status === PENDING && ctx.picked.has(q.name)).map((q) => q.name);
			if (!names.length) return;
			const items = ctx_items(ctx, names);
			const run = (reason) =>
				this.decide(action, names, reason, ctx.names)
					.then((r) => {
						if (!r) return;
						show_results(r, action);
						this.after_modal_action(ctx, r);
					})
					.catch(() => {});
			action === "approve" ? confirm_approve(items, () => run(null)) : ask_reject(items, run);
		}

		render_modal(ctx) {
			const row = ctx.row;
			const head = `<div class="orq-m-head">
				<b>${__("Sales Order")}:</b> ${link(doc_url("Sales Order", row.sales_order), row.sales_order_display || row.sales_order)}
				${row.pick_list ? ` &middot; <b>${__("Pick List")}:</b> ${link(doc_url("Pick List", row.pick_list), row.pick_list)}` : ""}
				${(row.delivery_notes || []).length ? ` &middot; <b>${__("Delivery Note")}:</b> ${row.delivery_notes.map((x) => link(doc_url("Delivery Note", x), x)).join(", ")}` : ""}
				${row.customer_name ? ` &middot; ${esc(row.customer_name)}` : ""}
				${row.dispatch_date ? ` &middot; <b>${__("Dispatch Date")}:</b> ${esc(fmt_date(row.dispatch_date))}` : ""}
			</div>`;
			const q = ctx.current && ctx.list.find((x) => x.name === ctx.current);
			ctx.$body.html(`<div class="orq-m">${head}${q ? this.one_html(q) : this.all_html(ctx)}</div>`);
			if (!q && ctx.list.length) this.show_picked(ctx);
		}

		/** The requests of the row, each with a checkbox: only a ticked request shows its details. */
		all_html(ctx) {
			const list = ctx.list;
			if (!list.length) return `<div class="text-muted">${__("No request details found.")}</div>`;
			return `<table class="orq-m-table"><thead><tr>
				<th><input type="checkbox" class="orq-m-pick-all" title="${__("Select all")}"></th><th></th>
				<th>${__("Request ID")}</th><th>${__("Type")}</th>
				<th>${__("Requested From")}</th><th>${__("Requested By")}</th><th>${__("Requested At")}</th><th>${__("Request Status")}</th></tr></thead><tbody>
				${list
					.map(
						(q) => `<tr>
							<td><input type="checkbox" class="orq-m-pick" data-req="${esc(q.name)}" title="${__("Show this request")}"></td>
							<td><a class="orq-eye orq-m-eye" data-req="${esc(q.name)}" title="${__("View this request")}">${frappe.utils.icon("eye", "sm")}</a></td>
							<td style="white-space:nowrap;">${req_link(q.name)}</td><td>${esc(__(q.request_type))}</td>
							<td>${esc(__(q.requested_from))} ${q.reference_document ? link(doc_url(q.requested_from, q.reference_document), q.reference_document) : ""}</td>
							<td>${esc(q.requested_by_name || q.requested_by)}</td><td>${esc(fmt_dt(q.requested_at))}</td><td>${pill(q.request_status)}</td>
						</tr>`
					)
					.join("")}</tbody></table>
				<div class="orq-m-picked"></div>`;
		}

		/** The ticked requests below the list, and the buttons that act on them (spec 10.10). */
		show_picked(ctx) {
			const list = ctx.list;
			const picked = list.filter((q) => ctx.picked.has(q.name));
			ctx.$body.find(".orq-m-pick").each((_i, el) => {
				el.checked = ctx.picked.has($(el).attr("data-req"));
			});
			ctx.$body.find(".orq-m-pick-all").prop({
				checked: !!picked.length && picked.length === list.length,
				indeterminate: !!picked.length && picked.length < list.length,
			});
			let html = picked.length
				? picked.map((q) => this.section_html(q)).join("")
				: `<div class="text-muted orq-m-none">${__("Select a request to see its details.")}</div>`;
			const n = picked.filter((q) => q.request_status === PENDING).length;
			const off = n ? "" : " disabled";
			html += `<div class="orq-m-actions">
				${list.some((q) => q.request_status === PENDING) ? `<button class="btn btn-sm btn-primary orq-m-approve-all"${off}>${__("Approve All")} (${n})</button>
					<button class="btn btn-sm btn-default orq-m-reject-all"${off}>${__("Reject All")} (${n})</button>` : ""}
				<button class="btn btn-sm btn-default orq-m-close">${__("Close")}</button>
			</div>`;
			ctx.$body.find(".orq-m-picked").html(html);
		}

		/** One request under its own ID: 10.8.1 requested changes, or 10.8.2 cancellation scope. */
		section_html(q) {
			const head = `<div class="orq-m-sep"><b>${req_link(q.name)}</b>
				<span>${esc(__("{0} Request", [__(q.request_type)]))}</span>
				<span class="text-muted">${__("Requested From")}: ${esc(__(q.requested_from))}</span></div>`;
			if (q.request_type === CANCELLATION) return `<div class="orq-m-req">${head}${scope_html(q)}</div>`;
			const all = q.changes || [];
			const rows = all
				.filter((c) => !cint(c.calculated))
				.concat(all.filter((c) => cint(c.calculated)))
				.map(
					(c) => `<tr class="${cint(c.calculated) ? "orq-calc" : ""}">
						<td>${field_cell(c, q)}</td>
						<td><span class="orq-prev">${multi(c.previous_value) || dash}</span></td>
						<td><span class="orq-prop">${multi(c.proposed_value) || dash}</span></td>
					</tr>`
				);
			if (q.fulfilment_action) {
				rows.push(`<tr><td>${__("Fulfilment Action")} <span class="orq-tag">${__("Remaining Quantity")}</span></td>
					<td>${dash}</td><td><span class="orq-prop">${esc(__(q.fulfilment_action))}</span></td></tr>`);
			}
			return `<div class="orq-m-req">${head}
				<table class="orq-m-table orq-m-changes"><thead><tr><th>${__("Field / Product")}</th>
				<th>${__("Previous Value")}</th><th>${__("Proposed Value")}</th></tr></thead>
				<tbody>${rows.join("") || `<tr><td colspan="3" class="text-muted">${__("No changes recorded.")}</td></tr>`}</tbody></table></div>`;
		}

		/** 10.8.1 Individual Request Details, with Approve / Reject / Close for that request. */
		one_html(q) {
			const kv = [
				[__("Request ID"), req_link(q.name)],
				[__("Request Type"), esc(__(q.request_type))],
				[__("Request Status"), pill(q.request_status)],
				[__("Created By"), esc(q.created_by) || dash],
				[__("Requested By"), esc(q.requested_by_name || q.requested_by) || dash],
				[__("Requested At"), esc(fmt_dt(q.requested_at)) || dash],
				[__("Requested From"), esc(__(q.requested_from))],
				[
					__("Originating Document ID"),
					q.reference_document ? link(doc_url(q.requested_from, q.reference_document), q.reference_document) : dash,
				],
				[__("Reason"), multi(q.reason) || dash],
				[__("Remarks for Accounts"), multi(q.remarks) || dash],
			];
			if (q.fulfilment_action) kv.push([__("Fulfilment Action"), esc(__(q.fulfilment_action))]);
			if (q.approved_by) kv.push([__("Approved By"), `${esc(q.approved_by)} ${esc(fmt_dt(q.approved_at))}`]);
			if (q.rejected_by) {
				kv.push([__("Rejected By"), `${esc(q.rejected_by)} ${esc(fmt_dt(q.rejected_at))}`]);
				kv.push([__("Rejection Reason"), multi(q.rejection_reason) || dash]);
			}
			if (q.execution_failure_reason) kv.push([__("Execution Failure Reason"), multi(q.execution_failure_reason)]);
			let html = `<div style="margin-bottom:12px;"><a class="orq-m-back">${frappe.utils.icon("arrow-left", "sm")} ${__("All requests of this order")}</a></div>
				<div class="orq-kv">${kv.map(([k, v]) => `<div>${esc(k)}</div><div>${v}</div>`).join("")}</div>`;
			if (q.request_type === CANCELLATION) {
				html += `<h6>${__("Cancellation Scope")}</h6>${scope_html(q)}`;
			} else {
				const table = (items) => `<table class="orq-m-table"><thead><tr><th>${__("Document")}</th><th>${__("Field / Product")}</th>
					<th>${__("Previous Value")}</th><th>${__("Proposed Value")}</th></tr></thead><tbody>${items
						.map(
							(c) => `<tr><td>${esc(__(c.target_doctype))} ${c.target_document ? link(doc_url(c.target_doctype, c.target_document), c.target_document) : ""}</td>
								<td>${field_cell(c, q, true)}</td>
								<td><span class="orq-prev">${multi(c.previous_value) || dash}</span></td>
								<td><span class="orq-prop">${multi(c.proposed_value) || dash}</span></td></tr>`
						)
						.join("")}</tbody></table>`;
				const requested = (q.changes || []).filter((c) => !cint(c.calculated));
				const calculated = (q.changes || []).filter((c) => cint(c.calculated));
				html += `<h6>${__("Requested Changes")}</h6>` + (requested.length ? table(requested) : `<div class="text-muted">${__("No changes recorded.")}</div>`);
				if (calculated.length) html += `<h6>${__("Calculated Values")}</h6>` + table(calculated);
			}
			html += `<div class="orq-m-actions">
				${q.request_status === PENDING ? `<button class="btn btn-sm btn-primary orq-m-approve" data-req="${esc(q.name)}">${__("Approve")}</button>
					<button class="btn btn-sm btn-default orq-m-reject" data-req="${esc(q.name)}">${__("Reject")}</button>` : ""}
				<button class="btn btn-sm btn-default orq-m-close">${__("Close")}</button>
			</div>`;
			return html;
		}
	}

	function ctx_items(ctx, names) {
		return names.map((n) => {
			const q = ctx.list.find((x) => x.name === n) || {};
			return { name: n, request_type: q.request_type, sales_order: ctx.row.sales_order };
		});
	}

	function field_cell(c, q, no_target) {
		let h = esc(c.field_label || c.field_name);
		if (c.product_category && c.product_category !== "Order Items") h += ` <span class="text-muted small">(${esc(__(c.product_category))})</span>`;
		if (c.change_action && c.change_action !== "Modify") h += ` <span class="orq-tag">${esc(__(c.change_action))}</span>`;
		if (cint(c.calculated)) h += ` <span class="orq-tag">${__("Calculated")}</span>`;
		if (!no_target && c.target_document && !(c.target_doctype === q.requested_from && c.target_document === q.reference_document)) {
			h += `<div class="text-muted small">${esc(__(c.target_doctype))} ${link(doc_url(c.target_doctype, c.target_document), c.target_document)}</div>`;
		}
		return h;
	}

	// 10.8.2: every document of the order, and whether the request includes it
	function scope_html(q) {
		const rows = q.scope_table && q.scope_table.length
			? q.scope_table
			: (q.cancellation || []).map((d) => ({ document_type: d.document_type, document_id: d.document_id, current_status: d.current_status, included: 1 }));
		if (!rows.length) return `<div class="text-muted">${__("No documents recorded.")}</div>`;
		return `<table class="orq-m-table"><thead><tr><th>${__("Document")}</th><th>${__("Document ID")}</th>
			<th>${__("Current Status")}</th><th>${__("Included in Request")}</th></tr></thead><tbody>${rows
				.map(
					(d) => `<tr><td>${esc(__(d.document_type))}</td><td>${link(doc_url(d.document_type, d.document_id), d.document_id)}</td>
						<td>${esc(__(d.current_status || "")) || dash}</td>
						<td>${d.included ? `<b>${__("Yes")}</b>` : __("No")}</td></tr>`
				)
				.join("")}</tbody></table>`;
	}

	alpinos.order_requests_accounts.card_html = function (counts) {
		add_style();
		const p = counts && counts.pending ? counts.pending : counts;
		return card_markup(
			"orq-c-pending",
			`data-card="requests" title="${__("Click to review the requests")}"`,
			__("Change & Cancellation Requests"),
			"git-pull-request",
			p,
			pending_unit,
			false
		);
	};

	alpinos.order_requests_accounts.mount = function (page, $container, opts) {
		return new RequestsView(page, $container, opts);
	};

	// spec 12.8: the records an Accounts Format Report export leaves out
	alpinos.order_requests_accounts.exclusions_html = function (r) {
		const refs = (r && r.excluded) || [];
		if (!refs.length) return "";
		return `<p>${esc((r && r.message) || EXCLUDED_MSG)}</p>
			<div class="orq-excluded"><b>${__("Excluded")}:</b> ${refs.map((ref) => so_link(ref)).join(", ")}</div>`;
	};

	alpinos.order_requests_accounts.show_export_exclusions = function (r, proceed, label) {
		add_style();
		const html = alpinos.order_requests_accounts.exclusions_html(r);
		if (!html) {
			proceed && proceed();
			return;
		}
		if (!proceed) {
			frappe.msgprint({ title: __("Records Excluded"), message: html, indicator: "orange" });
			return;
		}
		const d = new frappe.ui.Dialog({
			title: __("Records Excluded"),
			fields: [{ fieldtype: "HTML", fieldname: "info" }],
			primary_action_label: label || __("Continue"),
			primary_action: () => {
				d.hide();
				proceed();
			},
		});
		d.fields_dict.info.$wrapper.html(html);
		d.show();
	};
})();
