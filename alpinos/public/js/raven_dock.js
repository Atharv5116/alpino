// Changes(HP) #142: a Raven shortcut in the far-left bar (Frappe 16's dock), right above the
// user's avatar. It opens Raven in a new browser tab. Shown only to someone Raven lets in: Frappe
// lists Raven in the boot's apps only when Raven's own check (`check_app_permission`) passes.
(function () {
	function raven_app() {
		return (frappe.boot.app_data || []).find((app) => app.app_name === "raven");
	}

	function add_button(dock) {
		const app = raven_app();
		if (!app || !dock.$dock || dock.$dock.find(".alp-dock-raven").length) return;
		const route = app.app_route || "/raven";
		const logo = Array.isArray(app.app_logo_url) ? app.app_logo_url[0] : app.app_logo_url;
		const label = __(app.app_title || "Raven");
		const $wrap = $(`<div class="alp-dock-raven">
			<a class="dock-item alp-dock-raven-button" href="${encodeURI(route)}" target="_blank"
				rel="noopener noreferrer" aria-label="${frappe.utils.escape_html(label)}">
				<img src="${encodeURI(logo || "/assets/raven/raven_logo.svg")}" alt="">
			</a>
		</div>`);
		const $user = dock.$dock.find(".dock-user");
		$user.length ? $wrap.insertBefore($user) : $wrap.appendTo(dock.$dock);
		if (frappe.ui.Tooltip) {
			new frappe.ui.Tooltip($wrap.find(".alp-dock-raven-button")[0], {
				text: label,
				side: "right",
				delay: 0,
				offset: 10,
				class: "es-tooltip--plain",
			});
		}
	}

	function patch() {
		const Dock = frappe.ui && frappe.ui.Dock;
		if (!Dock) return false;
		if (Dock.prototype.__alp_raven) return true;
		const make = Dock.prototype.make;
		Dock.prototype.make = function () {
			const out = make.apply(this, arguments);
			try {
				add_button(this);
			} catch (e) {
				console.error(e);
			}
			return out;
		};
		Dock.prototype.__alp_raven = true;
		return true;
	}

	if (!patch()) $(document).on("startup", patch);
})();
