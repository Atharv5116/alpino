// Policy Details (Employee Policy Management 13): one policy for the signed-in employee, its
// attachments in an embedded viewer (pdf.js, vendored under alpinos/public/js/lib/pdfjs), and the
// acknowledgement statement with Mark as Read. Route: /app/policy-details/<Company Policy>.
// Server: alpinos.policy_management.api.get_policy / attachment / mark_attachment_opened /
// mark_as_read, each checking on the server that the policy applies to this employee (16).

const POL_API = 'alpinos.policy_management.api.';
const PDFJS_BASE = '/assets/alpinos/js/lib/pdfjs/';
const PDFJS_V = '4.10.38';
const POL_ZOOMS = [0.5, 0.67, 0.8, 1, 1.25, 1.5, 2, 2.5, 3];
let pol_pdfjs = null;

function pol_load_pdfjs() {
	if (!pol_pdfjs) {
		pol_pdfjs = import(`${PDFJS_BASE}pdf.min.js?v=${PDFJS_V}`).then((m) => {
			m.GlobalWorkerOptions.workerSrc = `${PDFJS_BASE}pdf.worker.min.js?v=${PDFJS_V}`;
			return m;
		});
		pol_pdfjs.catch(() => { pol_pdfjs = null; });
	}
	return pol_pdfjs;
}

frappe.pages['policy-details'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __('Policy Details'), single_column: true });
	frappe.require('/assets/alpinos/css/policy_pages.css');
	wrapper.policy_details = new PolicyDetails(page);
};

frappe.pages['policy-details'].on_page_show = function (wrapper) {
	const route = frappe.get_route() || [];
	const policy = route[1] ? decodeURIComponent(route[1]) : null;
	if (!policy) {
		frappe.set_route('my-policies');
		return;
	}
	wrapper.policy_details.load(policy);
};

class PolicyDetails {
	constructor(page) {
		this.page = page;
		this.$w = $('<div class="pol"></div>').appendTo(page.main);
		this.page.set_secondary_action(__('All Policies'), () => frappe.set_route('my-policies'));
		this.bind();
		document.addEventListener('fullscreenchange', () => {
			this.full_label(!!document.fullscreenElement);
			if (this.fit && this.pdf) this.layout();
		});
		// the expanded fallback closes with Esc and when the user leaves the page
		document.addEventListener('keydown', (e) => {
			if (e.key === 'Escape' && this.maxed()) this.set_max(false);
		});
		if (frappe.router && frappe.router.on) frappe.router.on('change', () => this.maxed() && this.set_max(false));
	}

	// ---------------------------------------------------------------- data
	load(policy) {
		if (this.policy !== policy) this.close_viewer();
		this.policy = policy;
		frappe.call({
			method: POL_API + 'get_policy',
			args: { policy },
			callback: (r) => {
				this.d = r.message;
				this.render();
			},
			error: () => {
				this.d = null;
				this.$w.html(`<button class="pol-back">&#8249; ${__('All Policies')}</button>
					<div class="pol-box pol-empty">${__('This policy is not available to you.')}</div>`);
			},
		});
	}

	url(att, download) {
		const q = `policy=${encodeURIComponent(this.policy)}&row=${encodeURIComponent(att.id)}`;
		return `/api/method/${POL_API}attachment?${q}${download ? '&download=1' : ''}`;
	}

	mark_opened(att) {
		if (att.opened) return;
		frappe.call({
			method: POL_API + 'mark_attachment_opened',
			args: { policy: this.policy, row: att.id },
			callback: () => {
				att.opened = true;
				this.render_files();
				this.render_ack();
			},
		});
	}

	// ---------------------------------------------------------------- page
	render() {
		const d = this.d;
		const esc = frappe.utils.escape_html;
		const dt = (v) => (v ? esc(frappe.datetime.str_to_user(v)) : '');
		this.page.set_title(d.policy_name);
		if (d.color) this.$w[0].style.setProperty('--pol-brand', d.color);
		const facts = [
			[__('Policy Category'), esc(d.policy_category || '')],
			[__('Effective From'), dt(d.effective_from)],
			[__('Policy Version'), esc(d.version || '')],
			[d.updated ? __('Updated On') : __('Published On'), dt(d.published_on)],
			[__('Mandatory Acknowledgement'), d.mandatory ? __('Yes') : __('No')],
		];
		if (d.mandatory && d.due_on) facts.push([__('Acknowledgement Deadline'), dt(d.due_on)]);
		if (d.mandatory && !d.is_read && d.remaining_working_days != null) {
			facts.push([__('Remaining Working Days'), String(cint(d.remaining_working_days))]);
		}
		if (d.acknowledged_on) facts.push([__('Acknowledged On'), dt(d.acknowledged_on)]);
		this.$w.html(`
			<button class="pol-back">&#8249; ${__('All Policies')}</button>
			<div class="pol-head ${d.status === 'Overdue' ? 'overdue' : ''}">
				<h2>${esc(d.policy_name)}</h2>
				<div class="row1">
					<span class="pol-pill ${esc(this.status_colour())}">${__(d.status)}</span>
					${d.updated ? `<span class="pol-tag">${__('Updated Policy')}</span>` : ''}
					${d.mandatory ? `<span class="pol-tag mand">${__('Mandatory')}</span>` : ''}
				</div>
				<div class="pol-facts">${facts.map(([k, v]) => `<div><div class="k">${k}</div><div class="v num">${v || '-'}</div></div>`).join('')}</div>
			</div>
			${d.description ? `<div class="pol-box"><h4>${__('Policy Description')}</h4><div class="pol-desc ql-editor read-mode" style="padding:0"></div></div>` : ''}
			<div class="pol-box"><h4>${__('Attachments')}</h4><div class="pol-files"></div></div>
			<div class="pol-viewer">
				<div class="pol-vbar">
					<span class="nm"></span>
					<span class="grp pol-pdf-only">
						<button class="pol-btn pol-prev" title="${__('Previous page')}">&#8249;</button>
						<input class="pg num" type="text" inputmode="numeric" aria-label="${__('Page')}"><span class="pol-muted pol-of num"></span>
						<button class="pol-btn pol-next" title="${__('Next page')}">&#8250;</button>
					</span>
					<span class="grp pol-pdf-only">
						<button class="pol-btn pol-zout" title="${__('Zoom out')}">&minus;</button>
						<span class="zoom num"></span>
						<button class="pol-btn pol-zin" title="${__('Zoom in')}">+</button>
						<button class="pol-btn pol-fit" title="${__('Fit to width')}">${__('Fit')}</button>
					</span>
					<button class="pol-btn pol-full" title="${__('Full screen')}">&#x26F6; ${__('Full Screen')}</button>
					<a class="pol-btn pol-dl" title="${__('Download')}">&#x2193; ${__('Download')}</a>
				</div>
				<div class="pol-vbody"></div>
			</div>
			<div class="pol-ack"></div>
		`);
		if (d.description) this.$w.find('.pol-desc').html(d.description);
		this.render_files();
		this.render_ack();
		if (this.current) {
			const att = (d.attachments || []).find((a) => a.id === this.current.id);
			if (att) this.open(att, true);
		} else {
			const first = (d.attachments || []).find((a) => a.is_pdf) || (d.attachments || [])[0];
			if (first && this.previewable(first)) this.open(first);
		}
	}

	status_colour() {
		const map = { Acknowledged: 'green', Read: 'green', Pending: 'orange', Updated: 'blue', Overdue: 'red', Unread: 'gray' };
		return map[this.d.status] || 'gray';
	}

	previewable(att) {
		return att.is_pdf || /\.(png|jpe?g|gif|webp)$/i.test(att.file_name || '');
	}

	render_files() {
		const esc = frappe.utils.escape_html;
		const atts = this.d.attachments || [];
		const $f = this.$w.find('.pol-files').empty();
		if (!atts.length) $f.append(`<div class="pol-muted">${__('No attachments.')}</div>`);
		atts.forEach((a) => {
			const ext = ((a.file_name || '').split('.').pop() || '').slice(0, 4).toUpperCase();
			const on = this.current && this.current.id === a.id;
			$(`<div class="pol-file ${on ? 'on' : ''}" data-id="${esc(a.id)}">
				<span class="ic ${a.is_pdf ? '' : 'other'}">${esc(ext || 'FILE')}</span>
				<span class="nm" title="${esc(a.file_name)}">${esc(a.file_name)}</span>
				${a.opened ? `<span class="seen">&#10003; ${__('Opened')}</span>` : `<span class="notseen">${__('Not opened yet')}</span>`}
				${this.previewable(a) ? `<button class="pol-btn pol-view">${__('View')}</button>` : ''}
				<a class="pol-btn pol-dl-row" href="${this.url(a, true)}">${__('Download')}</a>
			</div>`).appendTo($f);
		});
	}

	render_ack() {
		const d = this.d;
		const esc = frappe.utils.escape_html;
		const $a = this.$w.find('.pol-ack');
		if (d.is_read) {
			const label = d.mandatory ? __('Acknowledged') : __('Read');
			const when = d.acknowledged_on ? ` ${__('on {0}', [esc(frappe.datetime.str_to_user(d.acknowledged_on))])}` : '';
			$a.addClass('done').html(`<div class="done-line">&#10003; ${label}${when}</div>
				<div class="hint">${__('You can still open and download the attachments of this policy at any time.')}</div>`);
			return;
		}
		$a.removeClass('done');
		const atts = d.attachments || [];
		const opened = atts.filter((x) => x.opened).length;
		const all_opened = opened === atts.length;
		const ticked = $a.find('input.pol-confirm').prop('checked') || false;
		$a.html(`
			<label class="chk"><input type="checkbox" class="pol-confirm" ${ticked ? 'checked' : ''}> <span>${esc(d.statement)}</span></label>
			<button class="pol-btn primary pol-mark">${__('Mark as Read')}</button>
			<div class="hint">${all_opened
				? (ticked ? '' : __('Tick the statement above to continue.'))
				: __('Open every attachment before marking this policy as read ({0} of {1} opened).', [opened, atts.length])}</div>`);
		$a.find('.pol-mark').prop('disabled', !(all_opened && ticked));
	}

	bind() {
		this.$w.on('click', '.pol-back', () => frappe.set_route('my-policies'));
		this.$w.on('click', '.pol-file', (e) => {
			if ($(e.target).closest('.pol-dl-row').length) return;
			const att = this.att($(e.currentTarget).attr('data-id'));
			if (att && this.previewable(att)) this.open(att);
		});
		this.$w.on('click', '.pol-dl-row', (e) => {
			const att = this.att($(e.currentTarget).closest('.pol-file').attr('data-id'));
			if (att) this.mark_opened(att);
		});
		this.$w.on('click', '.pol-dl', () => {
			if (this.current) this.mark_opened(this.att(this.current.id));
		});
		this.$w.on('change', '.pol-confirm', () => this.render_ack());
		this.$w.on('click', '.pol-mark', () => this.mark_as_read());
		this.$w.on('click', '.pol-prev', () => this.go(this.page_no - 1));
		this.$w.on('click', '.pol-next', () => this.go(this.page_no + 1));
		this.$w.on('change', 'input.pg', (e) => this.go(cint($(e.currentTarget).val())));
		this.$w.on('click', '.pol-zin', () => this.zoom(1));
		this.$w.on('click', '.pol-zout', () => this.zoom(-1));
		this.$w.on('click', '.pol-fit', () => { this.fit = true; this.layout(); });
		this.$w.on('click', '.pol-full', () => this.toggle_full());
	}

	// Full Screen: the browser's own full screen where it allows it; otherwise (iPhone Safari,
	// or a browser that refuses) the viewer is expanded over the whole window instead.
	toggle_full() {
		const el = this.$w.find('.pol-viewer')[0];
		if (document.fullscreenElement || document.webkitFullscreenElement) {
			(document.exitFullscreen || document.webkitExitFullscreen).call(document);
			return;
		}
		if (this.maxed()) {
			this.set_max(false);
			return;
		}
		const request = el.requestFullscreen || el.webkitRequestFullscreen;
		if (!request) {
			this.set_max(true);
			return;
		}
		try {
			const p = request.call(el);
			if (p && p.catch) p.catch(() => this.set_max(true));
		} catch (e) {
			this.set_max(true);
		}
	}

	maxed() {
		return this.$w.find('.pol-viewer').hasClass('pol-max');
	}

	set_max(on) {
		this.$w.find('.pol-viewer').toggleClass('pol-max', on);
		$('body').toggleClass('pol-noscroll', on);
		this.full_label(on);
		if (this.fit && this.pdf) this.layout();
	}

	full_label(on) {
		this.$w.find('.pol-full').html(on ? `&#x2715; ${__('Exit Full Screen')}` : `&#x26F6; ${__('Full Screen')}`);
	}

	att(id) {
		return (this.d.attachments || []).find((a) => a.id === id);
	}

	mark_as_read() {
		const $btn = this.$w.find('.pol-mark').prop('disabled', true);
		frappe.call({
			method: POL_API + 'mark_as_read',
			args: { policy: this.policy, version: this.d.policy_version, confirmed: 1 },
			freeze: true,
			callback: (r) => {
				const status = (r.message || {}).status;
				frappe.show_alert({ message: status === 'Acknowledged' ? __('Policy acknowledged') : __('Policy marked as read'), indicator: 'green' });
				this.load(this.policy);
			},
			error: () => {
				$btn.prop('disabled', false);
				this.load(this.policy);
			},
		});
	}

	// ---------------------------------------------------------------- viewer
	close_viewer() {
		if (this.observer) this.observer.disconnect();
		if (this.pdf) this.pdf.destroy();
		this.pdf = null;
		this.current = null;
	}

	open(att, keep_view) {
		const $v = this.$w.find('.pol-viewer').addClass('show');
		const esc = frappe.utils.escape_html;
		if (!keep_view || !this.current || this.current.id !== att.id || !this.pdf) {
			if (this.observer) this.observer.disconnect();
			if (this.pdf) this.pdf.destroy();
			this.pdf = null;
		}
		this.current = att;
		this.render_files();
		$v.find('.nm').text(att.file_name).attr('title', att.file_name);
		$v.find('.pol-dl').attr('href', this.url(att, true));
		$v.find('.pol-pdf-only').toggle(!!att.is_pdf);
		const $body = $v.find('.pol-vbody');
		if (!att.is_pdf) {
			$body.html(`<img class="pol-img" alt="${esc(att.file_name)}" src="${this.url(att)}">`);
			$body.find('img').on('load', () => this.mark_opened(att))
				.on('error', () => $body.html(`<div class="pol-vmsg">${__('This file cannot be shown here. Please use Download.')}</div>`));
			return;
		}
		if (this.pdf && keep_view) {
			this.layout();
			return;
		}
		$body.html(`<div class="pol-vmsg">${__('Loading document...')}</div>`);
		this.fit = true;
		pol_load_pdfjs()
			.then((pdfjs) => pdfjs.getDocument({
				url: this.url(att),
				disableRange: true,
				disableStream: true,
				isEvalSupported: false,
				standardFontDataUrl: `${PDFJS_BASE}standard_fonts/`,
			}).promise)
			.then((pdf) => {
				if (!this.current || this.current.id !== att.id) {
					pdf.destroy();
					return;
				}
				this.pdf = pdf;
				this.page_no = 1;
				this.mark_opened(att);
				return this.layout();
			})
			.catch((err) => {
				console.error(err);
				$body.html(`<div class="pol-vmsg">${__('This document could not be shown here. Please use Download to read it.')}</div>`);
			});
	}

	async layout() {
		const pdf = this.pdf;
		if (!pdf) return;
		const $body = this.$w.find('.pol-vbody');
		const width = Math.max(240, $body[0].clientWidth - 32);
		if (this.observer) this.observer.disconnect();
		const first = await pdf.getPage(1);
		const base = first.getViewport({ scale: 1 });
		// fit to width, but no larger than 150% so a wide screen still shows a readable page
		if (this.fit || !this.scale) this.scale = Math.min(1.5, width / base.width);
		this.$w.find('.zoom').text(Math.round(this.scale * 100) + '%');
		this.$w.find('.pol-of').text(`/ ${pdf.numPages}`);
		$body.empty();
		this.pages = [];
		for (let i = 1; i <= pdf.numPages; i++) {
			const page = i === 1 ? first : await pdf.getPage(i);
			if (this.pdf !== pdf) return;
			const vp = page.getViewport({ scale: this.scale });
			const $p = $(`<div class="pol-page" data-page="${i}"></div>`).css({ width: vp.width, height: vp.height }).appendTo($body);
			this.pages.push({ page, vp, el: $p[0], drawn: false });
		}
		this.observer = new IntersectionObserver((entries) => {
			entries.forEach((e) => {
				if (!e.isIntersecting) return;
				const p = this.pages[cint(e.target.dataset.page) - 1];
				if (p && !p.drawn) this.draw(p);
			});
		}, { root: $body[0], rootMargin: '600px 0px' });
		this.pages.forEach((p) => this.observer.observe(p.el));
		$body.off('scroll.pol').on('scroll.pol', () => this.track());
		this.go(this.page_no || 1, true);
	}

	draw(p) {
		p.drawn = true;
		const dpr = window.devicePixelRatio || 1;
		const canvas = document.createElement('canvas');
		canvas.width = Math.floor(p.vp.width * dpr);
		canvas.height = Math.floor(p.vp.height * dpr);
		canvas.style.width = `${p.vp.width}px`;
		canvas.style.height = `${p.vp.height}px`;
		p.el.appendChild(canvas);
		p.page.render({
			canvasContext: canvas.getContext('2d'),
			viewport: p.vp,
			transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : null,
		}).promise.catch(() => { p.drawn = false; });
	}

	track() {
		const body = this.$w.find('.pol-vbody')[0];
		if (!body || !this.pages) return;
		const top = body.scrollTop + body.clientHeight / 3;
		let n = 1;
		this.pages.forEach((p, i) => { if (p.el.offsetTop <= top) n = i + 1; });
		this.page_no = n;
		this.$w.find('input.pg').val(n);
	}

	go(n, instant) {
		if (!this.pages || !this.pages.length) return;
		n = Math.min(Math.max(1, n || 1), this.pages.length);
		// a long jump goes straight there, so the pages in between are not all drawn on the way
		if (Math.abs(n - (this.page_no || 1)) > 1) instant = true;
		this.page_no = n;
		this.$w.find('input.pg').val(n);
		const body = this.$w.find('.pol-vbody')[0];
		body.scrollTo({ top: this.pages[n - 1].el.offsetTop - 16, behavior: instant ? 'auto' : 'smooth' });
	}

	zoom(step) {
		const cur = this.scale || 1;
		let next;
		if (step > 0) next = POL_ZOOMS.find((z) => z > cur + 0.01) || POL_ZOOMS[POL_ZOOMS.length - 1];
		else next = [...POL_ZOOMS].reverse().find((z) => z < cur - 0.01) || POL_ZOOMS[0];
		this.fit = false;
		this.scale = next;
		this.layout();
	}
}
