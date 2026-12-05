"""Structured JSON metadata writer (R1).

Serializes the fetched tweets and (optional) user profile into a single
structured JSON file inside the per-target subdirectory. Serialization reuses
``models.to_json_dict`` (``dataclasses.asdict``) so the JSON shape stays in
lockstep with the dataclasses and no bespoke encoder is needed (DRY).
"""

import json
import os

from x_archiver.models import Tweet, UnavailableTweet, User, to_json_dict

# Fixed artifact filename so downstream tooling can locate the metadata by
# convention within any per-target subdirectory.
METADATA_FILENAME = "metadata.json"


class JsonWriter:
    """Write tweets + optional user profile as one structured JSON artifact."""

    def write(
        self,
        subdir: str,
        tweets: list[Tweet],
        user: User | None,
        unavailable: list[UnavailableTweet] | None = None,
    ) -> str:
        """Serialize models to ``<subdir>/metadata.json`` and return its path.

        The document is an object with a ``tweets`` array and a ``user`` field
        (``null`` when no profile was fetched), keeping a stable top-level shape
        regardless of Target type. ``ensure_ascii=False`` preserves original
        Unicode text; the file is written UTF-8 for cross-platform fidelity.
        """
        os.makedirs(subdir, exist_ok=True)
        document = {
            "tweets": [to_json_dict(tweet) for tweet in tweets],
            "user": to_json_dict(user) if user is not None else None,
            # Always present so the shape is stable; lists tweets the API could not
            # show (deleted, suspended, ...), so a gap in a thread is visible.
            "unavailable": [to_json_dict(item) for item in unavailable or []],
        }
        path = os.path.join(subdir, METADATA_FILENAME)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(document, handle, ensure_ascii=False, indent=2)
        return path
