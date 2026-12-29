"""Instance JSON to MiniZinc data."""


def _sets(sets):
    return '[' + ', '.join('{' + ','.join(map(str, s)) + '}' if s else '{}' for s in sets) + ']'


def convert(inst, explain=False, value_choice='indomain_random'):
    slots, q = inst['slots'], len(inst['portions'])
    ranges, counts = inst['ranges'], inst['counts']
    uses = {}
    for r, items in enumerate(inst['usage']):
        for k, grams in items:
            uses.setdefault(k, []).append((r + 1, grams))
    flat, spans = [], []
    for k in range(len(inst['stock'])):
        spans.append(range(len(flat) + 1, len(flat) + 1 + len(uses.get(k, []))))
        flat += uses.get(k, [])
    budget, taste, shopping = inst['budget'], inst['taste'], inst['shopping']
    data = {
        'S': len(slots), 'R': len(inst['cost']), 'Q': q, 'P': len(inst['nutrition']), 'H': inst['horizon'],
        'K': len(inst['stock']), 'explain': str(explain).lower(), 'valueChoice': value_choice,
        'day': [s['day'] + 1 for s in slots],
        'fixed': '[' + ','.join(str(s['fixed']).lower() for s in slots) + ']',
        'choices': _sets([[r * q + p + 1 for r in s['domain'] for p in s['portions']] for s in slots]),
        'portions': inst['portions'],
        'nutrition': f"array2d(1..{len(inst['nutrition'])}, 1..{len(inst['cost'])}, {[v for row in inst['nutrition'] for v in row]})",
        'N': len(ranges), 'rNutrient': [r['nutrient'] + 1 for r in ranges],
        'rDays': _sets([[d + 1 for d in r['days']] for r in ranges]), 'rLo': [r['lo'] or 0 for r in ranges],
        'rHi': [-1 if r['hi'] is None else r['hi'] for r in ranges], 'rWeight': [r['weight'] or 0 for r in ranges],
        'rPriority': [r['priority'] for r in ranges],
        'maxRepeat': inst['max_repeat'], 'minGap': inst['min_gap'] or 0,
        'C': len(counts), 'cSlots': _sets([[s + 1 for s in c['slots']] for c in counts]),
        'cRecipes': _sets([[r + 1 for r in c['recipes']] for c in counts]), 'cLo': [c['lo'] for c in counts],
        'cHi': [c['hi'] for c in counts], 'cPriority': [c['priority'] for c in counts],
        'cost': inst['cost'], 'budgetMax': budget['max'] if budget else -1, 'budgetWeight': (budget or {}).get('weight') or 0,
        'taste': taste['cost'] if taste else [0] * len(inst['cost']), 'tasteWeight': taste['weight'] if taste else 0,
        'U': len(flat), 'uRecipe': [r for r, _ in flat], 'uGrams': [g for _, g in flat],
        'usesOf': '[' + ', '.join(f'{s.start}..{s.stop - 1}' for s in spans) + ']',
        'stock': inst['stock'], 'package': inst['package'],
        'itemWeight': shopping['item'] if shopping else 0, 'packageWeight': shopping['package'] if shopping else 0,
        'E': len(inst['expiry']), 'eIngredient': [e['ingredient'] + 1 for e in inst['expiry']],
        'eDay': [e['day'] + 1 for e in inst['expiry']], 'eWeight': [e['weight'] for e in inst['expiry']],
    }
    return ''.join(f'{k} = {v};\n' for k, v in data.items())


def menu(solution, inst):
    q = len(inst['portions'])
    return [[(c - 1) // q, (c - 1) % q] for c in solution['c']]
