from django.db.models import Q

from cookbook.helper.property_helper import FoodPropertyHelper
from cookbook.helper.recipe_search import RecipeSearch
from cookbook.models import Recipe


def visible_recipes(request):
    return Recipe.objects.filter(space=request.space, internal=True).filter(
        Q(private=False) | (Q(private=True) & (Q(created_by=request.user) | Q(shared=request.user))))


def keyword_matches(request, base, keywords, mode):
    search_key = 'keywords_or' if mode == 'or' else 'keywords_and'
    return set(RecipeSearch(request, **{search_key: keywords}).get_queryset(base).values_list('id', flat=True))


def recipe_nutrition(space, recipes, property_type_ids):
    """Per-portion value of each targeted property, or None when the recipe cannot be used (cp model §2)."""
    helper = FoodPropertyHelper(space)
    values = {}
    for recipe in recipes:
        if not recipe.servings or recipe.servings <= 0:
            values[recipe.id] = None
            continue
        if not property_type_ids:
            values[recipe.id] = {}
            continue
        properties = helper.calculate_recipe_properties(recipe)
        row = {}
        for property_type_id in property_type_ids:
            entry = properties.get(property_type_id)
            if entry is None or entry['missing_value']:
                row = None
                break
            row[property_type_id] = float(entry['total_value']) / recipe.servings
        values[recipe.id] = row
    return values
