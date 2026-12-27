// Inspect actual boxes, including content hidden by a page-level overflow rule.
() => {
  const issues = new Set();
  const box = node => node.getBoundingClientRect();
  const visible = node => box(node).width > 0 && box(node).height > 0 && getComputedStyle(node).visibility !== "hidden";
  const all = selector => [...document.querySelectorAll(selector)].filter(visible);
  const name = el => el.id || el.classList[0] || el.tagName;
  const width = document.documentElement.clientWidth;
  if (document.documentElement.scrollWidth > width + 1) issues.add("horizontal page scroll");
  for (const el of all("main, .me-body, .me-stack, .me-times, .me-coords, .me-header, .me-footer, .view-body, .view-header, .panel, .card, .task-view, .setting-row, .cookie-row, .group-heading, .task-line, .composer-bar, .output-body, .output-group, .output-fields, .output-options, .output-controls, .menu, dialog, .batch-toolbar, .task-panel, .topbar-inner, .download-grid, button, select")) {
    const rect = box(el);
    if (rect.left < -1 || rect.right > width + 1) issues.add(name(el) + " outside viewport");
    if (el.scrollWidth > el.clientWidth + 2 && !el.matches("select")) issues.add(name(el) + " overflow " + (el.scrollWidth - el.clientWidth) + "px");
  }
  for (const row of all(".me-body, .me-coords, .me-times > div, .me-pair, .me-scrub, .me-line, .me-footer, .me-header, .catalog-row, .catalog-tools, .scope-line, #library-tools, .composer-bar, .output-fields, .output-row, #output-tokens, .output-save, .output-actions, .view-header, .task-line, .group-heading, .cookie-row, .setting-row, .topbar-inner, .download-location-row, .dialog-toolbar, .dialog-actions, .report-row, .collection-entry")) {
    const children = [...row.children].filter(visible).map(box);
    children.forEach((a, i) => children.slice(i + 1).forEach(b => {
      if (Math.min(a.right,b.right) - Math.max(a.left,b.left) > 2 &&
          Math.min(a.bottom,b.bottom) - Math.max(a.top,b.top) > 2) issues.add(name(row) + " children overlap");
    }));
  }
  for (const el of all(".header-search")) {
    const input = el.querySelector("input");
    const style = getComputedStyle(input);
    const context = document.createElement("canvas").getContext("2d");
    context.font = style.fontSize + " " + style.fontFamily;
    const available = input.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    if (context.measureText(input.placeholder).width > available) issues.add(input.id + " clipped placeholder");
    if (el.clientWidth < 90) issues.add(name(el) + " too narrow");
  }
  for (const el of all(".view-titles h1, .group-label, #new-download .nav-label, #new-download .button-keys")) {
    if (el.scrollWidth > el.clientWidth + 1 || el.offsetHeight > 1.9 * parseFloat(getComputedStyle(el).fontSize))
      issues.add(name(el) + " squeezed heading");
  }
  for (const el of all(".menu, dialog[open], .selection-bar")) {
    if (box(el).bottom > innerHeight + 1 || box(el).top < -1) issues.add(name(el) + " vertical clipping");
  }
  for (const dialog of all("#media-editor[open], #feed-dialog[open], #remove-dialog[open], #collection[open], #support[open], #output-dialog[open], .output-controls dialog[open]")) {
    if (dialog.scrollHeight > dialog.clientHeight + 2) issues.add(name(dialog) + " controls clipped");
  }
  for (const el of all("#composer-media")) {
    const segments = [...el.querySelectorAll("label")].map(box);
    if (segments.some(s => Math.abs(s.top - segments[0].top) > 1 || s.right > box(el).right + 1))
      issues.add("media choices wrapped or clipped");
  }
  if (matchMedia("(pointer: coarse)").matches) {
    for (const el of all(".media-editor button, .media-editor select, .media-editor input:not([type=checkbox]), #library-tools select, #feed-dialog select, #add-feed, .catalog-tools button")) {
      const target = parseFloat(getComputedStyle(el).getPropertyValue("--touch-target"));
      if (box(el).height < target) issues.add(name(el) + " short touch target");
    }
  }
  for (const el of all("#composer-submit")) {
    const file = all("#composer-from-file")[0];
    if (file && Math.abs(box(file).y + box(file).height / 2 - box(el).y - box(el).height / 2) > 2)
      issues.add("download action detached from file action");
    const target = parseFloat(getComputedStyle(el).getPropertyValue("--touch-target"));
    if (matchMedia("(pointer: coarse)").matches && box(el).height < target) issues.add("short touch target");
  }
  for (const el of all(".view-header")) {
    const body = el.nextElementSibling;
    if (body?.matches(".view-body") && Math.abs(box(el.firstElementChild).left - box(body).left -
        parseFloat(getComputedStyle(body).paddingLeft)) > 1) issues.add("header and body misaligned");
  }
  for (const el of all(".selection-bar")) {
    const nav = document.querySelector(".sidebar");
    if (getComputedStyle(nav).position === "fixed" && box(el).bottom > box(nav).top)
      issues.add("selection covers bottom navigation");
    const clear = box(el.querySelector(".selection-clear"));
    const count = box(el.querySelector(".selection-count"));
    if (clear.top > count.bottom || clear.bottom < count.top)
      issues.add("clear selection detached from count");
  }
  if (all("#history-feedback, #taskNotice").length) issues.add("unexpected history error");
  if (all("#submit-collection").length && Math.abs(box(document.querySelector("#submit-collection")).top -
      box(document.querySelector("#back-collection")).top) > 4) issues.add("split collection actions");
  const columns = all(".download-grid > .card");
  if (columns.length === 2 && Math.abs(box(columns[0]).top - box(columns[1]).top) < 1) {
    const buttons = all(".download-grid .btn-primary");
    if (buttons.length === 2 && Math.abs(box(buttons[0]).top - box(buttons[1]).top) > 2) issues.add("download actions not aligned");
  }
  return [...issues];
}
