"""The safety rules. Plain Python, no AI, so nobody can talk their way past them."""
import re

DATA_ALLERGENS = {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}

# People write allergies in many ways. Map them to the words used in the dataset.
ALLERGEN_WORDS = {
    "milk": ["dairy"], "lactose": ["dairy"], "cheese": ["dairy"], "paneer": ["dairy"],
    "wheat": ["gluten"], "maida": ["gluten"],
    "soya": ["soy"], "soybean": ["soy"],
    "groundnut": ["peanut"], "mungfali": ["peanut"],
    "nut": ["peanut", "tree_nut"], "treenut": ["tree_nut"],
    "cashew": ["tree_nut"], "almond": ["tree_nut"], "walnut": ["tree_nut"], "pistachio": ["tree_nut"],
    "prawn": ["shellfish"], "shrimp": ["shellfish"], "crab": ["shellfish"],
}

DIET_WORDS = {
    "veg": "veg", "vegetarian": "veg",
    "jain": "jain",
    "egg": "eggetarian", "eggetarian": "eggetarian", "eggitarian": "eggetarian",
    "nonveg": "nonveg", "nonvegetarian": "nonveg",
}


def clean_diet(value: str) -> str:
    key = re.sub(r"[^a-z]", "", value.lower())
    if key not in DIET_WORDS:
        raise ValueError("diet must be veg, jain, eggetarian or nonveg")
    return DIET_WORDS[key]


def clean_allergens(values: list[str]) -> list[str]:
    result = set()
    for value in values:
        word = re.sub(r"[\s-]+", "_", value.strip().lower())
        if word in ("", "none"):
            continue
        for option in (word, word.removesuffix("s"), word.replace("_", "").removesuffix("s")):
            if option in DATA_ALLERGENS:
                result.add(option)
                break
            if option in ALLERGEN_WORDS:
                result.update(ALLERGEN_WORDS[option])
                break
        else:
            result.add(word)  # not in our data, still matched against dish names below
    return sorted(result)


def diet_allows(diet: str, dish) -> bool:
    if diet == "nonveg":
        return True
    if diet == "eggetarian":
        return dish.veg_type in ("veg", "egg")
    if diet == "jain":
        return dish.veg_type == "veg" and dish.jain_friendly
    return dish.veg_type == "veg"  # veg, and the safe choice for anything unexpected


def why_blocked(diet: str, allergens: list[str], dish) -> str | None:
    """Returns the reason this dish is unsafe for the user, or None if it is fine."""
    clash = sorted(set(allergens) & set(dish.allergens))
    if clash:
        return f"contains {', '.join(clash)}, which the user is allergic to"
    for allergen in set(allergens) - DATA_ALLERGENS:
        if allergen.replace("_", " ") in dish.name.lower():
            return f"its name mentions {allergen}, which the user is allergic to"
    if not diet_allows(diet, dish):
        return f"does not fit the user's {diet} diet"
    return None
