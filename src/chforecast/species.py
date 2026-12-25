"""Which animals live where the cameras are: the checklist in the setup wizard and in Settings (SPECIES_OFF).

A species the owner unchecks is masked out of the classifier (models.mask_head), so a raccoon at night it would
have called a bear is counted as its next guess instead. Every species starts on: turning one off that does live
there would quietly relabel it, while a wrong "bear" shows up in the visit log where the owner can spot it and
uncheck it. No range map is bundled or looked up: ranges like the black bear's are patchy within a state, so the
owner, not a table, knows best. Deer, "not an animal" and the catch-alls stay on (models.ALWAYS_ON).
"""
from __future__ import annotations

from . import models

# the checklist's order (most often seen first) and a short hint for each; classes of your own classifier.json
# that aren't here follow, by name
HINTS = {
    "turkey": "Wild turkey",
    "coyote": "Found in nearly every state",
    "raccoon": "Found in nearly every state, mostly at night",
    "fox": "Red and gray fox",
    "bobcat": "Shy, mostly at dawn, dusk and night",
    "opossum": "East, Midwest, South and the West Coast",
    "skunk": "Most places, mostly at night",
    "rabbit": "Rabbits and hares",
    "squirrel": "Tree and ground squirrels",
    "bird": "Birds other than turkeys",
    "hog": "Only if they're in your area (mostly the South)",
    "bear": "Only if bears live in your area",
    "elk": "Only in elk country",
    "armadillo": "Only in the South and southern Plains",
    "dog": "Pets and strays",
    "cat": "Pets and strays",
}

ALWAYS_SHOWN = {"deer": "Deer: bucks, does and fawns", "none": "Not an animal (false triggers)"}


def choices(classes, off) -> dict:
    """The checklist for the head's classes: {"species": [{key, name, hint, on}], "always_on": [...]}. Species
    turned off that the head doesn't have (another classifier.json) are listed too, so they can be turned on."""
    off = set(models.clean_species_off(off))
    keys = [c for c in dict.fromkeys([*classes, *sorted(off)]) if c not in models.ALWAYS_ON]
    order = list(HINTS)
    keys.sort(key=lambda c: (order.index(c) if c in order else len(order), c))
    return {"species": [{"key": c, "name": models.LABELS.get(c, c.replace("_", " ").capitalize()),
                         "hint": HINTS.get(c, ""), "on": c not in off} for c in keys],
            "always_on": [{"key": c, "name": n} for c, n in ALWAYS_SHOWN.items() if c in classes]}


def head_classes(classifier, s) -> list[str]:
    """The classes the server classifies with, or the starter's while no embedder is installed (the choice is kept
    for when it is)."""
    if hasattr(classifier, "raw_head"):
        return list(classifier.raw_head()[0])
    try:
        return list(models.base_head(s.models_dir, models.embedder_of(classifier))[0][0])
    except (OSError, ValueError, KeyError):
        return list(models.read_head(models.STARTER)[0])
