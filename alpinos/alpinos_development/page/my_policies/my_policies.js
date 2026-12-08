// Policies (Employee Policy Management 12), route /app/my-policies (a Workspace named "Policies"
// already owns /app/policies on the sites): every active, published, visible policy that applies
// to the signed-in employee, with one combined status, summary cards that filter the list, and
// a link to each policy's details page. Server: alpinos.policy_management.api.get_my_policies,
// which works out the employee from the session and checks applicability itself (16).

frappe.pages['my-policies'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __('Policies'), single_column: true });
	frappe.require('/assets/alpinos/css/policy_pages.css');
	wrapper.policies = new EmployeePolicies(page);
};

frappe.pages['my-policies'].on_page_show = function (wrapper) {
	const p = wrapper.policies;
	if (!p) return;
	const opts = frappe.route_options || {};
	frappe.route_options = null;
	p.load(opts.show || null);
};

class EmployeePolicies {
	constructor(page) {
		this.page = page;
		this.rows = [];
		this.card = 'total';
		this.$w = $(`<div class="pol">
			<div class="pol-cards"></div>
			<div class="pol-filters">
				<input type="search" class="pol-search" placeholder="${__('Search policy name')}">
				<select class="pol-f-cat"><option value="">${__('All categories')}</option></select>
				<select class="pol-f-status">
					<option value="">${__('All statuses')}</option>
					${['Overdue', 'Pending', 'Updated', 'Unread', 'Acknowledged', 'Read']
						.map((s) => `<option value="${s}">${__(s)}</option>`).join('')}
				</select>
				<select class="pol-f-mand">
					<option value="">${__('Mandatory: All')}</option>
					<option value="1">${__('Mandatory: Yes')}</option>
					<option value="0">${__('Mandatory: No')}</option>
				</select>
				<label>${__('Effective')}</label>
				<input type="date" class="pol-date pol-f-from" title="${__('Effective from')}">
				<input type="date" class="pol-date pol-f-to" title="${__('Effective to')}">
				<button class="pol-clear">${__('Clear')}</button>
			</div>
			<div class="pol-count"></div>
			<div class="pol-table-wrap">
				<table class="pol-table">
					<thead><tr>
						<th>${__('Policy Name')}</th><th>${__('Policy Category')}</th><th>${__('Effective From')}</th>
						<th>${__('Version')}</th><th>${__('Mandatory')}</th><th>${__('Status')}</th>
						<th>${__('Due Date')}</th><th>${__('Acknowledged On')}</th>
					</tr></thead>
					<tbody></tbody>
				</table>
			</div>
		</div>`).appendTo(page.main);
		this.bind();
	}

	bind() {
		const redraw = () => this.render();
		this.$w.on('input', '.pol-search', redraw);
		this.$w.on('change', 'select, input[type=date]', redraw);
		this.$w.on('click', '.pol-clear', () => {
			this.$w.find('.pol-filters input, .pol-filters select').val('');
			this.card = 'total';
			this.render();
		});
		this.$w.on('click', '.pol-card', (e) => {
			const key = $(e.currentTarget).data('card');
			this.card = this.card === key ? 'total' : key;
			this.render();
		});
		this.$w.on('click', 'tbody tr[data-policy]', (e) => {
			if ($(e.target).closest('a').length) return;
			frappe.set_route('policy-details', $(e.currentTarget).attr('data-policy'));
		});
	}

	load(show) {
		frappe.call({
			method: 'alpinos.policy_management.api.get_my_policies',
			callback: (r) => {
				const d = r.message || {};
				this.employee = d.employee;
				this.rows = d.rows || [];
				this.cards = d.cards || {};
				if (d.color) this.$w[0].style.setProperty('--pol-brand', d.color);
				const $cat = this.$w.find('.pol-f-cat');
				const keep = $cat.val();
				$cat.find('option:not(:first)').remove();
				(d.categories || []).forEach((c) => $cat.append($('<option>').val(c).text(c)));
				$cat.val(keep);
				if (show) this.card = show === 'overdue' ? 'overdue' : 'pending';
				this.render();
			},
		});
	}

	matches_card(v, card) {
		if (card === 'acknowledged') return v.mandatory && v.status === 'Acknowledged';
		if (card === 'pending') return v.mandatory && ['Pending', 'Overdue', 'Updated'].includes(v.status);
		if (card === 'overdue') return v.status === 'Overdue';
		return true;
	}

	render_cards() {
		const c = this.cards || {};
		const cards = [
			['total', '', __('Total Policies'), c.total],
			['acknowledged', 'ack', __('Acknowledged Policies'), c.acknowledged],
			['pending', 'pend', __('Pending Acknowledgements'), c.pending],
			['overdue', 'over', __('Overdue Acknowledgements'), c.overdue],
		];
		this.$w.find('.pol-cards').html(cards.map(([key, cls, label, value]) => `
			<button class="pol-card ${cls} ${this.card === key && key !== 'total' ? 'on' : ''}" data-card="${key}">
				<div class="t">${label}</div><div class="v num">${cint(value)}</div>
			</button>`).join(''));
	}

	render() {
		this.render_cards();
		const esc = frappe.utils.escape_html;
		const q = (this.$w.find('.pol-search').val() || '').toLowerCase().trim();
		const cat = this.$w.find('.pol-f-cat').val();
		const status = this.$w.find('.pol-f-status').val();
		const mand = this.$w.find('.pol-f-mand').val();
		const from = this.$w.find('.pol-f-from').val();
		const to = this.$w.find('.pol-f-to').val();
		const rows = this.rows.filter((v) => {
			if (!this.matches_card(v, this.card)) return false;
			if (q && !(v.policy_name || '').toLowerCase().includes(q)) return false;
			if (cat && v.policy_category !== cat) return false;
			if (status && v.status !== status) return false;
			if (mand !== '' && String(v.mandatory) !== mand) return false;
			if (from && (v.effective_from || '') < from) return false;
			if (to && (v.effective_from || '') > to) return false;
			return true;
		});
		const $b = this.$w.find('tbody').empty();
		if (!this.employee) {
			$b.append(`<tr><td colspan="8" class="pol-empty">${__('Your user is not linked to an active employee, so no policies can be shown.')}</td></tr>`);
		} else if (!rows.length) {
			$b.append(`<tr><td colspan="8" class="pol-empty">${this.rows.length ? __('No policies match the filters.') : __('No policies apply to you yet.')}</td></tr>`);
		}
		rows.forEach((v) => {
			const href = `/app/policy-details/${encodeURIComponent(v.policy)}`;
			let due = '';
			if (v.mandatory && v.due_date) {
				due = `<div class="num">${esc(frappe.datetime.str_to_user(v.due_date))}</div>`;
				if (v.status === 'Overdue') {
					due += `<div class="pol-sub red">${__('Deadline passed')}</div>`;
				} else if (v.remaining_working_days != null) {
					const n = cint(v.remaining_working_days);
					due += `<div class="pol-sub ${n <= 1 ? 'orange' : ''}">${n === 1 ? __('1 working day left') : __('{0} working days left', [n])}</div>`;
				}
			}
			const ack = v.acknowledged_on ? esc(frappe.datetime.str_to_user(v.acknowledged_on)) : '';
			$(`<tr data-policy="${esc(v.policy)}" class="${v.status === 'Overdue' ? 'overdue' : ''}">
				<td class="pol-name-cell"><a class="pol-link" href="${href}">${esc(v.policy_name)}</a></td>
				<td data-k="${__('Category')}">${esc(v.policy_category || '')}</td>
				<td data-k="${__('Effective From')}" class="num">${esc(frappe.datetime.str_to_user(v.effective_from))}</td>
				<td data-k="${__('Version')}" class="num">${esc(v.version || '')}</td>
				<td data-k="${__('Mandatory')}">${v.mandatory ? `<span class="pol-tag mand">${__('Yes')}</span>` : `<span class="pol-muted">${__('No')}</span>`}</td>
				<td data-k="${__('Status')}"><span class="pol-pill ${v.color}">${__(v.status)}</span></td>
				<td data-k="${__('Due Date')}">${due ? `<div>${due}</div>` : '<span class="pol-muted">-</span>'}</td>
				<td data-k="${__('Acknowledged On')}" class="num">${ack || '<span class="pol-muted">-</span>'}</td>
			</tr>`).appendTo($b);
		});
		// on a phone, empty labelled cells only add noise
		$b.find('td[data-k]').each(function () {
			if ($(this).text().trim() === '-') $(this).addClass('pol-blank');
		});
		this.$w.find('.pol-count').text(this.employee
			? __('Showing {0} of {1} policies', [rows.length, this.rows.length]) : '');
	}
}
