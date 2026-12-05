"""The menu shown on every page: only the entries this person's roles make useful."""

from typing import Any

from django.http import HttpRequest
from django.urls import reverse

from .services import holds_anywhere

# (label, url name, a permission any of whose holders sees it, or None for everyone)
MENU: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("Home", "home", ()),
    ("My tasks", "workflow:inbox", ()),
    ("Progress", "workflow:progress", ("reports.view",)),
    (
        "Marks",
        "marks:index",
        ("marks.enter_internal", "marks.enter_see", "reports.view"),
    ),
    ("Student lists", "imports:choose", ("roster.manage",)),
    ("Methods", "methodology:list", ("method.edit",)),
    ("Audit log", "workflow:audit", ("audit.view",)),
    ("People", "accounts:people", ("users.manage",)),
    ("Privacy", "privacy:retention", ("privacy.manage",)),
    ("Help", "accounts:help", ()),
)


def navigation(request: HttpRequest) -> dict[str, Any]:
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"menu": []}
    items = [
        {"label": label, "url": reverse(name)}
        for label, name, permissions in MENU
        if not permissions or any(holds_anywhere(user, p) for p in permissions)
    ]
    if user.is_staff:
        items.insert(-1, {"label": "College set-up", "url": reverse("admin:index")})
    # The longest matching address is the current entry, so /workflow/audit/ beats /workflow/.
    matching = [i for i in items if request.path == i["url"] or request.path.startswith(i["url"])]
    here = max(matching, key=lambda i: len(i["url"]), default=None)
    for item in items:
        item["current"] = item is here and (item["url"] != "/" or request.path == "/")
    return {"menu": items}
