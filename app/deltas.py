from app.errors import Conflict
from app.inventory import change_number
from app.jsoncodec import integer, load
from app.releases import active, get_release


def _published(db, generation, documents):
    """Published (sequence, body) for the given documents in one generation.

    A change body and a published body are both canonical dumps, so comparing
    the stored strings is enough. Restricting the read to the page's documents
    keeps per-page cost flat as the catalog grows.
    """
    if not documents:
        return {}
    marks = ",".join("?" for _ in documents)
    return {row["document_id"]: (row["sequence"], row["body"]) for row in db.execute(
        f"SELECT document_id,sequence,body FROM release_documents "
        f"WHERE generation=? AND document_id IN ({marks})", (generation, *documents))}


def _head(db, ceiling, documents=None):
    """Current revision at or below ``ceiling`` for each document."""
    if documents is not None and not documents:
        return {}
    scope, params = "", [ceiling]
    if documents is not None:
        scope = f" AND document_id IN ({','.join('?' for _ in documents)})"
        params.extend(documents)
    return {row["document_id"]: (row["sequence"], row["body"], bool(row["withdrawn"]))
            for row in db.execute(
                "SELECT c.document_id,c.sequence,c.body,c.withdrawn FROM changes AS c JOIN ("
                f"SELECT document_id,MAX(change_no) AS change_no FROM changes "
                f"WHERE change_no<=?{scope} GROUP BY document_id"
                ") AS latest ON latest.document_id=c.document_id AND latest.change_no=c.change_no",
                (*params,))}


def _body(raw):
    try:
        value = load(raw)
    except Exception:  # a damaged body still yields a structural row
        return {}
    return value if isinstance(value, dict) else {}


def _item(change_no, document, sequence, withdrawn, raw, published, heads, generation):
    head = heads.get(document)
    # A reel is on the shelf only when its current revision is the one in the
    # catalog this page belongs to. A single high-water counter mislabels reels
    # that a rollback left out of the release, so classify by membership.
    on_shelf = head is not None and not head[2] and published.get(document) == (head[0], head[1])
    item = {"change": change_no, "id": document, "sequence": sequence,
            "withdrawn": bool(withdrawn), "on_shelf": on_shelf,
            "after_publication": not on_shelf, "generation": generation}
    # The tag carries the reel's current quantity, which may be a revision newer
    # than this particular event row.
    quantity = _body(head[1] if head is not None else raw).get("qty")
    if type(quantity) is int:
        item["qty"] = quantity
    return item


_LATEST = (
    "SELECT c.change_no,c.document_id,c.sequence,c.body,c.withdrawn FROM changes AS c JOIN ("
    "SELECT document_id,MAX(change_no) AS change_no FROM changes WHERE change_no<=? GROUP BY document_id"
    ") AS latest ON latest.document_id=c.document_id AND latest.change_no=c.change_no "
    "WHERE c.withdrawn=0")


def _book(db, ceiling, limit, after, page):
    """Page the whole tag book: each current reel exactly once, ordered by change.

    A given generation + page always selects the same rows, and reels are
    ordered by their current revision's change number, so a retry cannot
    sticker the same reel twice and superseded revisions never repeat a reel.
    """
    total = db.execute(f"SELECT COUNT(*) FROM ({_LATEST})", (ceiling,)).fetchone()[0]
    if page is None:
        rows = db.execute(_LATEST + " AND c.change_no>? ORDER BY c.change_no LIMIT ?",
                          (ceiling, after, limit + 1)).fetchall()
        return rows[:limit], len(rows) > limit, total
    offset = (page - 1) * limit
    rows = db.execute(_LATEST + " ORDER BY c.change_no LIMIT ? OFFSET ?",
                      (ceiling, limit, offset)).fetchall()
    return rows, offset + limit < total, total


def _events(db, cursor, ceiling, limit):
    return db.execute(
        "SELECT change_no,document_id,sequence,body,withdrawn FROM changes "
        "WHERE change_no>? AND change_no<=? ORDER BY change_no LIMIT ?",
        (cursor, ceiling, limit + 1)).fetchall()


def _resume(generation, live_generation, page, pages, cursor, ceiling, has_more):
    """Tell a reconnecting sticker which book to keep and which to start over.

    Both catalogs stay queryable, so the printer may be sent to either shift.
    ``continue`` extends the book already started from the same catalog
    generation; ``restart`` discards the pages already taken and installs a
    whole book for the catalog that is live now.
    """
    stale = generation != live_generation
    return {
        "generation": generation,
        "live_generation": live_generation,
        "current": not stale,
        "stale": stale,
        "has_more": has_more,
        "continue": {"generation": generation, "page": page, "pages": pages,
                     "after": cursor, "ceiling": ceiling},
        "restart": {"generation": live_generation, "page": 1, "pages": None,
                    "after": 0, "ceiling": None},
        "options": ["continue", "restart"],
        "action": "continue" if not stale else "choose",
    }


def changes_page(db, after=0, ceiling=None, limit=25, generation=None, page=None):
    limit = integer(limit, "limit", 1, 100)
    cursor = integer(after, "after")
    live = active(db)
    live_generation = live["generation"] if live else 0
    # A tag book is pinned to one catalog generation. Passing the generation
    # printed on an earlier page keeps an interrupted retry on that book after
    # the counter enables a newer catalog; historical releases stay queryable.
    book = generation is not None or page is not None
    if book:
        release = get_release(db, integer(generation, "generation", 1)) if generation is not None else live
        if release is None:
            raise Conflict("Publish a catalog before paging a tag book")
        generation = release["generation"]
        # The book carries every current reel, including reels a rollback took off
        # the catalog and reels drafted after the pinned catalog was enabled; the
        # generation only decides shelf status. Bound it to the live publication
        # watermark, not the moving draft counter, so unpublished drafts cannot
        # shift page boundaries between retries of the same page.
        ceiling = live["high_water"] if ceiling is None else integer(ceiling, "ceiling")
        if page is not None:
            page = integer(page, "page", 1)
        selected, has_more, total = _book(db, ceiling, limit, cursor, page)
        pages = (total + limit - 1) // limit
        offset = None if page is None else (page - 1) * limit
    else:
        generation = live_generation
        head = change_number(db)
        ceiling = head if ceiling is None else integer(ceiling, "ceiling")
        if cursor > ceiling or ceiling > head:
            raise Conflict("Change cursor does not belong to this draft")
        # Legacy contract: one row per historical change event, each classified
        # by the document's current revision.
        rows = _events(db, cursor, ceiling, limit)
        selected, has_more = rows[:limit], len(rows) > limit
        page = total = pages = offset = None
    after_out = selected[-1]["change_no"] if selected else cursor
    documents = list(dict.fromkeys(row["document_id"] for row in selected))
    published = _published(db, generation, documents) if (book or live_generation) else {}
    heads = _head(db, ceiling, documents)
    items = [_item(row["change_no"], row["document_id"], row["sequence"], row["withdrawn"],
                   row["body"], published, heads, generation) for row in selected]
    snapshot = release if book else live
    return {"changes": items, "after": after_out, "ceiling": ceiling, "has_more": has_more,
            "generation": generation, "published_generation": live_generation,
            "live_generation": live_generation, "snapshot": snapshot["checksum"] if snapshot else None,
            "pinned": book, "page": page, "offset": offset, "limit": limit,
            "total": total, "pages": pages,
            "token": f"{generation}:{page}" if book and page is not None else None,
            "resume": _resume(generation, live_generation, page or 1, pages, after_out, ceiling, has_more)
            if book else None}
