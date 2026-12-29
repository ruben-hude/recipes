"""Download the public datasets and distil them into one compact file, <cache>/pool.json (never committed).

- recipes: datahiveai/recipes-with-nutrition (CC BY-NC 4.0): ingredient weights in grams, nutrition, meal type
- prices: openfoodfacts/open-prices (ODbL): median EUR/kg of raw products

Nutrition is given for the whole recipe despite the dataset card, and is divided by the servings here.
Prices not found in Open Prices come from a rough EUR/kg value per product family.
"""
import collections
import csv
import json
import os
import re
import statistics
import sys
import urllib.request
from pathlib import Path

import pyarrow.parquet as pq

CACHE = Path(os.getenv('MENU_BENCH_CACHE', Path.home() / '.cache/menu-bench'))
HF = 'https://huggingface.co/datasets'
FILES = {
    'recipes-with-nutrition.csv': f'{HF}/datahiveai/recipes-with-nutrition/resolve/main/recipes-with-nutrition.csv',
    'prices.parquet': f'{HF}/openfoodfacts/open-prices/resolve/main/prices.parquet',
}
NUTRIENTS = ['ENERC_KCAL', 'PROCNT', 'FAT', 'CHOCDF', 'FIBTG', 'NA']
# always available at home: no cost, no shopping
STAPLES = re.compile(r'\b(water|ice|salt|pepper|cooking spray)\b')
PEPPERS = re.compile(r'\b(bell|chil\w*|jalape\w*|poblano|serrano|sweet|red|green) pepper|peppers\b')
# (pattern, EUR/kg, package size in g), first match wins
FAMILIES = [
    (r'saffron', 5000, 1), (r'vanilla', 300, 30),
    (r'spice|cumin|paprika|cinnamon|nutmeg|oregano|thyme|curry|clove|turmeric|coriander seed|bay lea|cayenne|powder|'
     r'extract|seasoning|dried|flakes|allspice|cardamom|yeast|baking', 25, 50),
    (r'parsley|cilantro|basil|mint|dill|chives|rosemary|sage|tarragon', 20, 30),
    (r'shrimp|prawn|lobster|crab|scallop|salmon|tuna|cod|fish|halibut|clam|mussel', 22, 300),
    (r'beef|steak|veal|lamb', 18, 500), (r'pork|bacon|ham|sausage|prosciutto|chorizo', 12, 300),
    (r'chicken|turkey|duck', 10, 500), (r'broth|stock|consomm', 2, 1000), (r'cheese|parmesan|mozzarella|feta', 12, 200),
    (r'butter|margarine|shortening', 9, 250), (r'cream|yogurt|creme', 4, 250), (r'milk', 1.2, 1000),
    (r'egg', 4, 360), (r'olive oil', 9, 750), (r'oil', 4, 750), (r'wine|beer|vodka|rum|sherry|brandy|liqueur', 8, 750),
    (r'almond|walnut|pecan|cashew|pistachio|pine nut|hazelnut|peanut|nuts|seeds|tahini', 14, 200),
    (r'chocolate|cocoa', 12, 200), (r'honey|syrup|molasses|jam', 8, 350), (r'sugar', 1.5, 1000), (r'flour|corn ?meal|starch', 1.5, 1000),
    (r'rice|pasta|spaghetti|noodle|macaroni|penne|couscous|quinoa|oats|barley|bulgur', 2.5, 500),
    (r'bread|bun|tortilla|pita|crumb|cracker', 4, 400), (r'beans|lentil|chickpea', 3, 400),
    (r'sauce|vinegar|mustard|ketchup|mayonnaise|paste|juice|salsa', 6, 300),
]
DEFAULT = (4.0, 500)


def download():
    folder = CACHE / 'data'
    folder.mkdir(parents=True, exist_ok=True)
    for name, url in FILES.items():
        if not (folder / name).exists():
            urllib.request.urlretrieve(url, folder / name)
    return folder


def words(name):
    return frozenset(re.sub(r'(ies|es|s)$', '', w) for w in re.findall(r'[a-z]+', name.lower()))


def raw_prices(path):
    prices = collections.defaultdict(list)
    table = pq.read_table(path, columns=['category_tag', 'price', 'price_per', 'currency'])
    for row in table.to_pylist():
        if (row['category_tag'] or '').startswith('en:') and row['currency'] == 'EUR' \
                and row['price_per'] == 'KILOGRAM' and row['price']:
            prices[words(row['category_tag'][3:])].append(float(row['price']))
    return {k: statistics.median(v) for k, v in prices.items() if len(v) >= 3 and k}


def price_and_package(food, raw):
    key = words(food)
    for pattern, price, package in FAMILIES:
        if re.search(pattern, food):
            return raw.get(key, price), package, key in raw
    match = max((k for k in raw if k <= key), key=len, default=None)
    return (raw[match], DEFAULT[1], True) if match else (*DEFAULT, False)


def main():
    csv.field_size_limit(sys.maxsize)
    folder = download()
    recipes = []
    dropped = collections.Counter()
    with open(folder / 'recipes-with-nutrition.csv', newline='') as file:
        for row in csv.DictReader(file):
            servings = float(row['servings'] or 0)
            nutrients = json.loads(row['total_nutrients'])
            meals = ' '.join(json.loads(row['meal_type'] or '[]'))
            dishes = json.loads(row['dish_type'] or '[]')
            if not 1 <= servings <= 16 or any(n not in nutrients for n in NUTRIENTS):
                dropped['servings or nutrition missing'] += 1
                continue
            values = [nutrients[n]['quantity'] / servings for n in NUTRIENTS]
            foods = collections.Counter()
            for item in json.loads(row['ingredients']):
                food = (item['food'] or '').lower().strip()
                if food and (not STAPLES.search(food) or PEPPERS.search(food)):
                    foods[food] += (item['weight'] or 0) / servings
            foods = {f: w for f, w in foods.items() if w >= 0.5}
            if not 100 <= values[0] <= 1500 or not 2 <= len(foods) <= 25:
                dropped['not a meal'] += 1
                continue
            recipes.append({'nutrition': [round(v, 2) for v in values], 'foods': foods,
                            'breakfast': 'breakfast' in meals, 'main': 'lunch' in meals or 'dinner' in meals,
                            'dishes': dishes, 'cuisine': json.loads(row['cuisine_type'] or '[]')})
    raw = raw_prices(folder / 'prices.parquet')
    names = sorted({f for r in recipes for f in r['foods']})
    index = {name: i for i, name in enumerate(names)}
    priced = [price_and_package(name, raw) for name in names]
    for recipe in recipes:
        recipe['cost'] = round(sum(w / 1000 * priced[index[f]][0] for f, w in recipe['foods'].items()), 2)
        recipe['foods'] = [[index[f], round(w, 1)] for f, w in recipe['foods'].items()]
    pool = {'nutrients': NUTRIENTS, 'foods': [{'name': n, 'price_kg': p, 'package': g} for n, (p, g, _) in zip(names, priced)],
            'recipes': recipes}
    (CACHE / 'pool.json').write_text(json.dumps(pool))

    print(f'{len(recipes)} recipes kept, dropped: {dict(dropped)}; {len(names)} ingredients, '
          f'{sum(p[2] for p in priced)} priced by Open Prices')
    print('breakfast', sum(r['breakfast'] for r in recipes), 'main', sum(r['main'] for r in recipes))
    for i, n in enumerate([*NUTRIENTS, 'cost', 'foods']):
        v = [r['nutrition'][i] if i < 6 else r['cost'] if i == 6 else len(r['foods']) for r in recipes]
        print(n, [round(q, 1) for q in statistics.quantiles(v, n=10)])
    print(collections.Counter(d for r in recipes for d in r['dishes']).most_common(12))


if __name__ == '__main__':
    main()
