// Settings shows one section at a time; the screenshot and layout scripts reach every card from one page, so each
// browser context they make sets chf-allsec=1 (all sections on one page, as before). A check of the one-section
// view removes it again in its own context (an init script added later runs later).
module.exports = function allSections(chromium) {
  const launch = chromium.launch.bind(chromium);
  chromium.launch = async (...a) => {
    const b = await launch(...a), newContext = b.newContext.bind(b);
    b.newContext = async (...o) => {
      const c = await newContext(...o);
      await c.addInitScript(() => { try { localStorage.setItem("chf-allsec", "1"); } catch (e) { /* about:blank */ } });
      return c;
    };
    return b;
  };
  const persistent = chromium.launchPersistentContext.bind(chromium);
  chromium.launchPersistentContext = async (...a) => {
    const c = await persistent(...a);
    await c.addInitScript(() => { try { localStorage.setItem("chf-allsec", "1"); } catch (e) { /* about:blank */ } });
    return c;
  };
};
