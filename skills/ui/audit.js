// Runs inside the page under audit. gate.py injects axe first, then this file, then calls
// hexagramAudit(options) and reads back { findings, scopes }.
//
// A mockup page is one with [data-option] panels: each panel is shown alone and audited
// on its own, and three checks only make sense there (data-testid, tokens, var() names).
// Anything else is a built screen, audited whole.
window.hexagramAudit = async function hexagramAudit(options) {
  const INTERACTIVE = [
    "a[href]", "button", "input:not([type=hidden])", "select", "textarea", "summary",
    "[role=button]", "[role=link]", "[role=tab]", "[role=checkbox]", "[role=radio]",
    "[role=switch]", "[role=menuitem]", "[role=option]", "[tabindex]:not([tabindex='-1'])",
  ].join(",");
  const AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
  const findings = [];
  const panels = Array.from(document.querySelectorAll("[data-option]"));
  const mockup = panels.length > 0;
  const add = (scope, rule, where, detail) => findings.push({ scope, rule, where, detail });
  const settle = () => new Promise((resolve) => setTimeout(resolve, 60));
  const rootStyle = getComputedStyle(document.documentElement);

  const describe = (el) => {
    if (el.dataset && el.dataset.testid) return `[data-testid="${el.dataset.testid}"]`;
    if (el.id) return `#${el.id}`;
    const text = (el.getAttribute("aria-label") || el.textContent || "").trim().replace(/\s+/g, " ");
    const cls = typeof el.className === "string" && el.className.trim() ? "." + el.className.trim().split(/\s+/)[0] : "";
    return `${el.tagName.toLowerCase()}${cls}${text ? ` "${text.slice(0, 30)}"` : ""}`;
  };
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && style.visibility !== "hidden" && style.display !== "none";
  };
  // The outermost elements with text that stick out sideways: what a phone user has to scroll
  // left and right for, or never sees because it is cut off. Three things are allowed past the
  // edge: what sits in a container that scrolls only sideways (a carousel, a wide table's
  // wrapper), media (a crop is a choice), and anything hidden from assistive tech.
  const sidewaysScroller = (el) => /auto|scroll/.test(getComputedStyle(el).overflowX)
    && el.scrollWidth > el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1;
  const widerThan = (root, bounds) => {
    const out = [];
    const walk = (el) => {
      for (const child of el.children) {
        if (child.getAttribute("aria-hidden") === "true") continue;
        if (/^(IMG|SVG|VIDEO|CANVAS|PICTURE)$/.test(child.tagName.toUpperCase())) continue;
        const r = child.getBoundingClientRect();
        const outside = r.width > 0 && (r.right > bounds.right + 1 || r.left < bounds.left - 1);
        if (outside && (child.innerText || "").trim()) { out.push(child); continue; }
        if (sidewaysScroller(child)) continue;
        walk(child);
      }
    };
    walk(root);
    return out;
  };
  const overlaps = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;

  if (mockup && !rootStyle.getPropertyValue("--ui-tokens-source").trim()) {
    add("page", "tokens", "ui-tokens.css",
      "the app's tokens did not load, so every colour checked is a fallback the app does not have");
  }
  if (mockup) {
    // A var() the tokens do not define falls back silently. Inline <style> only: a
    // file:// page cannot read its linked sheets' rules.
    const css = Array.from(document.querySelectorAll("style")).map((s) => s.textContent).join("\n")
      + Array.from(document.querySelectorAll("[style]")).map((e) => e.getAttribute("style")).join("\n");
    const declared = new Set(Array.from(css.matchAll(/(--[\w-]+)\s*:/g), (m) => m[1]));
    const used = new Set(Array.from(css.matchAll(/var\(\s*(--[\w-]+)/g), (m) => m[1]));
    for (const name of used) {
      if (!declared.has(name) && !rootStyle.getPropertyValue(name).trim()) {
        add("page", "unknown-token", `var(${name})`, "not in ui-tokens.css: map it to a token the app has");
      }
    }
  }

  const scopes = mockup ? panels : [document.body];
  const seen = [];
  for (const scope of scopes) {
    const name = mockup ? `option ${scope.dataset.option}` : "screen";
    if (mockup) {
      panels.forEach((panel) => { panel.hidden = panel !== scope; });
      await settle();
    }

    const result = await axe.run(scope, {
      runOnly: { type: "tag", values: AXE_TAGS },
      rules: { "target-size": { enabled: options.profile === "web" } },
      resultTypes: ["violations"],
    });
    for (const violation of result.violations) {
      for (const node of violation.nodes.slice(0, 5)) {
        let detail = violation.help;
        const data = node.any && node.any[0] && node.any[0].data;
        if (violation.id === "color-contrast" && data && data.contrastRatio) {
          detail += ` (${data.contrastRatio}:1, needs ${data.expectedContrastRatio})`;
        }
        add(name, violation.id, node.target.join(" "), detail);
      }
      if (violation.nodes.length > 5) {
        add(name, violation.id, `${violation.nodes.length - 5} more`, violation.help);
      }
    }

    const controls = Array.from(scope.querySelectorAll(INTERACTIVE)).filter(visible);
    // What was audited, so a clean verdict on the wrong screen (a 404, a login wall) is visible.
    seen.push({ scope: name, text: (scope.innerText || "").trim().replace(/\s+/g, " ").slice(0, 80),
      controls: controls.length });
    if (options.profile === "app") {
      for (const el of controls) {
        const r = el.getBoundingClientRect();
        const inline = el.tagName === "A" && getComputedStyle(el).display === "inline";
        if (!inline && (r.width < options.minTarget - 0.5 || r.height < options.minTarget - 0.5)) {
          add(name, "target-size", describe(el),
            `${Math.round(r.width)}x${Math.round(r.height)}, under ${options.minTarget}x${options.minTarget}`);
        }
      }
    }
    if (mockup) {
      for (const el of controls) {
        if (!el.hasAttribute("data-testid")) {
          add(name, "testid", describe(el), "no data-testid: it becomes the e2e hook when this is built");
        }
      }
      const bands = Array.from(scope.querySelectorAll("[data-safe-area]")).map((b) => b.getBoundingClientRect());
      for (const el of controls) {
        if (bands.some((band) => overlaps(el.getBoundingClientRect(), band))) {
          add(name, "safe-area", describe(el), "sits under the status bar or the home indicator");
        }
      }
    }

    const frames = mockup ? Array.from(scope.querySelectorAll("[data-frame]")) : [document.body];
    for (const frame of frames) {
      // The device's width, not innerWidth: a mobile browser widens its viewport to fit
      // content that overflows, which would hide the very overflow being looked for.
      const bounds = mockup ? frame.getBoundingClientRect() : { left: 0, right: options.viewportWidth };
      for (const el of widerThan(frame, bounds).slice(0, 3)) {
        const r = el.getBoundingClientRect();
        add(name, "overflow", describe(el),
          `spans ${Math.round(r.left - bounds.left)} to ${Math.round(r.right - bounds.left)}px `
          + `in a ${Math.round(bounds.right - bounds.left)}px viewport`);
      }
    }
  }
  if (mockup) panels.forEach((panel, index) => { panel.hidden = index !== 0; });
  return { findings, scopes: scopes.length, mockup, seen };
};
