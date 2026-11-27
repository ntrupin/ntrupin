(() => {
  const article = document.querySelector("[data-article-body]");
  const toc = document.querySelector("[data-toc-column]");
  if (!article || !toc) return;

  const headings = [...article.querySelectorAll("h2, h3, h4, h5, h6")]
    .filter((heading) => !heading.closest(".footnote"));
  if (!headings.length) return;

  const ids = new Set([...document.querySelectorAll("[id]")].map((element) => element.id));
  const title = document.createElement("p");
  title.textContent = "On this page";
  const list = document.createElement("ul");
  const levels = [{ level: 0, list }];
  const links = new Map();

  for (const heading of headings) {
    if (!heading.id) {
      const base = heading.textContent.toLowerCase().trim()
        .replace(/[^\p{L}\p{N}\s-]/gu, "").replace(/[\s-]+/g, "-") || "section";
      let id = base;
      for (let i = 2; ids.has(id); i++) id = `${base}-${i}`;
      heading.id = id;
      ids.add(id);
    }

    const level = Number(heading.tagName[1]);
    while (levels.length > 1 && levels.at(-1).level > level) levels.pop();
    if (levels.at(-1).level < level && levels.at(-1).list.lastElementChild) {
      const nested = document.createElement("ul");
      levels.at(-1).list.lastElementChild.append(nested);
      levels.push({ level, list: nested });
    } else if (levels.length === 1) {
      levels[0].level = level;
    }

    const item = document.createElement("li");
    const link = document.createElement("a");
    link.href = `#${encodeURIComponent(heading.id)}`;
    link.textContent = heading.textContent.trim() || heading.id;
    item.append(link);
    levels.at(-1).list.append(item);
    links.set(heading, link);
  }

  toc.append(title, list);
  toc.hidden = false;

  let active;
  let frame;
  const updateActive = () => {
    frame = null;
    let next = headings[0];
    for (const heading of headings) {
      if (heading.getBoundingClientRect().top > 140) break;
      next = heading;
    }
    if (next === active) return;
    links.get(active)?.removeAttribute("aria-current");
    links.get(next).setAttribute("aria-current", "location");
    active = next;
  };
  const scheduleUpdate = () => {
    if (frame == null) frame = requestAnimationFrame(updateActive);
  };
  window.addEventListener("scroll", scheduleUpdate, { passive: true });
  window.addEventListener("resize", scheduleUpdate, { passive: true });
  window.addEventListener("load", scheduleUpdate, { once: true });
  scheduleUpdate();
})();
