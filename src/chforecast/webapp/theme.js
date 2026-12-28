// The saved light or dark theme, set before the page draws (no flash of the other theme). A file of its own, not an
// inline script, so the Content-Security-Policy allows scripts from this server only (api.SecurityHeaders).
(function(){var s=localStorage.getItem("chf-theme");if(s)document.documentElement.dataset.theme=s;})();
// The outline around the focused button is for the keyboard only: after a tap or click <html> says data-pointer until a
// moving key is pressed, and app.css draws none then (Android counts a tapped list as :focus-visible). Text boxes keep it.
document.addEventListener("pointerdown", () => { document.documentElement.dataset.pointer = ""; }, {capture: true, passive: true});
document.addEventListener("keydown", e => { if (/^(Tab|Arrow|Home$|End$|Page)/.test(e.key)) delete document.documentElement.dataset.pointer; }, true);
