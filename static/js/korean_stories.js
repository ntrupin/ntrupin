const storyForms = [...document.querySelectorAll("[data-story-form]")];
const storyStatus = document.querySelector("[data-story-status]");
let storySubmitting = false;

for (const form of storyForms) {
  form.addEventListener("submit", (event) => {
    if (storySubmitting) {
      event.preventDefault();
      return;
    }
    storySubmitting = true;
    const action = event.submitter?.value;
    if (action !== "finish" && action !== "discard") {
      storyStatus.textContent = action === "check" ? "Checking your sentence…" : "Writing the story…";
    }
    for (const button of storyForms.flatMap((element) => [...element.querySelectorAll("button")])) {
      button.setAttribute("aria-disabled", "true");
    }
  });
}

window.addEventListener("pageshow", () => {
  storySubmitting = false;
  if (storyStatus) storyStatus.textContent = "";
  for (const button of document.querySelectorAll("[data-story-form] button[aria-disabled]")) {
    button.removeAttribute("aria-disabled");
  }
});
if (location.hash === "#next") document.getElementById("next")?.focus();

const storyReview = document.querySelector(".story-review");
if (storyReview?.showModal && typeof mountReview === "function") {
  const template = storyReview.querySelector("template");
  const content = storyReview.querySelector("[data-review-content]");
  const status = storyReview.querySelector('[role="status"]');
  const direction = storyReview.querySelector("select");
  let controller;
  let item;

  async function loadReview() {
    controller?.abort();
    controller = new AbortController();
    const { signal } = controller;
    content.replaceChildren();
    status.textContent = "Loading review…";
    const url = new URL(storyReview.dataset.reviewUrl, location.origin);
    url.search = new URLSearchParams({ item, direction: direction.value });
    try {
      const response = await fetch(url, { signal });
      if (!response.ok || response.redirected) throw new Error("Could not load review");
      const { card } = await response.json();
      if (signal.aborted) return;
      content.append(template.content.cloneNode(true));
      const review = content.querySelector("[data-review-card]");
      review.dataset.direction = direction.value;
      mountReview(review, content.querySelector("[data-review-finish]"), [card], {
        keyboardTarget: storyReview,
        signal,
        onRated: () => {
          for (const label of document.querySelectorAll("[data-item-state]")) {
            if (label.dataset.itemState === card.id && label.textContent.startsWith("New")) {
              label.textContent = label.textContent.replace(/^New/, "Reviewed");
            }
          }
          for (const link of document.querySelectorAll("[data-review-item]")) {
            if (link.dataset.reviewItem === card.id) link.textContent = "Review";
          }
        },
      });
      status.textContent = "";
    } catch (error) {
      if (!signal.aborted) status.textContent = "Review is unavailable. Close this window and try again.";
    }
  }

  document.addEventListener("click", (event) => {
    const link = event.target.closest("[data-review-item]");
    if (!link || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    item = link.dataset.reviewItem;
    direction.value = "recognition";
    storyReview.showModal();
    loadReview();
  });
  direction.addEventListener("change", loadReview);
  storyReview.addEventListener("close", () => {
    controller?.abort();
    content.replaceChildren();
    status.textContent = "";
  });
}
