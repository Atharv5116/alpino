// SO / PL / DN Change & Cancellation Requests on the document pages (spec Sections 1.5, 3-9,
// 13, 14). Server: alpinos.order_requests (api, logs, cancellation). Every rule is checked
// there; this file only shows the state of a document and collects the request.
//
//   alpinos.order_requests.mount(page_or_frm, doctype, name, opts)
//       opts.$container  where the banner goes (default: page.main / the form layout)
//       opts.reload      reloads the page after a request, a cancellation or a retry
//       opts.on_context  called with the request context (pages lock their own edit controls)
//       opts.change_mode the page's Change Request mode adapter (see "Change Request mode")
//       opts.download_buttons  () => the page's download / print buttons, disabled while the
//                        server says downloads are restricted (spec 9.4)
//   alpinos.order_requests.clear(page_or_frm)
//   alpinos.order_requests.change_logs(doctype, name) / activity_logs(doctype, name)
//   alpinos.order_requests.open_pending_cancellations(module)   module: "Pick List" | "Sales Order"
//   alpinos.order_requests.can_view_pending(module) / consume_pending_route(module)
//   alpinos.order_requests.protect_masked($root)   a masked invoice number cannot be selected
//
// The desk forms of Sales Order, Pick List and Delivery Note get the same banner and buttons
// (bottom of this file).
frappe.provide("alpinos.order_requests");

(function () {
	const NS = alpinos.order_requests;
	const API = "alpinos.order_requests.api.";
	const LOGS = "alpinos.order_requests.logs.";
	const REQUEST_ROUTE = "order-change-and-cancellation-request";
	const MASK = "••••••••";
	const EXISTING = "Existing Workflow";
	const LOCKED = "Locked Order";
	const FAILED = "Execution Failed";
	const SO = "Sales Order";
	const PL = "Pick List";
	const DN = "Delivery Note";
	const DOC_ROUTE = { [SO]: "sales-order-entry-view", [PL]: "pick_list_entry", [DN]: "delivery_note_entry" };
	const WAREHOUSE_ROLES = ["Warehouse Admin", "Warehouse Manager"];
	const SALES_ROLES = ["Sales Admin", "Sales Manager"];
	const ECOM_ROLES = ["E-Commerce Admin", "E-Commerce Manager"];
	const ACCOUNTS_ROLES = ["Accounts User", "Accounts Manager"];
	const STATUS_COLOR = {
		"Pending Accounts Approval": "orange",
		Rejected: "red",
		Approved: "blue",
		"Changes Applied": "green",
		"Pending Warehouse Cancellation": "yellow",
		"Pending Sales Order Cancellation": "purple",
		"Cancellation Completed": "green",
		"Execution Failed": "red",
	};
	const STEP_COLOR = { Pending: "orange", Completed: "green", Failed: "red" };
	const CHANGE_TYPE = { Modified: "Modified", Removed: "Removed", Restored: "Restored", Auto: "Automatically Calculated" };
	const ACTION_LABEL = { Modify: "Modified", Remove: "Removed", Restore: "Restored" };
	const CATEGORY = {
		"": "Order Items",
		Items: "Order Items",
		"Marketing Freebies": "Marketing Freebies",
		"Scheme Table": "Scheme Products",
		"Scheme Products": "Scheme Products",
		"Additional Units": "Additional Units - Damage",
		"Additional Units - Damage": "Additional Units - Damage",
	};
	NS.MASK = MASK;
	NS.STATUS_COLOR = STATUS_COLOR;

	const lock_message = () =>
		__("This order is locked because the Accounts Format Report has been downloaded. Kindly raise a Change or Cancellation Request.");

	// ── small helpers ───────────────────────────────────────────────────────────
	const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
	const base = () => (window.location.pathname.startsWith("/desk") ? "/desk" : "/app");
	const request_url = (n) => `${base()}/${REQUEST_ROUTE}/${encodeURIComponent(n)}`;
	const doc_url = (dt, n) => `${base()}/${DOC_ROUTE[dt] || frappe.router.slug(dt)}/${encodeURIComponent(n)}`;
	const doc_link = (dt, n) => (n ? `<a href="${doc_url(dt, n)}" target="_blank" rel="noopener">${esc(n)}</a>` : "");
	const has_role = (list) =>
		frappe.session.user === "Administrator" || (frappe.user_roles || []).some((r) => list.includes(r));
	// the request document itself is opened by the Admin / BA team (System Manager) only: everyone
	// else sees its ID as text (server: common.can_open_request)
	const can_open_request = () => has_role(["System Manager"]);
	const request_link = (n) =>
		!n ? "" : can_open_request() ? `<a href="${request_url(n)}" target="_blank" rel="noopener">${esc(n)}</a>` : esc(n);
	const plain = (html) => frappe.utils.strip_html ? frappe.utils.strip_html(html || "") : $("<div>").html(html || "").text();
	NS.request_url = request_url;
	NS.request_link = request_link;
	NS.can_open_request = can_open_request;
	NS.doc_url = doc_url;
	NS.doc_link = doc_link;

	function when(v) {
		if (!v) return "";
		try {
			return frappe.datetime.str_to_user(v);
		} catch (e) {
			return String(v);
		}
	}

	function who(u) {
		if (!u) return "";
		if (u === "System") return __("System");
		try {
			return frappe.user.full_name(u) || u;
		} catch (e) {
			return u;
		}
	}

	/** One value for display: escaped, a date in the user's format, a masked invoice unselectable. */
	function show_value(v) {
		if (v === null || v === undefined || v === "") return `<span class="text-muted">-</span>`;
		let s = String(v);
		if (/^\d{4}-\d{2}-\d{2}( 00:00:00(\.0+)?)?$/.test(s)) s = frappe.datetime.str_to_user(s.slice(0, 10));
		if (s.indexOf(MASK) !== -1) return esc(s).split(MASK).join(`<span class="ocr-masked">${MASK}</span>`);
		return esc(s);
	}
	NS.show_value = show_value;

	const pill = (status, map) => `<span class="indicator-pill ${(map || STATUS_COLOR)[status] || "gray"}">${esc(__(status))}</span>`;

	function same(a, b, type) {
		if (type === "Date") return String(a || "").slice(0, 10) === String(b || "").slice(0, 10);
		if (type === "Float") return Math.abs(flt(a) - flt(b)) < 1e-6;
		return String(a == null ? "" : a).trim() === String(b == null ? "" : b).trim();
	}

	function say(title, html, indicator) {
		frappe.msgprint({ title, message: html || "", indicator: indicator || "orange" });
	}

	/** Roles of the department that executes a step on this document type (spec 2.3). */
	function dept_roles(doctype, channel) {
		if (doctype === PL || doctype === DN) return WAREHOUSE_ROLES;
		return String(channel || "").toLowerCase().replace("-", "") === "ecom" ? ECOM_ROLES : SALES_ROLES;
	}

	/** Who may press Retry on a request whose execution failed (the server decides). */
	NS.can_retry_request = function (req) {
		if (!req || req.request_status !== FAILED) return false;
		if (req.request_type === "Change") {
			return has_role(ACCOUNTS_ROLES) || has_role(dept_roles(req.requested_from, req.channel));
		}
		const failed = [SO, PL, DN].find((dt) => String(req.failed_document || "").startsWith(dt + " "));
		if (failed) return has_role(dept_roles(failed, req.channel));
		return has_role(WAREHOUSE_ROLES.concat(SALES_ROLES, ECOM_ROLES));
	};

	let style_added = false;
	function add_style() {
		if (style_added) return;
		style_added = true;
		$(`<style>
			.ocr-banner { margin: 0 0 12px; }
			.ocr-banner .alert { margin-bottom: 8px; font-size: 13px; }
			.ocr-banner .alert a { text-decoration: underline; }
			.ocr-actions { margin-top: 8px; display: flex; gap: 8px; flex-wrap: wrap; }
			.ocr-pending { border: 1px solid var(--border-color, #e2e2e2); border-radius: 8px; padding: 10px 14px;
				margin-bottom: 8px; background: var(--card-bg, #fff); }
			.ocr-banner .ocr-pending > summary { color: var(--text-color, #1f272e); margin: 0; }
			.ocr-banner .ocr-pending[open] > summary { margin-bottom: 6px; }
			.ocr-open-req { margin-left: auto; }
			.ocr-title { font-weight: 600; font-size: 13px; margin-bottom: 6px; }
			.ocr-req { border-top: 1px solid var(--border-color, #e2e2e2); padding: 8px 0; font-size: 12px; }
			.ocr-req:first-of-type { border-top: 0; }
			.ocr-req-head { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 4px; font-size: 13px; }
			.ocr-req-meta { color: var(--text-muted, #6b7280); margin-bottom: 4px; }
			.ocr-req-meta span { margin-right: 14px; }
			.ocr-fail { color: var(--red-600, #c92a2a); margin-top: 6px; }
			.ocr-table { width: 100%; border-collapse: collapse; margin: 6px 0; font-size: 12px; }
			.ocr-table th, .ocr-table td { padding: 5px 8px; border-bottom: 1px solid var(--border-color, #e2e2e2);
				text-align: left; vertical-align: top; }
			.ocr-table th { font-weight: 600; color: var(--text-muted, #6b7280); white-space: nowrap; }
			.ocr-table .ocr-num { width: 110px; }
			.ocr-table input.ocr-in { height: 28px; padding: 2px 6px; font-size: 12px; }
			.ocr-table tr.ocr-removed td { text-decoration: line-through; opacity: 0.6; }
			.ocr-table tr.ocr-removed td.ocr-keep { text-decoration: none; opacity: 1; }
			.ocr-prev { color: var(--red-600, #c92a2a); }
			.ocr-tag { font-size: 11px; color: var(--text-muted, #6b7280); }
			.ocr-group { font-weight: 600; margin: 10px 0 2px; font-size: 12px; }
			.ocr-scroll { overflow-x: auto; max-height: 60vh; overflow-y: auto; }
			.ocr-dlg-alert .alert { margin-bottom: 8px; }
			.ocr-disabled { opacity: 0.5; }
			.ocr-log-group { border: 1px solid var(--border-color, #e2e2e2); border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; }
			.ocr-log-meta { display: flex; flex-wrap: wrap; gap: 4px 18px; font-size: 12px; color: var(--text-muted, #6b7280); margin-bottom: 4px; }
			.ocr-log-meta b { color: var(--text-color, #1f272e); font-weight: 600; }
			.ocr-masked, .ocr-masked-input { user-select: none !important; -webkit-user-select: none !important; }
			.ocr-masked-input { pointer-events: none; }
			.ocr-banner details summary, .ocr-dlg details summary { cursor: pointer; color: var(--text-muted, #6b7280); }
			.ocr-dl-off { opacity: 0.5 !important; cursor: not-allowed !important; }
			.ocr-cr-bar { position: sticky; top: var(--page-head-height, 48px); z-index: 5;
				display: flex; gap: 12px; align-items: center; justify-content: space-between; flex-wrap: wrap;
				margin: 0 0 12px; padding: 10px 14px; font-size: 13px; border-radius: 8px;
				border: 1px solid var(--blue-300, #90c2f9); border-left: 4px solid var(--primary, #2490ef);
				background: var(--blue-50, #eef6fe); color: var(--text-color, #1f272e); }
			.ocr-cr-title { font-weight: 600; font-size: 14px; margin-bottom: 2px; }
			.ocr-cr-actions { display: flex; gap: 8px; }
			.ocr-cr-on .page-actions { visibility: hidden; }
			.ocr-cr-on .layout-main-section .btn:not(.ocr-cr-btn) { pointer-events: none; opacity: 0.45; }
			.ocr-cr-on .lot-cell a.lot-pick { pointer-events: none; }
			.ocr-cr-in, .ocr-cr-restore-qty:not(:disabled) { border: 1px solid var(--primary, #2490ef) !important;
				background: var(--control-bg, #fff) !important; box-shadow: 0 0 0 2px rgba(36, 144, 239, 0.15); }
			.ocr-cr-in.ocr-cr-changed { background: var(--yellow-50, #fffbeb) !important; }
			tr.ocr-cr-removed > td { text-decoration: line-through; opacity: 0.55; }
			tr.ocr-cr-removed > td.ocr-cr-keep { text-decoration: none; opacity: 1; }
		</style>`).appendTo("head");
		// a masked invoice number is never copied (spec 9.5)
		document.addEventListener("copy", (e) => {
			const sel = String(window.getSelection ? window.getSelection() : "");
			if (sel.indexOf(MASK) !== -1) e.preventDefault();
		});
	}

	/** A masked invoice number: not selectable, no hover text (spec 9.5). */
	NS.protect_masked = function ($root) {
		add_style();
		$root = $($root);
		if (!$root.length) return;
		$root.find("input, textarea").each(function () {
			if (String(this.value || "").indexOf(MASK) !== -1) {
				$(this).addClass("ocr-masked-input").removeAttr("title").prop("readonly", true);
			} else if ($(this).hasClass("ocr-masked-input")) {
				$(this).removeClass("ocr-masked-input");
			}
		});
		$root.find(".control-value, .like-disabled-input, .static-area, td, span, a").each(function () {
			if (!this.children.length && String(this.textContent || "").indexOf(MASK) !== -1) {
				$(this).addClass("ocr-masked").removeAttr("title");
			}
		});
	};

	// ── host: a frappe.ui.Page or a desk form ─────────────────────────────────
	function host_of(target) {
		const st = target.__ocr || (target.__ocr = { buttons: [], seq: 0 });
		st.target = target;
		st.is_frm = !!(target.doc && typeof target.add_custom_button === "function");
		return st;
	}

	function $parent(st) {
		if (st.opts && st.opts.$container) return $(st.opts.$container);
		return st.is_frm ? $(st.target.layout && st.target.layout.wrapper) : $(st.target.main);
	}

	function add_button(st, label, fn, group) {
		const t = st.target;
		// handlers read the state at click time, so a button left from an earlier load acts on the current one
		const action = () => {
			fn();
		};
		const btn = st.is_frm ? t.add_custom_button(label, action, group) : t.add_inner_button(label, action, group);
		st.buttons.push([label, group]);
		return btn;
	}

	function remove_buttons(st) {
		const t = st.target;
		const page = st.is_frm ? t.page : t;
		(st.buttons || []).forEach(([label, group]) => {
			try {
				if (st.is_frm) t.remove_custom_button(label, group);
				else t.remove_inner_button(label, group);
				// the copy Frappe adds to the small-screen menu is not removed with the button
				const menu_label = group ? `${group} > ${label}` : label;
				$(page && page.menu)
					.find(".menu-item-label")
					.filter(function () {
						return $(this).text().trim() === menu_label;
					})
					.closest("li")
					.remove();
			} catch (e) {
				// the page toolbar was cleared meanwhile
			}
		});
		st.buttons = [];
	}

	function reload(st) {
		if (st.opts && typeof st.opts.reload === "function") return st.opts.reload();
		if (st.is_frm) return st.target.reload_doc();
		return NS.mount(st.target, st.doctype, st.name, st.opts);
	}

	NS.clear = function (target) {
		if (!target || !target.__ocr) return;
		const st = target.__ocr;
		st.seq++;
		end_mode(st, false);
		if (st.$banner) st.$banner.remove();
		st.$banner = null;
		remove_buttons(st);
		st.ctx = null;
		apply_downloads(st);
	};

	NS.mount = function (target, doctype, name, opts = {}) {
		if (!target || !DOC_ROUTE[doctype] || !name || name === "New Pick List" || String(name).startsWith("new-")) {
			if (target) NS.clear(target);
			return Promise.resolve(null);
		}
		add_style();
		const st = host_of(target);
		if (st.doctype !== doctype || st.name !== name) NS.clear(target);
		// the page was drawn again: a Change Request mode on it has ended
		end_mode(st, false);
		st.doctype = doctype;
		st.name = name;
		st.opts = opts;
		const seq = ++st.seq;
		NS.protect_masked($parent(st));
		return frappe
			.xcall(API + "get_request_context", { doctype, name })
			.then((ctx) => {
				if (seq !== st.seq || !ctx) return null;
				st.ctx = ctx;
				render(st);
				if (typeof opts.on_context === "function") {
					try {
						opts.on_context(ctx);
					} catch (e) {
						console.error(e);
					}
				}
				// Change Request chosen on the desk form: the page opens in Change Request mode
				const pm = pending_mode;
				if (pm && pm.doctype === doctype && pm.name === name && opts.change_mode) {
					pending_mode = null;
					if (Date.now() - pm.at < 60000 && ctx.can_raise) NS.raise_change(target);
				}
				return ctx;
			})
			.catch((e) => {
				if (e instanceof Error) console.error(e);
				return null;
			});
	};

	// ── the banner ─────────────────────────────────────────────────────────────
	function render(st) {
		const $p = $parent(st);
		if (st.$banner) st.$banner.remove();
		st.$banner = null;
		const html = banner_html(st);
		if (html && $p.length) {
			st.$banner = $(`<div class="ocr-banner">${html}</div>`).prependTo($p);
			// keep the banner usable on a view-only page (alpinos_view_only.js greys out page buttons)
			st.$banner.find(".btn").addClass("alp-keep");
			st.$banner.on("click", "[data-ocr-act]", (e) => {
				e.preventDefault();
				const $b = $(e.currentTarget);
				const act = $b.attr("data-ocr-act");
				if (act === "execute") execute(st);
				else if (act === "retry") retry(st, $b.attr("data-request"));
			});
		}
		remove_buttons(st);
		add_buttons(st);
		apply_downloads(st);
		NS.protect_masked($p);
	}

	function banner_html(st) {
		const ctx = st.ctx || {};
		const parts = [];
		// spec 1.5: the lock message, for everyone who can read the document
		if (ctx.controlled || ctx.stage === LOCKED) {
			parts.push(`<div class="alert alert-warning">${esc(lock_message())}</div>`);
		}
		// spec 9.10: the current restriction, with its request links (server HTML)
		if (ctx.message && ctx.stage && ctx.stage !== EXISTING && ctx.stage !== LOCKED) {
			parts.push(`<div class="alert alert-danger">${ctx.message}</div>`);
		}
		// spec 7.5 / 7.8: an approved cancellation this document is part of
		const ac = ctx.approved_cancellation;
		if (ac) {
			const failed_here = ac.status === FAILED && failed_doc_of(st, ac.request) === `${st.doctype} ${st.name}`;
			const label = failed_here ? __("Retry Cancellation") : __("Cancel {0}", [__(st.doctype)]);
			const btn = executable_now(st, ac)
				? `<div class="ocr-actions"><button class="btn btn-xs btn-danger" data-ocr-act="execute">${esc(label)}</button></div>`
				: "";
			const note = st.doctype === SO && ac.status && ac.status !== FAILED
				? `<div>${esc(__("Warehouse cancels the linked Delivery Notes and Pick Lists first."))}</div>`
				: "";
			parts.push(`<div class="alert alert-info">${esc(ac.message)} (${request_link(ac.request)})${note}${btn}</div>`);
		}
		if ((ctx.pending || []).length) parts.push(pending_html(st));
		if ((ctx.rejected || []).length) parts.push(rejected_html(ctx.rejected));
		return parts.join("");
	}

	function failed_doc_of(st, request) {
		const req = ((st.ctx || {}).pending || []).find((r) => r.name === request);
		return String((req && req.failed_document) || "");
	}

	/** The department's Cancel button: a Sales Order only once Warehouse is done (spec 7.3). */
	function executable_now(st, ac) {
		if (!ac.can_execute) return false;
		if (st.doctype !== SO || !ac.status) return true;
		return ac.status === FAILED && failed_doc_of(st, ac.request).startsWith(SO + " ");
	}

	/** Closed to one line, so the document stays in view; open by itself only when a failed
	 * request is waiting for a Retry. */
	function pending_html(st) {
		const list = st.ctx.pending || [];
		const cards = list.map((r) => request_card(st, r)).join("");
		const open = list.some((r) => r.request_status === FAILED) ? " open" : "";
		return `<details class="ocr-pending"${open}><summary class="ocr-title">${__("Open Requests ({0})", [list.length])}</summary>${cards}</details>`;
	}

	function request_card(st, r) {
		const own = r.requested_from === st.doctype && r.reference_document === st.name;
		const from = own
			? __("this {0}", [__(st.doctype)])
			: `${esc(__(r.requested_from))} ${doc_link(r.requested_from, r.reference_document)}`;
		const meta = [
			`<span>${__("Requested By")}: ${esc(r.requested_by_name || r.requested_by)}</span>`,
			`<span>${__("Requested At")}: ${esc(when(r.requested_at))}</span>`,
		];
		if (r.approved_by) {
			meta.push(`<span>${__("Approved By")}: ${esc(r.approved_by)}</span>`);
			meta.push(`<span>${__("Approved At")}: ${esc(when(r.approved_at))}</span>`);
		}
		let body = "";
		if (r.request_type === "Change") {
			const changes = r.changes || [];
			body = changes_html(
				changes.filter((c) => !cint(c.calculated)),
				changes.filter((c) => cint(c.calculated)),
				st.doctype,
				st.name
			);
		} else {
			body = scope_html(r);
		}
		let fail = "";
		if (r.request_status === FAILED) {
			const can = NS.can_retry_request(Object.assign({ channel: (st.ctx || {}).channel }, r)) || can_retry_here(st, r);
			fail = `<div class="ocr-fail"><b>${__("Execution Failed")}</b>: ${esc(r.execution_failure_reason || "")}${
				r.failed_document ? ` (${esc(r.failed_document)})` : ""
			}</div>${
				can
					? `<div class="ocr-actions"><button class="btn btn-xs btn-default" data-ocr-act="retry" data-request="${esc(r.name)}">${__("Retry")}</button></div>`
					: ""
			}`;
		}
		return `<div class="ocr-req">
			<div class="ocr-req-head"><span>${esc(r.name)}</span> ${pill(r.request_status)}
				<b>${esc(__("{0} Request", [__(r.request_type)]))}</b>
				<span class="text-muted">${__("raised from")} ${from}</span>${
					can_open_request()
						? `<a class="btn btn-xs btn-default ocr-open-req" href="${request_url(r.name)}" target="_blank" rel="noopener">${__("Open Request")}</a>`
						: ""
				}</div>
			<div class="ocr-req-meta">${meta.join("")}</div>
			<div><b>${__("Reason")}:</b> ${esc(r.reason)}</div>
			<div><b>${__("Remarks")}:</b> ${esc(r.remarks)}</div>
			${body}${fail}
		</div>`;
	}

	/** A change request raised here can be retried by the department that raised it. */
	function can_retry_here(st, r) {
		const ctx = st.ctx || {};
		if (r.request_type === "Change") return !!(ctx.is_accounts || ctx.can_raise);
		const failed = [SO, PL, DN].find((dt) => String(r.failed_document || "").startsWith(dt + " "));
		return !!(failed && failed === st.doctype && ctx.can_raise);
	}

	/** Requested values (previous in red, proposed normal) and, folded, the calculated ones. */
	function changes_html(requested, calculated, doctype, name, new_label) {
		let out = values_table(requested, doctype, name, new_label);
		if (calculated.length) {
			out += `<details><summary>${__("Automatically calculated values ({0})", [calculated.length])}</summary>${values_table(
				calculated,
				doctype,
				name,
				new_label
			)}</details>`;
		}
		return out;
	}

	function values_table(rows, doctype, name, new_label) {
		if (!rows.length) return "";
		const targets = [];
		rows.forEach((c) => {
			const key = `${c.target_doctype || doctype}|${c.target_document || name}`;
			if (!targets.includes(key)) targets.push(key);
		});
		const many = targets.length > 1 || (targets[0] && targets[0] !== `${doctype}|${name}`);
		let out = "";
		targets.forEach((key) => {
			const [tdt, tdn] = key.split("|");
			const body = rows
				.filter((c) => `${c.target_doctype || doctype}|${c.target_document || name}` === key)
				.map((c) => {
					const cat = c.product_category && c.product_category !== "Order Items"
						? ` <span class="ocr-tag">(${esc(c.product_category)})</span>`
						: "";
					const kind = cint(c.calculated) || cint(c.calculated_field)
						? __("Automatically Calculated")
						: __(ACTION_LABEL[c.change_action] || c.change_action || "Modified");
					return `<tr>
						<td>${esc(c.field_label || c.field_name)}${cat}</td>
						<td class="ocr-prev">${show_value(c.previous_value)}</td>
						<td>${show_value(c.proposed_value !== undefined ? c.proposed_value : c.new_value)}</td>
						<td class="ocr-tag">${esc(kind)}</td>
					</tr>`;
				})
				.join("");
			if (many) out += `<div class="ocr-group">${esc(__(tdt))} ${doc_link(tdt, tdn)}</div>`;
			out += `<table class="ocr-table"><thead><tr>
				<th>${__("Field / Product")}</th><th>${__("Previous Value")}</th>
				<th>${esc(new_label || __("Proposed Value"))}</th><th>${__("Type")}</th>
			</tr></thead><tbody>${body}</tbody></table>`;
		});
		return out;
	}

	function scope_html(r) {
		const rows = (r.cancellation || [])
			.map((d) => `<tr>
				<td>${esc(d.execution_sequence)}</td>
				<td>${esc(__(d.document_type))}</td>
				<td>${doc_link(d.document_type, d.document_id)}</td>
				<td>${esc(d.current_status || "")}</td>
				<td>${pill(d.execution_status, STEP_COLOR)}${
					d.failure_reason ? `<div class="ocr-fail">${esc(d.failure_reason)}</div>` : ""
				}</td>
			</tr>`)
			.join("");
		return `<div><b>${__("Cancellation Scope")}:</b> ${esc(__(r.cancellation_scope || ""))}</div>
			<table class="ocr-table"><thead><tr>
				<th>${__("Sequence")}</th><th>${__("Document")}</th><th>${__("Document ID")}</th>
				<th>${__("Current Status")}</th><th>${__("Cancellation")}</th>
			</tr></thead><tbody>${rows}</tbody></table>`;
	}

	function rejected_html(list) {
		const items = list
			.map((r) => `<div style="margin-top:4px;">${request_link(r.name)}: ${esc(__("{0} Request", [__(r.request_type)]))}
				${__("rejected by {0} on {1}", [esc(r.rejected_by || ""), esc(when(r.rejected_at))])}.
				<b>${__("Rejection Reason")}:</b> ${esc(r.rejection_reason || "")}</div>`)
			.join("");
		const first = list[0];
		return `<div class="alert alert-secondary"><details ${list.length === 1 ? "open" : ""}>
			<summary>${__("Latest rejected request: {0}", [esc(first.name)])}</summary>${items}
			<div class="text-muted" style="margin-top:4px;">${__("A fresh request can be raised after reviewing the rejection reason.")}</div>
		</details></div>`;
	}

	function add_buttons(st) {
		const ctx = st.ctx || {};
		// spec 3.2: Raise Request (Change / Cancellation), only for the department that may raise
		if (ctx.can_raise) {
			const group = __("Raise Request");
			const c = add_button(st, __("Change Request"), () => NS.raise_change(st.target), group);
			const k = add_button(st, __("Cancellation Request"), () => NS.raise_cancellation(st.target), group);
			mark_disabled(c, ctx.change);
			mark_disabled(k, ctx.cancellation);
		}
		// spec 14.6: Change Logs (and the Activity Logs) for everyone who can read the document
		add_button(st, __("Change Logs"), () => NS.change_logs(st.doctype, st.name));
		add_button(st, __("Activity Logs"), () => NS.activity_logs(st.doctype, st.name));
	}

	function mark_disabled($el, info) {
		if (!$el || !$el.length || !info) return;
		if (info.eligible) {
			$el.removeClass("ocr-disabled").removeAttr("title");
		} else {
			$el.addClass("ocr-disabled").attr("title", plain(info.message));
		}
	}

	// ── execution and retry ───────────────────────────────────────────────────
	function execute(st) {
		const ac = st.ctx && st.ctx.approved_cancellation;
		if (!ac) return;
		frappe.confirm(
			__("Cancel {0} {1} under the approved Cancellation Request {2}? This cannot be undone.", [
				esc(__(st.doctype)),
				esc(st.name),
				esc(ac.request),
			]),
			() => {
				frappe.call({
					method: API + "execute_cancellation",
					args: { doctype: st.doctype, name: st.name, request: ac.request },
					freeze: true,
					freeze_message: __("Cancelling..."),
					callback: (r) => {
						if (r.exc) return;
						const m = r.message || {};
						if (m.ok) {
							frappe.show_alert({ message: __("{0} cancelled", [__(st.doctype)]), indicator: "green" }, 6);
						} else {
							say(
								__("Cancellation"),
								`${esc(__("The approved action could not be successfully executed. Kindly review the failure details."))}<br><br>${esc(m.message || "")}`,
								"red"
							);
						}
						reload(st);
					},
				});
			}
		);
	}

	function retry(st, request) {
		if (!request) return;
		frappe.confirm(__("Retry the approved request {0}?", [esc(request)]), () => {
			frappe.call({
				method: API + "retry_request",
				args: { name: request },
				freeze: true,
				freeze_message: __("Retrying..."),
				callback: (r) => {
					if (r.exc) return;
					const m = r.message || {};
					if (m.ok) {
						frappe.show_alert({ message: __("Request {0} executed", [request]), indicator: "green" }, 6);
					} else {
						say(__("Retry"), esc(m.message || ""), "red");
					}
					reload(st);
				},
			});
		});
	}

	// ── raising a request ─────────────────────────────────────────────────────
	function load_doc(doctype, name) {
		// the desk loader runs the document's onload, so a masked invoice stays masked
		return new Promise((resolve, reject) => {
			frappe.call({
				method: "frappe.desk.form.load.getdoc",
				args: { doctype, name },
				freeze: true,
				freeze_message: __("Loading..."),
				callback: (r) => {
					const doc = (r.docs || []).find((d) => d.name === name && d.doctype === doctype) || (r.docs || [])[0];
					if (doc) resolve(doc);
					else reject();
				},
				error: () => reject(),
			});
		});
	}

	function sent(st, m, kind) {
		frappe.msgprint({
			title: __("Request Sent"),
			indicator: "green",
			message: __("{0} Request {1} has been sent for Accounts approval.", [esc(__(kind)), request_link(m.name)]),
		});
		reload(st);
	}

	NS.raise_change = function (target) {
		const st = host_of(target);
		const ctx = st.ctx;
		if (!ctx) return;
		if (!ctx.change || !ctx.change.eligible) return say(__("Change Request"), (ctx.change || {}).message);
		if (st.opts && st.opts.change_mode) return start_mode(st);
		// a desk form: the document's own page opens in Change Request mode (spec 4.2, 5.2, 6.2)
		pending_mode = { doctype: st.doctype, name: st.name, at: Date.now() };
		frappe.set_route(DOC_ROUTE[st.doctype], st.name);
	};

	NS.raise_cancellation = function (target) {
		const st = host_of(target);
		const ctx = st.ctx;
		if (!ctx) return;
		if (!ctx.cancellation || !ctx.cancellation.eligible) {
			return say(__("Cancellation Request"), (ctx.cancellation || {}).message);
		}
		frappe
			.xcall(API + "get_cancellation_options", { doctype: st.doctype, name: st.name })
			.then((r) => {
				if (!r || !r.ok) return say(__("Cancellation Request"), (r || {}).message);
				new CancelDialog(st, r);
			})
			.catch(() => null);
	};

	const new_token = (name) => `${frappe.session.user}:${name}:${Date.now()}:${frappe.utils.get_random(10)}`;
	NS.load_doc = load_doc;

	// ── Change Request mode (spec 4.2, 5.2, 6.2) ─────────────────────────────
	// Raise Request > Change Request opens the document's own page in Change Request mode. The
	// page keeps its layout and calculations; its adapter (opts.change_mode of mount) turns only
	// the permitted fields into inputs, everything else stays read-only. Preview Changes asks
	// the server for the previous, proposed and calculated values, and the review dialog takes
	// the Reason and Remarks for Accounts and sends the request (one client token per mode).
	//
	//   opts.change_mode = {
	//       enter(session)  make the permitted fields editable (may return a Promise; a rejection
	//                       with {message} is shown)
	//       collect()       the proposal {header, items, restore} or {error: plain text}
	//       leave()         discard: reload the page as it was
	//       note()          one line on how the fields behave (optional)
	//   }
	// A desk form has no such mode: Change Request opens the document's page in it.
	let pending_mode = null;

	function start_mode(st) {
		const adapter = st.opts && st.opts.change_mode;
		if (!adapter || st.cr) return;
		const session = { token: new_token(st.name), doctype: st.doctype, name: st.name };
		st.cr = session;
		Promise.resolve()
			.then(() => adapter.enter(session))
			.then(() => {
				if (st.cr === session) show_mode(st);
			})
			.catch((e) => {
				if (st.cr === session) st.cr = null;
				if (e instanceof Error) console.error(e);
				else if (e && e.message) say(__("Change Request"), esc(e.message), "red");
			});
	}

	function show_mode(st) {
		const adapter = st.opts.change_mode;
		const note = typeof adapter.note === "function" ? adapter.note() : "";
		$(st.target.wrapper).addClass("ocr-cr-on");
		if (st.$mode) st.$mode.remove();
		st.$mode = $(`<div class="ocr-cr-bar">
			<div class="ocr-cr-text">
				<div class="ocr-cr-title">${__("Change Request mode")}</div>
				<div>${esc(__("Only the highlighted fields can be changed. The {0} stays as it is until Accounts approves the request.", [__(st.doctype)]))}
					${note ? esc(note) : ""}</div>
			</div>
			<div class="ocr-cr-actions">
				<button type="button" class="btn btn-sm btn-default ocr-cr-btn alp-keep" data-cr="cancel">${__("Cancel")}</button>
				<button type="button" class="btn btn-sm btn-primary ocr-cr-btn alp-keep" data-cr="preview">${__("Preview Changes")}</button>
			</div>
		</div>`).prependTo($parent(st));
		st.$mode.on("click", "[data-cr]", (e) => {
			e.preventDefault();
			if ($(e.currentTarget).attr("data-cr") === "cancel") cancel_mode(st);
			else preview_mode(st);
		});
		const $first = $parent(st).find(".ocr-cr-in").first();
		if ($first.length) $first.trigger("focus");
	}

	function end_mode(st, discard) {
		const adapter = st.opts && st.opts.change_mode;
		const was = !!st.cr;
		st.cr = null;
		if (st.$mode) st.$mode.remove();
		st.$mode = null;
		if (st.target && st.target.wrapper) $(st.target.wrapper).removeClass("ocr-cr-on");
		$parent(st).find(".ocr-cr-in").removeClass("ocr-cr-in ocr-cr-changed");
		if (discard && was) {
			if (adapter && typeof adapter.leave === "function") adapter.leave();
			else reload(st);
		}
	}

	function proposal(st) {
		const adapter = st.opts && st.opts.change_mode;
		const p = (adapter && adapter.collect()) || {};
		if (p.error) return p;
		const out = {};
		if (p.header && Object.keys(p.header).length) out.header = p.header;
		if ((p.items || []).length) out.items = p.items;
		if ((p.restore || []).length) out.restore = p.restore;
		return out;
	}
	const no_change = (p) => !p.header && !p.items && !p.restore;

	function cancel_mode(st) {
		let p = {};
		try {
			p = proposal(st);
		} catch (e) {
			console.error(e);
		}
		if (p.error || !no_change(p)) {
			frappe.confirm(esc(__("Discard the changes and leave Change Request mode?")), () => end_mode(st, true));
		} else {
			end_mode(st, true);
		}
	}

	function preview_mode(st) {
		const session = st.cr;
		if (!session || st.previewing) return;
		const p = proposal(st);
		if (p.error) return say(__("Change Request"), esc(p.error), "red");
		if (no_change(p)) {
			return say(
				__("Change Request"),
				esc(__("No changes have been identified. Kindly modify at least one permitted field before submitting the Change Request."))
			);
		}
		st.previewing = true;
		frappe.call({
			method: API + "preview_change",
			args: { doctype: st.doctype, name: st.name, proposed: JSON.stringify(p) },
			freeze: true,
			freeze_message: __("Calculating..."),
			callback: (r) => {
				if (r.exc || st.cr !== session) return;
				const m = r.message || {};
				if (!m.ok) return say(__("Change Request"), m.message || esc(__("The change could not be previewed.")), "red");
				new ReviewDialog(st, session, p, m);
			},
			always: () => {
				st.previewing = false;
			},
		});
	}

	/** The review step of a Change Request (spec 3.3, 4.8, 5.12, 6.10). */
	class ReviewDialog {
		constructor(st, session, payload, result) {
			this.st = st;
			this.session = session;
			this.payload = payload;
			this.result = result;
			this.doctype = st.doctype;
			this.name = st.name;
			this.make();
		}

		make() {
			const m = this.result;
			const need = !!m.fulfilment_required;
			const opts = m.fulfilment_options || [];
			this.d = new frappe.ui.Dialog({
				title: __("Review Change Request: {0} {1}", [__(this.doctype), this.name]),
				size: "extra-large",
				fields: [
					{ fieldtype: "HTML", fieldname: "alert_html" },
					{ fieldtype: "HTML", fieldname: "review_html" },
					{
						fieldtype: "Select",
						fieldname: "fulfilment_action",
						label: __("How do you want to handle the remaining quantity?"),
						options: [""].concat(opts),
						hidden: need ? 0 : 1,
						reqd: need ? 1 : 0,
						description: opts.includes("Partial")
							? __("Partial keeps the remaining quantity open for a later dispatch. Force Close closes it.")
							: __("Partial dispatch is not allowed for this order, so the remaining quantity is closed."),
					},
					{ fieldtype: "Small Text", fieldname: "reason", label: __("Reason"), reqd: 1, default: this.session.reason || "" },
					{
						fieldtype: "Small Text",
						fieldname: "remarks",
						label: __("Remarks for Accounts"),
						reqd: 1,
						default: this.session.remarks || "",
					},
				],
				primary_action_label: __("Send for Accounts Approval"),
				primary_action: (v) => this.send(v),
				secondary_action_label: __("Back"),
				secondary_action: () => this.d.hide(),
			});
			// what was typed is kept for the next preview of the same Change Request mode
			this.d.onhide = () => {
				if (this.done) return;
				this.session.reason = this.d.get_value("reason") || "";
				this.session.remarks = this.d.get_value("remarks") || "";
			};
			this.render_review(m);
			if (need && opts.length === 1) this.d.set_value("fulfilment_action", opts[0]);
			this.d.show();
		}

		render_review(m) {
			const details = m.details || [];
			const requested = details.filter((d) => !cint(d.calculated_field));
			const calculated = details.filter((d) => cint(d.calculated_field));
			let html = `<div class="ocr-dlg"><div class="ocr-title">${__("Requested changes")}</div>`;
			html += values_table(requested, this.doctype, this.name);
			if (calculated.length) {
				html += `<div class="ocr-title" style="margin-top:10px;">${__("Automatically calculated values")}</div>`;
				html += values_table(calculated, this.doctype, this.name);
			}
			if (m.fulfilment_required) {
				html += `<div class="alert alert-warning" style="margin-top:10px;">${__(
					"The proposed change leaves {0} unit(s) of the Sales Order unfulfilled. Select how the remaining quantity should be handled.",
					[flt(m.remaining)]
				)}</div>`;
			}
			html += "</div>";
			this.d.fields_dict.review_html.$wrapper.html(html);
			NS.protect_masked(this.d.fields_dict.review_html.$wrapper);
		}

		alert(html) {
			this.d.fields_dict.alert_html.$wrapper.html(html ? `<div class="alert alert-danger">${html}</div>` : "");
		}

		send(v) {
			this.alert("");
			const reason = String(v.reason || "").trim();
			const remarks = String(v.remarks || "").trim();
			if (!reason) return this.alert(esc(__("Reason is mandatory.")));
			if (!remarks) return this.alert(esc(__("Remarks for Accounts are mandatory.")));
			const need = this.result && this.result.fulfilment_required;
			const action = need ? v.fulfilment_action : null;
			if (need && !action) {
				return this.alert(esc(__("Kindly select how the remaining quantity should be handled before submitting the request.")));
			}
			if (this.sending || this.st.cr !== this.session) return;
			this.sending = true;
			this.d.disable_primary_action();
			frappe.call({
				method: API + "submit_change_request",
				args: {
					doctype: this.doctype,
					name: this.name,
					proposed: JSON.stringify(this.payload),
					reason,
					remarks,
					fulfilment_action: action,
					client_token: this.session.token,
				},
				freeze: true,
				freeze_message: __("Sending for Accounts Approval..."),
				callback: (r) => {
					if (r.exc || !r.message) return;
					this.done = true;
					this.d.hide();
					end_mode(this.st, false);
					sent(this.st, r.message, "Change");
				},
				always: () => {
					this.sending = false;
					if (!this.done) this.d.enable_primary_action();
				},
			});
		}
	}

	// ── inputs of the mode, shared by the pages ──────────────────────────────
	// An editable field carries class ocr-cr-in, data-f (the field), data-type (Data, Float,
	// Date), data-cur (the current value) and, on a row, data-row (the row name).
	function cr_value($i) {
		const type = $i.attr("data-type");
		const v = $i.val();
		if (type === "Float") return flt(v);
		if (type === "Date") return String(v || "").slice(0, 10);
		return String(v == null ? "" : v).trim();
	}
	const cr_changed = ($i) => !same(cr_value($i), $i.attr("data-cur"), $i.attr("data-type"));

	NS.cr_input = function (o) {
		const num = o.type === "Float";
		const cur = o.cur == null ? (num ? 0 : "") : num ? flt(o.cur) : String(o.cur);
		const type = num ? "number" : o.type === "Date" ? "date" : "text";
		return `<input type="${type}"${num ? ' step="any" min="0"' : ""} class="form-control input-xs ocr-cr-in"
			data-f="${esc(o.f)}" data-type="${esc(o.type || "Data")}"${o.row ? ` data-row="${esc(o.row)}"` : ""}
			data-cur="${esc(cur)}" value="${esc(cur)}" style="min-width:${cint(o.width) || 80}px;">`;
	};

	NS.cr_select = function (o) {
		const cur = o.cur == null ? "" : String(o.cur);
		const opts = (o.options || [])
			.map((x) => `<option value="${esc(x.value)}"${String(x.value) === cur ? " selected" : ""}>${esc(x.label)}</option>`)
			.join("");
		return `<select class="form-control input-xs ocr-cr-in" data-f="${esc(o.f)}" data-type="Data"
			data-cur="${esc(cur)}" style="min-width:${cint(o.width) || 200}px;">${opts}</select>`;
	};

	/** An existing input of the page becomes an editable field of the mode. */
	NS.cr_edit = function ($el, o) {
		$el = $($el);
		if (!$el.length) return $el;
		$el.prop("readonly", false)
			.prop("disabled", false)
			.removeAttr("tabindex")
			.removeAttr("title")
			.addClass("ocr-cr-in")
			.attr({ "data-f": o.f, "data-type": o.type || "Data", "data-cur": o.cur == null ? "" : String(o.cur) });
		if (o.row) $el.attr("data-row", o.row);
		return $el;
	};

	/** The changed fields under $root: {header: {field: value}, rows: {row: {field: value}}}. */
	NS.cr_collect = function ($root) {
		const header = {};
		const rows = {};
		$($root)
			.find(".ocr-cr-in[data-f]")
			.each(function () {
				const $i = $(this);
				if ($i.prop("disabled") || !cr_changed($i)) return;
				const f = $i.attr("data-f");
				const row = $i.attr("data-row");
				if (row) (rows[row] = rows[row] || {})[f] = cr_value($i);
				else header[f] = cr_value($i);
			});
		return { header, rows };
	};

	/** The shipping addresses offered for a Sales Order (the existing address choices). */
	NS.shipping_options = function (doc) {
		if (!doc || !doc.customer) return Promise.resolve([]);
		return frappe
			.xcall("alpinos.sales_order_offline_buyer.get_customer_addresses_for_display", {
				customer: doc.customer,
				site_name: "",
			})
			.then((list) => {
				list = list || [];
				const ship = list.filter((a) => cint(a.is_shipping));
				return (ship.length ? ship : list).map((a) => ({ value: a.name, label: a.display || a.value || a.name }));
			})
			.catch(() => []);
	};

	$(document).on("input change", ".ocr-cr-in", function () {
		$(this).toggleClass("ocr-cr-changed", cr_changed($(this)));
	});

	// ── document downloads under a request (spec 9.4) ─────────────────────────
	const DL_TEXT = () =>
		__("Document downloads are temporarily restricted because a Change or Cancellation Request is pending or awaiting execution against this order.");

	/** The server's download restriction of a document ("" when downloads are allowed). */
	NS.download_message = (ctx) => (ctx && ctx.downloads_blocked ? ctx.download_message || esc(DL_TEXT()) : "");

	/** Disables (html given) or enables again buttons and menu links that download a document. */
	NS.set_download_block = function (els, html) {
		add_style();
		(els || []).forEach((el) => {
			$(el).each(function () {
				const $el = $(this);
				if (html) {
					if (!$el.hasClass("ocr-dl-off")) $el.attr("data-ocr-title", $el.attr("title") || "");
					$el.addClass("ocr-dl-off").attr({ "data-ocr-msg": html, title: plain(html), "aria-disabled": "true" });
				} else if ($el.hasClass("ocr-dl-off")) {
					const was = $el.attr("data-ocr-title");
					$el.removeClass("ocr-dl-off").removeAttr("data-ocr-msg aria-disabled data-ocr-title");
					if (was) $el.attr("title", was);
					else $el.removeAttr("title");
				}
			});
		});
	};

	/** Menu links of a page by label (also the small-screen copies of grouped buttons, "Group > Label"). */
	NS.menu_links = function (page, labels) {
		const want = (labels || []).map((l) => String(l).trim());
		return $(page && page.menu)
			.find(".menu-item-label")
			.filter(function () {
				return want.includes($(this).text().trim());
			})
			.closest("a");
	};

	// a disabled download says why instead of acting (capture phase: before any handler of the page)
	document.addEventListener(
		"click",
		(e) => {
			const el = e.target && e.target.closest ? e.target.closest(".ocr-dl-off") : null;
			if (!el) return;
			e.preventDefault();
			e.stopImmediatePropagation();
			say(__("Download Restricted"), el.getAttribute("data-ocr-msg") || esc(DL_TEXT()));
		},
		true
	);

	function apply_downloads(st) {
		const html = NS.download_message(st.ctx);
		if (st.is_frm) return frm_downloads(st, html);
		const fn = st.opts && st.opts.download_buttons;
		if (typeof fn === "function") NS.set_download_block(fn() || [], html);
	}

	/** A desk form: its Print (menu, sidebar icon, Ctrl+P) while downloads are restricted. */
	function frm_downloads(st, html) {
		const frm = st.target;
		if (!frm.__ocr_print) {
			frm.__ocr_print = true;
			const original = frm.print_doc;
			frm.print_doc = function () {
				const s = frm.__ocr;
				const msg = s && s.ctx && s.name === (frm.doc && frm.doc.name) ? NS.download_message(s.ctx) : "";
				if (msg) return say(__("Download Restricted"), msg);
				return original.apply(frm, arguments);
			};
		}
		const $els = $(frm.page && frm.page.wrapper)
			.find(".form-print .btn")
			.add(NS.menu_links(frm.page, [__("Print")]));
		NS.set_download_block([$els], html);
	}

	// List pages: rows the server marks with downloads_blocked are noted on their checkbox; a
	// bulk download of only such rows is disabled. A mixed selection still goes to the server,
	// which leaves the restricted records out and names them.
	NS.note_download_rows = function ($root, rows, selector) {
		add_style();
		const blocked = new Set((rows || []).filter((r) => r && r.downloads_blocked).map((r) => String(r.name)));
		$($root)
			.find(selector)
			.each(function () {
				const on = blocked.has(String($(this).attr("data-name")));
				$(this).attr("data-ocr-dl", on ? "1" : null).attr("title", on ? DL_TEXT() : null);
			});
	};

	NS.sync_bulk_downloads = function ($checked, buttons) {
		const $c = $($checked);
		const all = $c.length > 0 && $c.filter('[data-ocr-dl="1"]').length === $c.length;
		NS.set_download_block((buttons || []).filter(Boolean), all ? esc(DL_TEXT()) : "");
	};

	class CancelDialog {
		constructor(st, info) {
			this.st = st;
			this.doctype = st.doctype;
			this.name = st.name;
			this.options = info.options || [];
			this.question = info.question;
			this.token = new_token(this.name);
			this.make();
		}

		make() {
			const opts = this.options.map((o) => ({ value: o.key, label: __(o.label) }));
			this.d = new frappe.ui.Dialog({
				title: __("Cancellation Request: {0} {1}", [__(this.doctype), this.name]),
				size: "large",
				fields: [
					{ fieldtype: "HTML", fieldname: "alert_html" },
					{ fieldtype: "HTML", fieldname: "question_html" },
					{
						fieldtype: "Select",
						fieldname: "scope",
						label: __("Cancellation Scope"),
						options: opts,
						default: opts.length ? opts[0].value : "",
						reqd: 1,
						onchange: () => this.show_scope(),
					},
					{ fieldtype: "HTML", fieldname: "docs_html" },
					{ fieldtype: "Small Text", fieldname: "reason", label: __("Reason"), reqd: 1 },
					{ fieldtype: "Small Text", fieldname: "remarks", label: __("Remarks for Accounts"), reqd: 1 },
				],
				primary_action_label: __("Send for Accounts Approval"),
				primary_action: (v) => this.send(v),
			});
			if (this.question) {
				this.d.fields_dict.question_html.$wrapper.html(`<div class="alert alert-info">${esc(this.question)}</div>`);
			}
			this.show_scope();
			this.d.show();
		}

		option() {
			const key = this.d.get_value("scope");
			return this.options.find((o) => o.key === key) || this.options[0];
		}

		show_scope() {
			const o = this.option();
			if (!o) return;
			const docs = o.documents || [];
			const rows = docs
				.map((d) => `<tr><td>${esc(__(d.document_type))}</td><td>${doc_link(d.document_type, d.document_id)}</td><td>${esc(d.status || "")}</td></tr>`)
				.join("");
			const seq = docs.map((d) => esc(d.document_id)).join(", ");
			this.d.fields_dict.docs_html.$wrapper.html(`<div class="ocr-dlg">
				<div class="ocr-title">${__("Documents included in this request")}</div>
				<table class="ocr-table"><thead><tr><th>${__("Linked Document")}</th><th>${__("Document ID")}</th><th>${__("Current Status")}</th></tr></thead>
				<tbody>${rows}</tbody></table>
				<div class="text-muted small">${__("After Accounts approval they are cancelled in this order: {0}. Nothing is cancelled before that.", [seq])}</div>
				${o.confirm ? `<div class="alert alert-warning" style="margin-top:8px;">${esc(o.confirm)}</div>` : ""}
			</div>`);
		}

		alert(html) {
			this.d.fields_dict.alert_html.$wrapper.html(html ? `<div class="alert alert-danger">${html}</div>` : "");
		}

		send(v) {
			this.alert("");
			const o = this.option();
			const reason = String(v.reason || "").trim();
			const remarks = String(v.remarks || "").trim();
			if (!o) return this.alert(esc(__("Select a valid cancellation scope.")));
			if (!reason) return this.alert(esc(__("Reason is mandatory.")));
			if (!remarks) return this.alert(esc(__("Remarks for Accounts are mandatory.")));
			const go = () => this.submit(o.key, reason, remarks);
			// spec 7.6.2: a Delivery Note exists against this Pick List, both are cancelled
			if (o.confirm) frappe.confirm(esc(o.confirm), go);
			else go();
		}

		submit(scope, reason, remarks) {
			if (this.sending) return;
			this.sending = true;
			this.d.disable_primary_action();
			frappe.call({
				method: API + "submit_cancellation_request",
				args: { doctype: this.doctype, name: this.name, scope, reason, remarks, client_token: this.token },
				freeze: true,
				freeze_message: __("Sending for Accounts Approval..."),
				callback: (r) => {
					if (r.exc || !r.message) return;
					this.done = true;
					this.d.hide();
					sent(this.st, r.message, "Cancellation");
				},
				always: () => {
					this.sending = false;
					if (!this.done) this.d.enable_primary_action();
				},
			});
		}
	}

	// ── logs (spec 14.2-14.9) ─────────────────────────────────────────────────
	function html_dialog(title, html) {
		const d = new frappe.ui.Dialog({ title, size: "extra-large", fields: [{ fieldtype: "HTML", fieldname: "body" }] });
		d.fields_dict.body.$wrapper.html(`<div class="ocr-dlg">${html}</div>`);
		NS.protect_masked(d.fields_dict.body.$wrapper);
		d.show();
		return d;
	}

	NS.change_logs = function (doctype, name) {
		add_style();
		frappe
			.xcall(LOGS + "get_change_logs", { doctype, name })
			.then((groups) => {
				groups = groups || [];
				const html = groups.length
					? groups.map((g) => change_log_group(g, doctype, name)).join("")
					: `<div class="text-muted">${__("No change has been applied to this {0} through a Change Request yet.", [__(doctype)])}</div>`;
				html_dialog(__("Change Logs: {0}", [name]), html);
			})
			.catch(() => null);
	};

	function change_log_group(g, doctype, name) {
		const origin = g.originating_document && !(g.requested_from === doctype && g.originating_document === name)
			? `${esc(__(g.requested_from))} ${doc_link(g.requested_from, g.originating_document)}`
			: `${esc(__(g.requested_from))} ${esc(g.originating_document || "")}`;
		const meta = [
			[__("Request ID"), request_link(g.request)],
			[__("Requested From"), origin],
			[__("Requested By"), esc(who(g.requested_by))],
			[__("Requested At"), esc(when(g.requested_at))],
			[__("Approved By"), esc(who(g.approved_by))],
			[__("Approved At"), esc(when(g.approved_at))],
			[__("Changed By"), esc(who(g.changed_by))],
			[__("Changed At"), esc(when(g.changed_at))],
		]
			.map(([k, v]) => `<span>${k}: <b>${v || "-"}</b></span>`)
			.join("");
		const with_product = (g.rows || []).some((r) => r.sku || r.product_category);
		const rows = (g.rows || [])
			.map((r) => `<tr>
				<td>${esc(r.field_label || r.field_name)}</td>
				${with_product ? `<td>${esc(r.product_category || "")}</td><td>${esc(r.sku || "")}</td>` : ""}
				<td class="ocr-prev">${show_value(r.previous_value)}</td>
				<td>${show_value(r.new_value)}</td>
				<td class="ocr-tag">${esc(__(CHANGE_TYPE[r.change_type] || r.change_type || ""))}</td>
			</tr>`)
			.join("");
		return `<div class="ocr-log-group"><div class="ocr-log-meta">${meta}</div>
			<table class="ocr-table"><thead><tr><th>${__("Field / Product")}</th>
				${with_product ? `<th>${__("Product Category")}</th><th>${__("SKU")}</th>` : ""}
				<th>${__("Previous Value")}</th><th>${__("New Value")}</th><th>${__("Change Type")}</th>
			</tr></thead><tbody>${rows}</tbody></table></div>`;
	}

	NS.activity_logs = function (doctype, name) {
		add_style();
		frappe
			.xcall(LOGS + "get_activity_logs", { doctype, name })
			.then((rows) => {
				rows = rows || [];
				const html = rows.length
					? `<div class="ocr-scroll"><table class="ocr-table"><thead><tr>
						<th>${__("Date and Time")}</th><th>${__("Activity")}</th><th>${__("Performed By")}</th>
						<th>${__("Request ID")}</th><th>${__("Document")}</th><th>${__("Details")}</th>
					</tr></thead><tbody>${rows.map(activity_row).join("")}</tbody></table></div>`
					: `<div class="text-muted">${__("No request activity has been recorded for this {0}.", [__(doctype)])}</div>`;
				html_dialog(__("Activity Logs: {0}", [name]), html);
			})
			.catch(() => null);
	};

	function activity_row(r) {
		const doc = r.reference_doctype && r.reference_name
			? `${esc(__(r.reference_doctype))} ${doc_link(r.reference_doctype, r.reference_name)}`
			: esc(r.fulfilment_reference || "");
		return `<tr>
			<td style="white-space:nowrap;">${esc(when(r.performed_at))}</td>
			<td>${esc(r.activity)}</td>
			<td>${esc(who(r.performed_by))}</td>
			<td>${request_link(r.request)}</td>
			<td>${doc}</td>
			<td>${show_value(r.details)}</td>
		</tr>`;
	}
	NS.activity_row = activity_row;
	NS.when = when;
	NS.who = who;

	// ── Pending Cancellation views (spec 7.11) ───────────────────────────────
	NS.can_view_pending = function (module) {
		return module === PL ? has_role(WAREHOUSE_ROLES) : has_role(SALES_ROLES.concat(ECOM_ROLES));
	};

	let pending_dialog = null;
	NS.open_pending_cancellations = function (module) {
		add_style();
		if (pending_dialog && pending_dialog.is_visible) return;
		const title = module === PL ? __("Pending Cancellation: Pick List") : __("Pending Cancellation: Sales Order");
		const intro = module === PL
			? __("Accounts-approved cancellations awaiting Warehouse action for Pick Lists or Delivery Notes.")
			: __("Accounts-approved cancellations awaiting Sales Order cancellation.");
		const d = (pending_dialog = new frappe.ui.Dialog({
			title,
			size: "extra-large",
			fields: [{ fieldtype: "HTML", fieldname: "body" }],
			primary_action_label: __("Refresh"),
			primary_action: () => load(),
		}));
		const load = () => {
			d.fields_dict.body.$wrapper.html(`<div class="text-muted">${__("Loading...")}</div>`);
			frappe
				.xcall("alpinos.order_requests.cancellation.pending_cancellations", { module })
				.then((rows) => {
					rows = rows || [];
					const body = rows.length
						? `<div class="ocr-scroll" style="max-height:70vh;"><table class="ocr-table"><thead><tr>
							<th>${__("Request ID")}</th><th>${__("Sales Order ID")}</th><th>${__("Pick List ID")}</th>
							<th>${__("Delivery Note ID")}</th><th>${__("Customer")}</th><th>${__("Dispatch Date")}</th>
							<th>${__("Cancellation Scope")}</th><th>${__("Reason")}</th><th>${__("Remarks")}</th>
							<th>${__("Requested By")}</th><th>${__("Approved By")}</th><th>${__("Approved At")}</th>
							<th>${__("Request Status")}</th><th>${__("Action")}</th>
						</tr></thead><tbody>${rows.map(pending_row).join("")}</tbody></table></div>`
						: `<div class="text-muted">${__("Nothing is awaiting cancellation.")}</div>`;
					d.fields_dict.body.$wrapper.html(`<div class="ocr-dlg"><div class="text-muted small" style="margin-bottom:8px;">${esc(intro)}</div>${body}</div>`);
				})
				.catch(() => d.fields_dict.body.$wrapper.html(""));
		};
		d.show();
		load();
	};

	function pending_row(r) {
		const docs = r.documents || [];
		const of_type = (dt) => {
			const ids = docs.filter((x) => x.document_type === dt).map((x) => x.document_id);
			const own = dt === PL ? r.pick_list : dt === DN ? r.delivery_note : null;
			if (own && !ids.includes(own)) ids.unshift(own);
			return ids.map((id) => doc_link(dt, id)).join("<br>");
		};
		const scope = docs
			.slice()
			.sort((a, b) => cint(a.sequence) - cint(b.sequence))
			.map((x) => `<div>${cint(x.sequence)}. ${esc(__(x.document_type))} ${doc_link(x.document_type, x.document_id)}
				${pill(x.execution_status, STEP_COLOR)}${x.failure_reason ? `<div class="ocr-fail">${esc(x.failure_reason)}</div>` : ""}</div>`)
			.join("");
		const action = (r.next || [])
			.map((x) => `<a class="btn btn-xs btn-default" style="margin:0 4px 4px 0;" href="${doc_url(x.document_type, x.document_id)}" target="_blank" rel="noopener">${esc(__("Open {0}", [x.document_id]))}</a>`)
			.join("");
		const failure = r.execution_failure_reason
			? `<div class="ocr-fail">${esc(r.execution_failure_reason)}${r.failed_document ? ` (${esc(r.failed_document)})` : ""}</div>`
			: "";
		return `<tr>
			<td style="white-space:nowrap;">${request_link(r.name)}</td>
			<td>${doc_link(SO, r.sales_order)}</td>
			<td>${of_type(PL)}</td>
			<td>${of_type(DN)}</td>
			<td>${esc(r.customer_name || r.customer || "")}</td>
			<td style="white-space:nowrap;">${esc(when(r.dispatch_date))}</td>
			<td style="min-width:220px;">${r.cancellation_scope ? `<div class="ocr-tag">${esc(__(r.cancellation_scope))}</div>` : ""}${scope}</td>
			<td>${esc(r.reason || "")}</td>
			<td>${esc(r.remarks || "")}</td>
			<td>${esc(who(r.requested_by))}</td>
			<td>${esc(who(r.approved_by))}</td>
			<td style="white-space:nowrap;">${esc(when(r.approved_at))}</td>
			<td>${pill(r.request_status)}${failure}</td>
			<td>${action}</td>
		</tr>`;
	}

	// The Raven message links to /app/pick-list?pending_cancellation=1; the desk list redirects
	// to the Pick List page, so the option is noted on the way and the page opens the view.
	let pending_flag = 0;
	function note_pending_route() {
		const ro = frappe.route_options;
		if ((ro && ro.pending_cancellation) || /[?&]pending_cancellation=/.test(window.location.search || "")) {
			pending_flag = Date.now();
		}
	}
	note_pending_route();

	NS.consume_pending_route = function (module) {
		note_pending_route();
		if (frappe.route_options) delete frappe.route_options.pending_cancellation;
		if (/[?&]pending_cancellation=/.test(window.location.search || "")) {
			try {
				const u = new URL(window.location.href);
				u.searchParams.delete("pending_cancellation");
				window.history.replaceState(window.history.state, "", u.pathname + u.search + u.hash);
			} catch (e) {
				// keep the URL
			}
		}
		if (!pending_flag || Date.now() - pending_flag > 60000) return false;
		pending_flag = 0;
		if (!NS.can_view_pending(module)) return false;
		setTimeout(() => NS.open_pending_cancellations(module), 300);
		return true;
	};

	function attach_router() {
		if (attach_router.done || !frappe.router || typeof frappe.router.on !== "function") return;
		attach_router.done = true;
		frappe.router.on("change", note_pending_route);
	}
	$(document).on("app_ready", attach_router);
	setTimeout(attach_router, 1000);

	// ── desk forms ────────────────────────────────────────────────────────────
	NS.form_refresh = function (frm) {
		if (!frm || !frm.doc) return;
		if (frm.is_new()) return NS.clear(frm);
		NS.protect_masked($(frm.wrapper));
		const info = frm.doc.__onload && frm.doc.__onload.order_request;
		if (!info) return NS.clear(frm);
		NS.mount(frm, frm.doctype, frm.doc.name, { reload: () => frm.reload_doc() });
		// the form's own onload says the stage at once; the full context replaces it when loaded
		const st = host_of(frm);
		if (!st.ctx && !st.$banner && info.stage && info.stage !== EXISTING) {
			const html = info.stage === LOCKED
				? `<div class="alert alert-warning">${esc(lock_message())}</div>`
				: `<div class="alert alert-danger">${info.message || ""}</div>`;
			st.$banner = $(`<div class="ocr-banner">${html}</div>`).prependTo($parent(st));
		}
	};

	[SO, PL, DN].forEach((dt) => {
		frappe.ui.form.on(dt, {
			refresh(frm) {
				NS.form_refresh(frm);
			},
		});
	});
})();
