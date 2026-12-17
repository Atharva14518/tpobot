"""Conservative rule evaluation of explicitly extracted requirements."""
import math
import re

ELIGIBLE = "eligible"
POTENTIAL = "potentially_eligible"
INELIGIBLE = "not_eligible"


def normalized(value):
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def alternatives(value):
    if isinstance(value, str):
        return re.split(r"[,;|\n]", value)
    return value if isinstance(value, list) else []


def choice(requirement, actual, *, branches=False):
    if actual is None:
        return None
    options = {normalized(item) for item in alternatives(requirement) if isinstance(item, str) and item.strip()}
    unrestricted = {"all", "any", "allbranches", "allengineeringbranches"} if branches else {"all", "any", "alldegrees"}
    if options & unrestricted or normalized(str(actual)) in options:
        return True
    # Text from a portal may contain qualifications or aliases. Only structured
    # explicit lists are treated as exhaustive when a value does not match.
    if isinstance(requirement, list) and options:
        return False
    return None


def number(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    if isinstance(value, str) and not re.fullmatch(r"\s*\d+(?:\.\d+)?\s*", value):
        return None
    result = float(value)
    return result if math.isfinite(result) else None


def compare(requirement, actual, direction):
    threshold, value = number(requirement), number(actual)
    if threshold is None or value is None:
        return None
    return value >= threshold if direction == "min" else value <= threshold


def evaluate(drive, profile):
    def backlog(field):
        value = drive.get(field)
        return 0 if isinstance(value, str) and value.strip().casefold() in {"none allowed", "no backlogs", "no active backlogs", "no previous backlogs"} else value

    rules = {
        "Degree": choice(drive.get("eligible_degree"), profile.get("degree")),
        "Branch": choice(drive.get("eligible_branches"), profile.get("branch"), branches=True),
        "Graduation year": (
            number(drive["graduation_year"]) == profile.get("graduation_year")
            if number(drive.get("graduation_year")) and profile.get("graduation_year")
            else choice(drive.get("graduation_year"), profile.get("graduation_year"))
        ),
        "Minimum CGPA": compare(drive.get("minimum_cgpa"), profile.get("cgpa"), "min"),
        "Active backlog restriction": compare(backlog("active_backlog_restrictions"), profile.get("active_backlogs"), "max"),
        "Previous backlog restriction": compare(backlog("previous_backlog_restrictions"), profile.get("previous_backlogs"), "max"),
    }
    failed = [f"{rule} does not match your profile." for rule, result in rules.items() if result is False]
    unknown = [f"Verify {rule.lower()}." for rule, result in rules.items() if result is None]
    if failed:
        return INELIGIBLE, failed + unknown
    if unknown:
        return POTENTIAL, unknown
    return ELIGIBLE, [f"{rule} matches your profile." for rule in rules]
