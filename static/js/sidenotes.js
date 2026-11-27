(() => {
  const article = document.querySelector("[data-article-body]");
  const column = document.querySelector("[data-sidenote-column]");
  const footnotes = article?.querySelector(".footnote");
  const list = footnotes?.querySelector("ol");
  if (!column || !list) return;

  const entries = [...list.children].map((note) => {
    const backrefs = [...note.querySelectorAll("a.footnote-backref[href^='#']")];
    for (const link of backrefs) {
      if (!link.textContent.trim()) link.textContent = "↩";
    }
    const fragment = backrefs[0]?.getAttribute("href");
    const reference = fragment ? document.getElementById(fragment.slice(1)) : null;
    return { note, reference };
  });
  if (!entries.length || entries.some(({ reference }) => !reference)) return;

  const originalPosition = document.createComment("footnotes");
  footnotes.before(originalPosition);
  const desktop = window.matchMedia("(min-width: 72rem)");
  let frame;

  const layout = () => {
    frame = null;
    if (!desktop.matches) {
      if (footnotes.parentElement === column) {
        originalPosition.after(footnotes);
        column.hidden = true;
        list.style.height = "";
        for (const { note } of entries) note.style.top = "";
      }
      return;
    }

    if (footnotes.parentElement !== column) {
      column.append(footnotes);
      column.hidden = false;
    }

    const listTop = list.getBoundingClientRect().top;
    const placements = entries.map(({ note, reference }) => ({
      note,
      desiredTop: reference.getBoundingClientRect().top - listTop,
    })).sort((a, b) => a.desiredTop - b.desiredTop);

    let bottom = 0;
    for (const { note, desiredTop } of placements) {
      const top = Math.max(desiredTop, bottom ? bottom + 16 : 0);
      note.style.top = `${top}px`;
      bottom = top + note.offsetHeight;
    }
    list.style.height = `${bottom}px`;
  };

  const scheduleLayout = () => {
    if (frame == null) frame = requestAnimationFrame(layout);
  };
  const observer = new ResizeObserver(scheduleLayout);
  observer.observe(article);
  for (const { note } of entries) observer.observe(note);
  desktop.addEventListener("change", scheduleLayout);
  window.addEventListener("resize", scheduleLayout, { passive: true });
  window.addEventListener("load", scheduleLayout, { once: true });
  layout();
})();
