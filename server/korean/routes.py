"""Korean inventories, review, stories, and blog for signed-in learners."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo
import unicodedata

from flask import Blueprint, abort, current_app, g, jsonify, redirect, render_template, request, url_for
from httpx import HTTPError
from postgrest.exceptions import APIError

from server import db
from server.auth import login_required
from server.korean import story_generation
from server.meta import Metadata

bp = Blueprint("korean", __name__, url_prefix="/korean")
PAGE_SIZE = 40
DIRECTIONS = {"recognition": "Korean → English", "production": "English → Korean"}
STATUSES = {"new": "New", "due": "Due", "scheduled": "Scheduled"}
ENTRY_STATUSES = STATUSES | {"in_progress": "In progress"}
LEVELS = {"A": "Beginner (A)", "B": "Intermediate (B)", "C": "Advanced (C)"}
CATEGORIES = {"grammar": "Grammar", "phrase": "Reusable phrases", "conversation": "Conversation"}
MODES = {"due_new": "Due, then new", "due": "Due only", "new": "New only"}
RATINGS = ("again", "hard", "good", "easy")
SORTS = {"": "Learning priority", "frequency": "Most frequent", "frequency_asc": "Least frequent"}
PREVALENCE_SORTS = SORTS | {"frequency": "Most prevalent", "frequency_asc": "Least prevalent"}
FREQUENCIES = {
    "vocabulary": {"100": "Top 100", "500": "Top 500", "1000": "Top 1,000",
                   "ranked": "Has survey rank", "unranked": "No survey rank"},
    "expression": {"ranked": "Ranked by Bori", "100+": "100+ clips", "500+": "500+ clips",
                   "1000+": "1,000+ clips", "unranked": "No Bori ranking"},
}


@bp.before_request
@login_required
def require_user():
    pass


def _page(template, title, **context):
    metadata = Metadata(title=f"{title} · Korean", robots={"index": False, "follow": False},
                        googlebot={"index": False, "follow": False})
    return render_template(f"korean/{template}.jinja", heading=title, **metadata.serialize(), **context)


def _creation_date(value):
    return datetime.fromisoformat(value).astimezone(ZoneInfo("America/Chicago")).date().isoformat()


@bp.errorhandler(APIError)
@bp.errorhandler(HTTPError)
def database_error(error):
    current_app.logger.warning("Korean study database request failed (%s).", type(error).__name__)
    message = "Korean study is temporarily unavailable. Please try again."
    if request.endpoint in {"korean.rate", "korean.review_item", "korean.save_post"}:
        return jsonify(error=message), 503
    return _page("error", "Korean study", error=message), 503


def _filters(kind):
    query = unicodedata.normalize("NFC", request.args.get("q", "").strip())[:120]
    order = request.args.get("sort", "")
    frequency = request.args.get("frequency", "")
    return {
        "q": query,
        "sort": order if kind in FREQUENCIES and order in SORTS else "",
        "frequency": frequency if frequency in FREQUENCIES.get(kind, {}) else "",
        "status": request.args.get("status") if request.args.get("status") in STATUSES else "",
        "level": request.args.get("level") if kind == "vocabulary" and request.args.get("level") in LEVELS else "",
        "category": request.args.get("category")
        if kind == "expression" and request.args.get("category") in CATEGORIES else "",
    }


def _study(kind, filters, *, direction=None, mode=None, ids=None, offset=0):
    return db.get().rpc("korean_study", {
        "p_kind": kind,
        "p_query": filters["q"],
        "p_level": filters["level"] or None,
        "p_category": filters["category"] or None,
        "p_status": filters["status"] or None,
        "p_direction": direction,
        "p_mode": mode,
        "p_ids": ids,
        "p_offset": offset,
        "p_sort": filters["sort"] or None,
        "p_frequency": filters["frequency"] or None,
    }).execute().data


def _filter_options(kind):
    return dict(kind=kind, categories=CATEGORIES, levels=LEVELS, statuses=STATUSES,
                sorts=PREVALENCE_SORTS if kind == "expression" else SORTS, frequencies=FREQUENCIES[kind])


def _browse(kind, heading):
    filters = _filters(kind)
    page = max(1, min(10000, request.args.get("page", 1, type=int)))
    exact = request.args.get("item")
    if exact is not None and not 1 <= len(exact) <= 160:
        abort(400)
    result = _study(kind, filters, ids=[exact] if exact else None, offset=(page - 1) * PAGE_SIZE)
    context = dict(**_filter_options(kind), filters=filters, entry_statuses=ENTRY_STATUSES,
                   result=result, page=page, page_size=PAGE_SIZE, exact=exact)
    if request.args.get("view") == "reference":
        return render_template("korean/blog_reference.jinja", reference=True, **context)
    return _page("list", heading, story_return=_story_return(), **context)


@bp.get("/vocabulary")
def vocabulary():
    return _browse("vocabulary", "Vocabulary")


@bp.get("/expressions")
def expressions():
    return _browse("expression", "Expressions")


@bp.get("/", strict_slashes=False)
def index():
    return redirect(url_for("korean.vocabulary"))


def _posts():
    return db.get().table("korean_blog_posts")


def _post_by_id(query, post_id):
    return query.eq("user_id", g.user["id"]).eq("id", str(post_id))


def _post_label(post):
    if title := post["title"].strip():
        return title
    preview = " ".join(post["content"].lstrip()[:100].split())
    return (preview[:59] + "…") if len(preview) > 60 else (preview or "Untitled")


@bp.get("/blog")
def blog():
    posts = []
    batch_size = 50
    while True:
        start = len(posts)
        rows = (_posts().select("id,title,content,created_at").eq("user_id", g.user["id"])
                .order("created_at", desc=True).order("id").range(start, start + batch_size - 1).execute().data)
        posts.extend(dict(id=row["id"], label=_post_label(row), date=_creation_date(row["created_at"]))
                     for row in rows)
        if len(rows) < batch_size:
            break
    return _page("blog", "Blog", posts=posts, new_id=uuid4())


@bp.post("/blog")
def create_post():
    post_id = request.form.get("id", type=UUID)
    if post_id is None:
        abort(400)
    _posts().upsert({"id": str(post_id), "user_id": g.user["id"]},
                          on_conflict="id", ignore_duplicates=True).execute()
    return redirect(url_for("korean.post", post_id=post_id), code=303)


@bp.get("/blog/<uuid:post_id>")
def post(post_id):
    rows = _post_by_id(_posts().select("title,content,created_at,updated_at"), post_id).execute().data
    if not rows:
        abort(404)
    return _page("blog_post", "Blog post", post=rows[0], post_id=post_id,
                 date=_creation_date(rows[0]["created_at"]), filters={},
                 reference_options=[_filter_options(kind) for kind in FREQUENCIES])


@bp.post("/blog/<uuid:post_id>/save")
def save_post(post_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    title, content, expected = (data.get(key) for key in ("title", "content", "expected"))
    if not all(isinstance(value, str) and "\x00" not in value for value in (title, content, expected)):
        abort(400)
    try:
        title.encode()
        content.encode()
        revision = datetime.fromisoformat(expected)
        if revision.utcoffset() is None:
            abort(400)
        updated = max(datetime.now(UTC), revision + timedelta(microseconds=1)).isoformat()
    except (ValueError, OverflowError):
        abort(400)

    changes = dict(title=title, content=content, updated_at=updated)
    rows = (_post_by_id(_posts().update(changes), post_id)
            .eq("updated_at", revision.isoformat()).execute().data)
    if rows:
        return jsonify(updated_at=rows[0]["updated_at"])

    rows = _post_by_id(_posts().select("title,content,updated_at"), post_id).execute().data
    if not rows:
        abort(404)
    if rows[0]["title"] == title and rows[0]["content"] == content:
        # An earlier request may have saved successfully without delivering its response.
        return jsonify(updated_at=rows[0]["updated_at"])
    return jsonify(error="This post changed in another tab. Copy your edits before reloading."), 409


@bp.post("/blog/<uuid:post_id>/delete")
def delete_post(post_id):
    rows = _post_by_id(_posts().delete(), post_id).execute().data
    if not rows:
        abort(404)
    return redirect(url_for("korean.blog"), code=303)


def _story_return():
    story_id = request.args.get("story", type=UUID)
    return url_for("korean.story", story_id=story_id) if story_id else None


@bp.get("/review")
def review():
    kind = request.args.get("kind")
    if kind not in {"vocabulary", "expression"}:
        kind = None
    filters = _filters(kind)
    direction = request.args.get("direction", "recognition")
    if direction not in DIRECTIONS:
        abort(400)
    scope = request.args.get("scope")
    ids = None
    if scope == "selected":
        ids = list(dict.fromkeys(request.args.getlist("item")))
        if len(ids) > PAGE_SIZE or any(not 1 <= len(item) <= 160 for item in ids):
            abort(400)
    elif scope == "filtered" and "exact" in request.args:
        exact = request.args["exact"]
        if not 1 <= len(exact) <= 160:
            abort(400)
        ids = [exact]
    mode = request.args.get("mode", "due_new")
    if mode not in MODES:
        abort(400)
    queue = None
    if request.args.get("start") == "1":
        if scope in {"filtered", "selected"}:
            mode = "filtered"
        queue = _study(kind, filters, direction=direction, mode=mode, ids=ids)

    return _page("review", "Review", kind=kind, directions=DIRECTIONS, direction=direction,
                 modes=MODES, mode=mode, queue=queue, ratings=RATINGS, filters=filters,
                 story_return=_story_return(),
                 exact=request.args.get("exact"))


@bp.post("/review/rate")
def rate():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    item, direction, rating, expected = (data.get(field) for field in ("item", "direction", "rating", "expected"))
    if (not isinstance(item, str) or not 1 <= len(item) <= 160
            or not isinstance(direction, str) or direction not in DIRECTIONS or rating not in RATINGS):
        abort(400)
    if expected is not None:
        try:
            if datetime.fromisoformat(expected).utcoffset() is None:
                abort(400)
        except (TypeError, ValueError):
            abort(400)

    saved = db.get().rpc("korean_rate", {
        "p_item": item, "p_direction": direction, "p_rating": rating, "p_expected": expected,
    }).execute().data
    if not saved:
        return jsonify(error="This card has already changed. Restart review to load its latest schedule."), 409
    return jsonify(saved=True)


@bp.get("/review/item")
def review_item():
    ident = request.args.get("item", "")
    direction = request.args.get("direction", "recognition")
    if not 1 <= len(ident) <= 160 or ident.startswith("entry:") or direction not in DIRECTIONS:
        abort(400)
    queue = _study(None, _filters(None), direction=direction, mode="filtered", ids=[ident])
    card = next((item for item in queue["items"] if item["id"] == ident), None)
    if card is None:
        return jsonify(error="This learning item is unavailable."), 404
    return jsonify(card=card)


STORY_META = "id,title,theme,difficulty,status,created_at"
STORIES_PER_PAGE = 20


def _owned_stories():
    return db.get().table("korean_stories").select("*").eq("user_id", g.user["id"])


def _load_story(story_id):
    rows = _owned_stories().eq("id", str(story_id)).limit(1).execute().data
    if not rows:
        abort(404)
    return rows[0]


def _stories_page(form=None, error=None):
    page = max(1, min(10000, request.args.get("page", 1, type=int)))
    start = (page - 1) * STORIES_PER_PAGE
    stories_list = (db.get().table("korean_stories").select(STORY_META)
                    .eq("user_id", g.user["id"]).order("updated_at", desc=True)
                    .order("id").range(start, start + STORIES_PER_PAGE).execute().data)
    if form is None:
        progress = (db.get().table("korean_progress")
                    .select("korean_items(kind,category,level)").eq("user_id", g.user["id"])
                    .eq("direction", "recognition").gte("interval_days", 3)
                    .in_("last_rating", ["good", "easy"]).order("item_id").limit(1000).execute().data)
        form = {"difficulty": story_generation.recommended_difficulty(progress), "theme": "",
                "premise": "", "id": str(uuid4())}
    return _page("stories", "Stories", stories=stories_list[:STORIES_PER_PAGE],
                 story_date=_creation_date, page=page, more=len(stories_list) > STORIES_PER_PAGE,
                 form=form, error=error, difficulties=story_generation.difficulty_labels(),
                 themes=story_generation.THEMES)


@bp.route("/stories", methods=["GET", "POST"])
def stories():
    if request.method != "POST":
        return _stories_page()
    story_id = request.form.get("id", type=UUID)
    difficulty = request.form.get("difficulty", "")
    theme = request.form.get("theme", "")
    premise = request.form.get("premise", "").strip()
    if not story_id or difficulty not in story_generation.DIFFICULTIES or theme not in story_generation.THEMES:
        abort(400)
    form = dict(id=str(story_id), difficulty=difficulty, theme=theme, premise=premise)
    if premise:
        try:
            premise = story_generation.story_text(premise, 280)
        except ValueError:
            return _stories_page(form, "Enter a premise of up to 280 characters."), 400
    if _owned_stories().eq("id", str(story_id)).limit(1).execute().data:
        return redirect(url_for("korean.story", story_id=story_id), code=303)
    try:
        generated = story_generation.generate("open_story", difficulty, theme, premise, [])
    except story_generation.GenerationError as error:
        current_app.logger.warning("Could not start Korean story (%s).", error)
        return _stories_page(form, "The story could not start. Try again."), 503
    title = generated.pop("title")
    db.get().table("korean_stories").upsert({
        "id": str(story_id), "user_id": g.user["id"], "title": title,
        "theme": theme, "difficulty": difficulty, "content": dict(generated, premise=premise),
    }, on_conflict="id", ignore_duplicates=True).execute()
    return redirect(url_for("korean.story", story_id=story_id), code=303)


def _story_page(story_record, *, error=None, draft=""):
    content = deepcopy(story_record["content"])
    drafts = [line for key, line in content.get("pending", {}).items()
              if key in {"original", "corrected"} and line]
    lines = [*content["segments"], *content["options"], *drafts]
    ids = list(dict.fromkeys(ident for line in lines for ident in line["item_ids"]))
    columns = "id,kind,korean,english,category,examples,usage_note,korean_progress(direction,interval_days,last_rating)"
    items = {}
    for start in range(0, len(ids), PAGE_SIZE):
        rows = (db.get().table("korean_items")
                .select(columns)
                .in_("id", ids[start:start + PAGE_SIZE]).execute().data)
        for item in rows:
            items[item["id"]] = dict(item, state=story_generation.learner_state(item["korean_progress"]))

    _fill_story_references(lines, items, columns)
    unfamiliar = list(dict.fromkeys(ident for line in lines for ident in line["item_ids"]
                                   if ident in items and items[ident]["state"] != "Familiar"))
    return _page("story", story_record["title"], story=story_record, content=content, items=items,
                 unfamiliar=[unfamiliar[i:i + PAGE_SIZE] for i in range(0, len(unfamiliar), PAGE_SIZE)],
                 difficulty=story_generation.DIFFICULTIES[story_record["difficulty"]].label,
                 error=error, draft=draft, ratings=RATINGS)


def _fill_story_references(lines, items, columns):
    categories = {"nominal": {"Noun", "Pronoun", "Proper noun"}, "verb": {"Verb"}, "grammar": {"grammar"}}
    lookups = [(line, list(story_generation.story_reading_lookups(line["korean"]))) for line in lines]
    forms = list(dict.fromkeys(form for _, groups in lookups for _, options in groups
                              for headword, particle in options for form in (headword, particle) if form))
    by_form = {}
    for start in range(0, len(forms), PAGE_SIZE):
        rows = (db.get().table("korean_items").select(columns)
                .in_("korean", forms[start:start + PAGE_SIZE]).execute().data)
        for item in rows:
            by_form.setdefault(item["korean"], []).append(item)

    for line, groups in lookups:
        ids = []

        def add(item):
            if item and item["id"] not in ids:
                ids.append(item["id"])
                items[item["id"]] = dict(item, state=story_generation.learner_state(item["korean_progress"]))

        for group, options in groups:
            choices = [(item, particle) for headword, particle in options for item in by_form.get(headword, [])
                       if item["category"] in categories[group]]
            if not choices:
                continue
            if group == "nominal":
                # Prefer the full word over an apparent particle split.
                spelling = choices[0][0]["korean"]
                choices = [choice for choice in choices if choice[0]["korean"] == spelling]
            known = [item for item, _ in choices if item["id"] in line["item_ids"]]
            selected = story_generation.resolve_story_item(known or [item for item, _ in choices], line["english"])
            if selected:
                add(selected)
                particle = next(particle for item, particle in choices if item["id"] == selected["id"])
                if particle:
                    grammar = [item for item in by_form.get(particle, []) if item["category"] == "grammar"]
                    add(story_generation.resolve_story_item(grammar, ""))
        line["item_ids"] = list(dict.fromkeys([*ids, *line["item_ids"]]))


@bp.route("/stories/<uuid:story_id>", methods=["GET", "POST"])
def story(story_id):
    record = _load_story(story_id)
    story_url = url_for("korean.story", story_id=story_id)
    if request.method != "POST":
        return _story_page(record)
    revision = request.form.get("revision", type=int)
    if record["status"] == "completed" or revision != record["revision"]:
        return _story_page(record, error="This story has already changed. The latest version is shown."), 409

    content = record["content"].copy()
    action = request.form.get("action", "")
    draft = request.form.get("draft", "").strip()
    status = "in_progress"
    try:
        if action == "finish":
            content.update(options=[])
            status = "completed"
        elif action == "check":
            try:
                draft = story_generation.story_text(draft, 200, korean=True)
            except ValueError:
                return _story_page(record, error="Write a Korean sentence of up to 200 characters.",
                                   draft=draft[:200]), 400
            content["pending"] = story_generation.generate(
                "check_sentence", record["difficulty"], record["theme"], content["premise"],
                content["segments"], authored=draft, title=record["title"],
            )
        elif action == "discard":
            content.pop("pending", None)
        else:
            if action in {"original", "corrected"}:
                line = content.get("pending", {}).get(action)
            elif action in {"choose-0", "choose-1", "choose-2"}:
                line = content["options"][int(action[-1])]
            else:
                abort(400)
            if not line:
                abort(400)
            segments = [*content["segments"], {key: value for key, value in line.items() if key != "ending"}]
            if line.get("ending"):
                options = []
                status = "completed"
            else:
                options = story_generation.generate(
                    "continue_story", record["difficulty"], record["theme"], content["premise"],
                    segments, title=record["title"],
                )
            content.update(segments=segments, options=options)
        if action != "check":
            content.pop("pending", None)
    except story_generation.GenerationError as error:
        current_app.logger.warning("Could not advance Korean story (%s).", error)
        return _story_page(record, error="The story could not continue. Try again.", draft=draft), 503

    saved = (db.get().table("korean_stories")
             .update({"status": status, "content": content, "revision": revision + 1,
                      "updated_at": datetime.now(UTC).isoformat()})
             .eq("user_id", g.user["id"]).eq("id", str(story_id)).eq("revision", revision)
             .execute().data)
    if not saved:
        return _story_page(_load_story(story_id),
                           error="This story has already changed. The latest version is shown."), 409
    return redirect(story_url + ("#next" if status == "in_progress" else ""), code=303)
