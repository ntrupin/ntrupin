from dataclasses import dataclass, field

from flask import request


BASE = "https://ntrupin.com"


def _robot_directives(directives):
    return ", ".join(
        key if value is True else f"no{key}" if value is False else f"{key}:{value}"
        for key, value in directives.items()
    )


@dataclass
class Metadata:
    title: str = "Noah Trupin"
    description: str = "Noah Trupin's personal website."
    robots: dict = field(default_factory=lambda: {"index": True, "follow": True})
    googlebot: dict = field(default_factory=lambda: {
        "index": True,
        "follow": True,
        "max-video-preview": -1,
        "max-image-preview": "large",
        "max-snippet": -1,
    })

    def serialize(self) -> dict:
        return {
            "title": self.title,
            "description": self.description,
            "robots": _robot_directives(self.robots),
            "googlebot": _robot_directives(self.googlebot),
            "canonical_url": BASE + request.path,
        }
