function mountBlogEditor(editor) {
  const title = editor.querySelector("[data-post-title]");
  const content = editor.querySelector("[data-post-content]");
  const status = editor.querySelector("[data-save-status]");
  const retry = editor.querySelector("[data-retry]");
  const deleteForm = editor.querySelector("[data-delete-post]");
  const snapshot = () => ({ title: title.value, content: content.value });
  let saved = snapshot();
  let updatedAt = editor.dataset.updatedAt;
  let composing = false;
  let deleting = false;
  let timer;
  let pending;
  let unconfirmed;

  const changed = () => title.value !== saved.title || content.value !== saved.content;
  const needsSave = () => composing || pending || unconfirmed || changed();

  function warnOnExit(event) {
    void save();
    event.preventDefault();
    event.returnValue = true;
  }

  function protectDraft() {
    if (needsSave() && !deleting) window.addEventListener("beforeunload", warnOnExit);
    else window.removeEventListener("beforeunload", warnOnExit);
  }

  function showStatus(message, failed = false, canRetry = failed) {
    if (status.textContent !== message) status.textContent = message;
    status.classList.toggle("blog-save-error", failed);
    retry.hidden = !canRetry;
  }

  function schedule() {
    clearTimeout(timer);
    if (composing) return;
    protectDraft();
    if (!needsSave()) {
      showStatus("Saved");
      return;
    }
    showStatus("Saving…");
    timer = setTimeout(save, 650);
  }

  function save() {
    clearTimeout(timer);
    if (pending) return pending;
    if (deleting || composing || !needsSave()) return Promise.resolve(!deleting && !composing);
    const draft = unconfirmed || snapshot();
    const body = JSON.stringify({ ...draft, expected: updatedAt });
    const bytes = new Blob([body]).size;
    showStatus("Saving…");

    pending = (async () => {
      let success = false;
      try {
        const response = await fetch(editor.dataset.saveUrl, {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": editor.dataset.csrf },
          body,
          keepalive: bytes < 60 * 1024,
          redirect: "error",
        });
        if (response.status === 409) {
          unconfirmed = null;
          showStatus((await response.json()).error, true, false);
        } else if (response.status === 413) {
          unconfirmed = null;
          showStatus("Post is too large to save. Shorten it and try again.", true, false);
        } else if (response.ok) {
          updatedAt = (await response.json()).updated_at;
          saved = draft;
          unconfirmed = null;
          success = true;
          showStatus(changed() ? "Saving…" : "Saved");
        } else {
          throw new Error("Save failed");
        }
      } catch {
        // Retry the same snapshot first in case the server saved it before the connection failed.
        unconfirmed = draft;
        showStatus("Could not save.", true);
      } finally {
        pending = null;
        protectDraft();
        if (success && changed() && !deleting) schedule();
      }
      return success;
    })();
    return pending;
  }

  for (const field of [title, content]) {
    field.addEventListener("compositionstart", () => {
      composing = true;
      clearTimeout(timer);
      protectDraft();
    });
    field.addEventListener("compositionend", () => {
      composing = false;
      schedule();
    });
    field.addEventListener("input", (event) => {
      if (!event.isComposing) schedule();
    });
    field.readOnly = false;
  }

  retry.addEventListener("click", save);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) void save();
  });

  async function flush() {
    while (needsSave()) {
      if (composing) {
        showStatus("Finish composing before leaving.");
        return false;
      }
      if (!await save()) return false;
    }
    return true;
  }

  document.querySelector(".study-header").addEventListener("click", async (event) => {
    const link = event.target.closest("a");
    if (!link || !needsSave() || event.defaultPrevented || event.button !== 0
        || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (await flush() && !deleting) window.location.assign(link.href);
  });

  const logout = document.querySelector(".study-header form");
  logout.addEventListener("submit", async (event) => {
    if (!needsSave()) return;
    event.preventDefault();
    if (await flush() && !deleting) logout.requestSubmit();
  });

  deleteForm.addEventListener("submit", (event) => {
    if (!window.confirm("Delete this post?")) {
      event.preventDefault();
      return;
    }
    deleting = true;
    clearTimeout(timer);
    protectDraft();
  });
  deleteForm.querySelector("button").disabled = false;
}

function mountBlogReference(reference) {
  const tabs = [...reference.querySelectorAll('[role="tab"]')];
  const panels = [...reference.querySelectorAll('[role="tabpanel"]')];
  const filters = [...reference.querySelectorAll("[data-reference-filters]")];
  const form = reference.querySelector("[data-reference-search]");
  const query = form.elements.q;
  const status = reference.querySelector("[data-search-status]");
  let selected = 0;
  let composing = false;
  let timer;
  let request;

  function cancelSearch() {
    clearTimeout(timer);
    request?.abort();
    status.textContent = "";
  }

  async function search({ page = 1, pageButton } = {}) {
    cancelSearch();
    if (composing) return;
    const url = new URL(tabs[selected].dataset.searchUrl, window.location.href);
    for (const [name, value] of new FormData(form)) {
      if (value.trim()) url.searchParams.set(name, value);
    }
    url.searchParams.set("page", page);
    const panel = panels[selected];
    if (!pageButton) panel.replaceChildren();
    const controller = new AbortController();
    request = controller;
    status.textContent = "Searching…";
    try {
      const response = await fetch(url, { signal: controller.signal, redirect: "error" });
      if (!response.ok) throw new Error("Search failed");
      const markup = await response.text();
      if (controller.signal.aborted) return;
      const restoreFocus = pageButton && document.activeElement === pageButton;
      panel.innerHTML = markup;
      panel.parentElement.scrollTop = 0;
      status.textContent = "";
      if (restoreFocus) panel.querySelector("summary, button")?.focus();
    } catch {
      if (!controller.signal.aborted) status.textContent = "Could not search. Press Enter to retry.";
    }
  }

  function scheduleSearch() {
    cancelSearch();
    if (composing) return;
    panels[selected].replaceChildren();
    timer = setTimeout(search, 250);
  }

  function select(index) {
    selected = index;
    tabs.forEach((tab, position) => {
      const active = index === position;
      tab.setAttribute("aria-selected", active);
      tab.tabIndex = active ? 0 : -1;
      panels[position].hidden = !active;
      filters[position].hidden = !active;
      filters[position].disabled = !active;
    });
    void search();
  }

  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => {
      if (selected !== index) select(index);
    });
    tab.addEventListener("keydown", (event) => {
      const next = { ArrowLeft: 1 - index, ArrowRight: 1 - index, Home: 0, End: tabs.length - 1 }[event.key];
      if (next === undefined) return;
      event.preventDefault();
      tabs[next].focus();
      if (selected !== next) select(next);
    });
  });

  query.addEventListener("compositionstart", () => {
    composing = true;
    cancelSearch();
  });
  query.addEventListener("compositionend", () => {
    composing = false;
    scheduleSearch();
  });
  query.addEventListener("input", (event) => {
    if (!event.isComposing) scheduleSearch();
  });
  form.addEventListener("change", (event) => {
    if (event.target.matches("select")) void search();
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    void search();
  });
  reference.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-page]");
    if (button) void search({ page: button.dataset.page, pageButton: button });
  });
}

mountBlogEditor(document.querySelector("[data-blog-editor]"));
mountBlogReference(document.querySelector("[data-blog-reference]"));
