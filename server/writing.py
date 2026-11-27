from datetime import datetime, timezone
from itertools import count
import os
import re

from flask import (
    Blueprint, abort, current_app, g, redirect, render_template, request, session, url_for,
)
from httpx import RequestError
from postgrest.exceptions import APIError

from server import auth, db, md, meta


bp = Blueprint("writing", __name__, url_prefix="/writing")
INDEX_COLUMNS = "id,title,canonical_url,public,listed"
VISIBILITY_OPTIONS = {
    "draft": "Private draft",
    "shared": "Specific people",
    "unlisted": "Published by direct link",
    "listed": "Published on the homepage",
}


def can_write() -> bool:
    email = session.get(auth.SESSION_USER_EMAIL_KEY)
    allowed = os.getenv("SUPABASE_ADMIN_EMAILS", "").lower().split(",")
    return bool(g.user and email and email in {entry.strip() for entry in allowed})


def _ordered(query):
    return query.order("pinned", desc=True).order("published_at", desc=True).order("id", desc=True)


def homepage_writings():
    if not (os.getenv("SUPABASE_URL") and os.getenv("SUPABASE_ANON_KEY")):
        return []
    try:
        query = db.get().table("writing").select(INDEX_COLUMNS)
        query = query.eq("public", True).eq("listed", True)
        return _ordered(query).execute().data
    except (APIError, RequestError):
        current_app.logger.warning("Could not load the homepage writing list.")
        return None


def _find(query, field, value):
    rows = query.eq(field, value).limit(1).execute().data
    return rows[0] if rows else None


def _service_articles():
    return db.get_service().table("writing").select("*")


def _readable_article(field, value):
    if can_write():
        return _find(_service_articles(), field, value)
    query = db.get().table("writing").select("*").eq("public", True)
    record = _find(query, field, value)
    if record is None and g.user:
        query = _service_articles().eq("public", False).contains("reader_ids", [str(g.user["id"])])
        record = _find(query, field, value)
    return record


def _missing_article():
    if g.user or not current_app.secret_key:
        abort(404)
    return render_template(
        "writing/unavailable.jinja",
        **_metadata("Writing unavailable").serialize(),
        login_url=url_for("auth.login", next=request.path),
    ), 404


def _reader_accounts():
    admin = db.get_service().auth.admin
    accounts = {}
    page_size = 100
    for page in count(1):
        users = admin.list_users(page=page, per_page=page_size)
        accounts.update(
            (str(user.id), user.email)
            for user in users if user.email and str(user.id) != str(g.user["id"])
        )
        if len(users) < page_size:
            break
    return dict(sorted(accounts.items(), key=lambda entry: entry[1].casefold()))


@bp.app_template_global()
def writing_url(record):
    slug = record["canonical_url"]
    if slug and slug not in {"new", "manage"} and not slug.isdecimal() and re.fullmatch(r"[\w-]+", slug):
        return url_for("writing.show_canonical", name=slug)
    return url_for("writing.show_id", id=record["id"])


@bp.app_template_global()
def writing_visibility(record):
    if record["public"]:
        return "listed" if record["listed"] else "unlisted"
    return "shared" if record.get("reader_ids") else "draft"


def _metadata(title):
    return meta.Metadata(
        title=f"{title} | Noah Trupin",
        robots={"index": False, "follow": False},
        googlebot={"index": False, "follow": False},
    )


def _show(record):
    metadata = meta.Metadata(
        title=f"{record['title']} | Noah Trupin",
        description=record.get("summary") or f"{record['title']}, by Noah Trupin.",
    ) if record["public"] and record["listed"] else _metadata(record["title"])
    html = md.render(record["content"]) if record.get("content") else md.sanitize(record.get("html") or "")
    return render_template(
        "writing/show.jinja",
        **metadata.serialize(),
        writing=record,
        article_html=html,
        can_edit=can_write(),
    )


@bp.get("/")
def index():
    return redirect(url_for("index", _anchor="writing"))


@bp.get("/<int:id>/")
def show_id(id):
    record = _readable_article("id", id)
    if record is None:
        return _missing_article()
    canonical = writing_url(record)
    if canonical != url_for("writing.show_id", id=id):
        return redirect(canonical)
    return _show(record)


@bp.get("/<string:name>/")
def show_canonical(name):
    record = _readable_article("canonical_url", name)
    return _show(record) if record else _missing_article()


@bp.get("/manage/")
@auth.login_required
def manage():
    if not can_write():
        abort(403)
    query = db.get_service().table("writing").select(f"{INDEX_COLUMNS},reader_ids")
    records = _ordered(query).execute().data
    return render_template("writing/manage.jinja", **_metadata("Manage writing").serialize(), writings=records)


def _form(record=None):
    title = record["title"] if record else ""
    content = (record.get("content") or record.get("html") or "") if record else ""
    visibility = writing_visibility(record) if record else "draft"
    reader_ids = set(record.get("reader_ids", [])) if record else set()
    accounts = _reader_accounts()
    error = None
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        content = request.form.get("content", "")
        visibility = request.form.get("visibility", "")
        reader_ids = set(request.form.getlist("reader_ids")) if visibility == "shared" else set()
        if not title or len(title) > 180:
            error = "Enter a title between 1 and 180 characters."
        elif not content.strip():
            error = "Enter some Markdown for the article."
        elif visibility not in VISIBILITY_OPTIONS:
            error = "Choose who can see this article."
        elif visibility == "shared" and not reader_ids:
            error = "Choose at least one reader."
        elif not reader_ids.issubset(accounts):
            error = "Choose readers from the available accounts."
        else:
            return _save(record, title, content, visibility, sorted(reader_ids))
    return render_template(
        "writing/form.jinja",
        **_metadata("Edit writing" if record else "New writing").serialize(),
        writing=record,
        article_title=title,
        content=content,
        visibility=visibility,
        visibility_options=VISIBILITY_OPTIONS,
        accounts=accounts,
        reader_ids=reader_ids,
        error=error,
    ), 422 if error else 200


def _save(record, title, content, visibility, reader_ids):
    now = datetime.now(timezone.utc).isoformat()
    fields = {
        "title": title,
        "content": content,
        "html": md.render(content),
        "updated_at": now,
        "public": visibility in {"unlisted", "listed"},
        "listed": visibility == "listed",
        "reader_ids": reader_ids,
    }
    if not record or (not record["public"] and fields["public"]):
        fields["published_at"] = now
    table = db.get_service().table("writing")
    if record:
        saved = table.update(fields).eq("id", record["id"]).execute().data
        if not saved:
            abort(404)
        return redirect(writing_url(saved[0]), code=303)

    slug = re.sub(r"[^\w]+", "-", title.lower().replace("&", " and ")).strip("-")
    if not slug or slug.isdecimal() or slug in {"new", "manage"}:
        slug = f"article-{slug}" if slug else "article"
    fields.update(user_id=g.user["id"], created_at=now, pinned=False)
    for suffix in range(1, 11):
        fields["canonical_url"] = slug if suffix == 1 else f"{slug}-{suffix}"
        try:
            saved = table.insert(fields).execute().data
            return redirect(writing_url(saved[0]), code=303)
        except APIError as exc:
            if exc.code != "23505":
                raise
    abort(409, "Could not assign a unique article URL.")


@bp.route("/new/", methods=["GET", "POST"])
@auth.login_required
def create():
    if not can_write():
        abort(403)
    return _form()


@bp.route("/<int:id>/edit/", methods=["GET", "POST"])
@auth.login_required
def update(id):
    if not can_write():
        abort(403)
    record = _find(_service_articles(), "id", id)
    if record is None:
        abort(404)
    return _form(record)


@bp.route("/<int:id>/delete/", methods=["GET", "POST"])
@auth.login_required
def delete(id):
    if not can_write():
        abort(403)
    table = db.get_service().table("writing")
    if request.method == "POST":
        deleted = table.delete().eq("id", id).execute().data
        if not deleted:
            abort(404)
        return redirect(url_for("writing.manage"), code=303)

    record = _find(table.select("id,title"), "id", id)
    if record is None:
        abort(404)
    return render_template("writing/delete.jinja", **_metadata("Delete writing").serialize(), writing=record)
