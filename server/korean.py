"""Vocabulary, expressions, and self-rated review for signed-in learners."""

from datetime import datetime
import unicodedata

from flask import Blueprint, abort, current_app, jsonify, render_template, request
from httpx import HTTPError
from postgrest.exceptions import APIError

from server import db
from server.auth import login_required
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


@bp.errorhandler(APIError)
@bp.errorhandler(HTTPError)
def database_error(error):
    current_app.logger.warning("Korean study database request failed (%s).", type(error).__name__)
    message = "Korean study is temporarily unavailable. Please try again."
    if request.endpoint == "korean.rate":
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


def _browse(kind, heading):
    filters = _filters(kind)
    page = max(1, min(10000, request.args.get("page", 1, type=int)))
    result = _study(kind, filters, offset=(page - 1) * PAGE_SIZE)
    return _page("list", heading, kind=kind, filters=filters, categories=CATEGORIES,
                 levels=LEVELS, statuses=STATUSES, entry_statuses=ENTRY_STATUSES,
                 sorts=PREVALENCE_SORTS if kind == "expression" else SORTS, frequencies=FREQUENCIES[kind],
                 result=result, page=page, page_size=PAGE_SIZE)


@bp.get("/vocabulary")
@bp.get("/", strict_slashes=False)
def vocabulary():
    return _browse("vocabulary", "Vocabulary")


@bp.get("/expressions")
def expressions():
    return _browse("expression", "Expressions")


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
    mode = request.args.get("mode", "due_new")
    if mode not in MODES:
        abort(400)
    queue = None
    if request.args.get("start") == "1":
        if scope in {"filtered", "selected"}:
            mode = "filtered"
        queue = _study(kind, filters, direction=direction, mode=mode, ids=ids)

    return _page("review", "Review", kind=kind, directions=DIRECTIONS, direction=direction,
                 modes=MODES, mode=mode, queue=queue, ratings=RATINGS, filters=filters)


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
