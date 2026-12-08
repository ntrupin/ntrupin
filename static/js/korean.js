const itemList = document.getElementById("item-list");
if (itemList) {
  const reviewSelected = document.getElementById("review-selected");
  if (reviewSelected) {
    const updateSelection = () => {
      reviewSelected.disabled = !itemList.querySelector('input[name="item"]:checked');
    };
    itemList.addEventListener("change", updateSelection);
    window.addEventListener("pageshow", updateSelection);
    updateSelection();
  }
}

function mountReview(review, finish, cards, { keyboardTarget = document, signal, onRated } = {}) {
  const recognition = review.dataset.direction === "recognition";
  const byId = (id) => review.querySelector("#" + id);
  const progress = byId("card-progress");
  const prompt = byId("card-prompt");
  const context = byId("card-context");
  const contextExample = byId("card-context-example");
  const response = byId("card-response");
  const front = byId("card-front");
  const back = byId("card-back");
  const answer = byId("card-answer");
  const note = byId("card-note");
  const examples = byId("card-examples");
  const otherMeanings = byId("card-other-meanings");
  const ratings = byId("card-ratings");
  const ratingButtons = [...ratings.querySelectorAll("button")];
  const reveal = byId("card-reveal");
  const previous = byId("card-prev");
  const next = byId("card-next");
  const message = byId("card-message");
  const finishedCount = finish.querySelector("#review-finished-count");
  let index = 0;
  let saving = false;

  function render(focus) {
    const card = cards[index];
    const rated = cards.filter((item) => item.rated).length;
    progress.textContent = `${index + 1} of ${cards.length} · ${rated} rated`;
    prompt.textContent = recognition ? card.korean : card.english;
    prompt.lang = recognition ? "ko" : "en";
    context.textContent = card.kind === "vocabulary" ? card.category : "";
    context.hidden = !context.textContent;
    const needsContext = card.sense_count > 1 || (card.sense_count == null && card.source.homonym);
    contextExample.textContent = recognition && needsContext ? card.examples[0].korean : "";
    contextExample.hidden = !contextExample.textContent || !!card.revealed;
    response.value = card.response || "";
    response.lang = recognition ? "en" : "ko";
    front.hidden = !!card.revealed;
    back.hidden = !card.revealed;
    answer.textContent = recognition ? card.english : card.korean;
    answer.lang = recognition ? "en" : "ko";
    note.textContent = card.usage_note || "";
    note.hidden = !note.textContent;
    examples.replaceChildren(...card.examples.map((example) => {
      const line = document.createElement("p");
      const koreanExample = document.createElement("span");
      koreanExample.lang = "ko";
      koreanExample.textContent = example.korean;
      const englishExample = document.createElement("small");
      englishExample.textContent = example.english;
      line.append(koreanExample, document.createElement("br"), englishExample);
      return line;
    }));
    const meanings = card.other_meanings || [];
    otherMeanings.open = false;
    otherMeanings.hidden = meanings.length === 0;
    otherMeanings.querySelector("ul").replaceChildren(...meanings.map((meaning) => {
      const row = document.createElement("li");
      row.textContent = meaning;
      return row;
    }));
    ratings.hidden = !!(card.rated || card.stale);
    previous.disabled = index === 0;
    next.disabled = index === cards.length - 1;
    message.textContent = card.message || "";
    message.hidden = !card.message;
    if (focus) focus.focus();
  }

  function showAnswer() {
    const card = cards[index];
    if (!saving && !card.revealed) {
      card.revealed = true;
      render(answer);
    }
  }

  function move(offset) {
    const target = index + offset;
    if (!saving && target >= 0 && target < cards.length) {
      index = target;
      render(prompt);
    }
  }

  async function rate(rating) {
    const card = cards[index];
    if (saving || !card.revealed || card.rated || card.stale) return;
    saving = true;
    for (const button of [...ratingButtons, previous, next]) button.disabled = true;
    let advance = false;
    try {
      const result = await fetch(review.dataset.rateUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": review.dataset.csrf },
        body: JSON.stringify({
          item: card.id,
          direction: review.dataset.direction,
          rating,
          expected: card.last_reviewed_at,
        }),
      });
      if (result.status === 409) {
        card.stale = true;
        card.message = (await result.json()).error;
      } else if (result.ok && !result.redirected && (await result.json()).saved) {
        card.rated = true;
        card.message = `Rated ${rating}.`;
        advance = true;
        onRated?.();
      } else {
        card.message = "Could not save your rating. Try again.";
      }
    } catch {
      card.message = "Could not save your rating. Try again.";
    } finally {
      saving = false;
      for (const button of ratingButtons) button.disabled = false;
    }
    if (advance) {
      const remaining = (item) => !item.rated && !item.stale;
      const after = cards.findIndex((item, position) => position > index && remaining(item));
      const pending = after >= 0 ? after : cards.findIndex(remaining);
      if (pending >= 0) {
        index = pending;
      } else if (cards.every((item) => item.rated)) {
        review.hidden = true;
        if (finishedCount) finishedCount.textContent = cards.length;
        finish.hidden = false;
        finish.querySelector("p").focus();
        return;
      }
    }
    render();
    if (advance) prompt.focus();
    else if (!message.hidden) message.focus();
  }

  response.addEventListener("input", () => { cards[index].response = response.value; });
  reveal.addEventListener("click", showAnswer);
  previous.addEventListener("click", () => move(-1));
  next.addEventListener("click", () => move(1));
  for (const button of ratingButtons) {
    button.addEventListener("click", () => rate(button.dataset.rating));
  }

  keyboardTarget.addEventListener("keydown", (event) => {
    if (review.hidden || saving || event.defaultPrevented || event.isComposing
        || event.repeat || event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.target === response) {
      if (event.key === "Enter" && !cards[index].revealed) {
        event.preventDefault();
        showAnswer();
      }
      return;
    }
    if (event.target.matches("input, textarea, select, [contenteditable]")) return;
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      move(event.key === "ArrowLeft" ? -1 : 1);
    } else if ((event.key === " " || event.key === "Enter")
               && !event.target.closest("button, a") && !cards[index].revealed) {
      event.preventDefault();
      showAnswer();
    } else if (/^[1-4]$/.test(event.key) && cards[index].revealed) {
      event.preventDefault();
      rate(ratingButtons[Number(event.key) - 1].dataset.rating);
    }
  }, { signal });
  review.hidden = false;
  render();
}


const review = document.getElementById("review-card");
if (review) {
  mountReview(review, document.getElementById("review-finish"), JSON.parse(review.dataset.cards));
}
