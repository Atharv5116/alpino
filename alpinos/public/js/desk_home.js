// Changes(HP) #143: the Desk (apps) page is for administrators only.
//
// "All apps" in the sidebar menu and the logo at the top of the far-left bar both open /desk,
// Frappe 16's apps screen. For anyone but the Administrator user and System Managers, /desk (and
// /desk/desktop) opens the Home workspace instead, replacing the /desk entry in the history so
// Back does not bounce. The landing page after login is set on the server (alpinos/desk_home.py).
(function () {
	const HOME = "home";

	function desk_admin() {
		return (
			frappe.session.user === "Administrator" ||
			(frappe.user_roles || []).includes("System Manager")
		);
	}

	function is_desk_page(route) {
		return !route || !route.length || !route[0] || route[0] === "desktop";
	}

	function patch() {
		const router = frappe.router;
		if (!router || typeof router.render !== "function") return false;
		if (router.__alp_desk_home) return true;
		const render = router.render;
		router.render = function () {
			if (!desk_admin() && is_desk_page(this.current_route)) {
				frappe.route_flags.replace_route = true;
				frappe.set_route(HOME);
				return;
			}
			return render.apply(this, arguments);
		};
		router.__alp_desk_home = true;
		return true;
	}

	if (!patch()) {
		// The router is part of the desk bundle, which loads first; this is only a guard.
		$(document).on("startup", patch);
	}
})();
