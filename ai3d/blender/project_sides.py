"""Which side of the character each side view belongs to.

Kept apart from project.py so it can be tested without Blender.
"""


def pair_sides(scores):
    """Put the two side views on opposite sides, whichever way fits better.

    scores maps each view to its outline match on each side. Taking the best
    for each view on its own can put both on the same side; comparing the two
    whole assignments cannot.
    """
    straight = scores["left"]["+x"] + scores["right"]["-x"]
    swapped = scores["left"]["-x"] + scores["right"]["+x"]
    return ({"left": "+x", "right": "-x"} if straight >= swapped
            else {"left": "-x", "right": "+x"})
