# AGENTS.md

Notes pour les agents travaillant sur ce dépôt (Tandoor Recipes).

## Auto Planner : algorithme de planification

Fonctionnalité « Auto Planner » : générer automatiquement un planning de repas à partir de recettes choisies au hasard.

### Vue d'ensemble

- **Interface** : `vue3/src/components/dialogs/AutoPlanDialog.vue`
- **Serveur** : `AutoPlanViewSet` dans `cookbook/views/api.py` (méthode `create`)
- **Sérialiseur** : `AutoMealPlanSerializer` dans `cookbook/serializer.py`
- **Route** : `router.register(r'auto-plan', api.AutoPlanViewSet, basename='auto-plan')` dans `cookbook/urls.py`
- **Endpoint** : `POST /api/auto-plan/`

### Paramètres d'entrée

| Champ | Type | Rôle |
|---|---|---|
| `start_date` | datetime | Premier jour du planning |
| `end_date` | datetime | Dernier jour du planning |
| `meal_type_id` | int | Type de repas à planifier (petit-déjeuner, déjeuner, etc.) |
| `keywords` | liste d'int | Mots-clés de filtrage (optionnel, défaut `[]`) |
| `keyword_mode` | `and` ou `or` | Logique de combinaison des mots-clés (défaut `and`) |
| `servings` | décimal | Nombre de portions appliqué à chaque repas |
| `shared` | liste d'utilisateurs | Présent dans le sérialiseur, **sans effet** : le traitement est commenté dans la vue |
| `addshopping` | bool | Ajouter les recettes à la liste de courses |

### Étapes de l'algorithme

1. **Limitation de la durée**
   ```python
   days = min((end_date - start_date).days + 1, 14)
   ```
   Le planning est plafonné à 14 jours. Au-delà, les jours supplémentaires sont ignorés sans avertissement.

2. **Constitution du pool de recettes**
   - Recettes de l'espace courant (`space=request.space`), avec `internal=True`.
   - Visibilité : recettes publiques (`private=False`), ou privées créées par l'utilisateur (`created_by`) ou partagées avec lui (`shared`).
   - Si `keywords` n'est pas vide, filtrage via `RecipeSearch` avec `keywords_and` ou `keywords_or` selon `keyword_mode`.
   - Dédoublonnage : `.values('id', 'name').distinct()`.

3. **Tirage aléatoire**
   ```python
   recipes = list(recipes.order_by('?')[:days])
   ```
   `order_by('?')` demande un ordre aléatoire à la base de données. On conserve au plus `days` recettes distinctes.
   - Si le pool est vide, la vue renvoie une erreur 400 `No recipes found.`.

4. **Affectation cyclique aux jours**
   ```python
   recipe = recipes[i % len(recipes)]
   ```
   Le jour `i` reçoit la recette d'indice `i` modulo le nombre de recettes :
   - si le pool a au moins `days` recettes, toutes les recettes sont distinctes ;
   - sinon, la liste repart du début (répétitions : A, B, C, A, B…).

5. **Création des repas**
   - Un `MealPlan` par jour, avec `recipe_id`, `servings`, `meal_type_id`, `created_by`, `space`, `note=''`, `from_date = to_date = jour`.
   - Si le type de repas a une heure (`meal_type.time`), elle est combinée à la date du jour.
   - Insertion en une fois via `MealPlan.objects.bulk_create`.

6. **Liste de courses (optionnelle)**
   - Si `addshopping` est vrai : `RecipeShoppingEditor(request).create(mealplan=m, servings=servings)` pour chaque repas.
   - Sinon : envoi manuel du signal `post_save` pour chaque repas.

### Ce que l'algorithme ne fait pas

- Pas de score : ni note, ni date de dernière cuisson, ni fréquence de consommation.
- Pas d'équilibre nutritionnel ni de variété par rapport aux semaines précédentes.
- Ne tient pas compte des repas déjà planifiés : il peut placer une recette sur un jour déjà occupé.
- Pas de distinction par catégorie de plat (entrée, plat, dessert) hors filtre par mot-clé.

### Interface : valeurs par défaut

Dans `AutoPlanDialog.vue` (`initializeRequest`) :
- `servings` : 1 ;
- plage de dates : de demain à aujourd'hui + 7 jours ;
- `addshopping` : valeur de la préférence utilisateur `mealplanAutoaddShopping` ;
- mots-clés vides, mode `and`.

À la soumission, `startDate` et `endDate` sont pris respectivement au premier et au dernier jour sélectionnés dans le sélecteur de dates.

### Documentation externe

`docs/contribute/related.md` liste des projets externes liés à Tandoor. Ils n'existent pas dans ce dépôt et ne doivent pas être confondus avec l'Auto Planner décrit ci-dessus :

- **Ligne 36 : [smilerz/tandoor-menu-generator](https://github.com/smilerz/tandoor-menu-generator)** : outil Python en ligne de commande. Il sélectionne `choices` recettes sous contraintes (mots-clés, aliments, livres, notes, dates de cuisson ou de création) avec le solveur PuLP/CBC (`solver.py`). L'aléa vient d'une fonction objectif à poids aléatoires. Il peut créer les `MealPlan` dans Tandoor et générer un menu imprimable à partir d'un modèle SVG.
- **Ligne 42 : automatisation avec profils** (règles sur la note, les livres, les tags, les recettes récemment cuisinées) : projet externe, à identifier avant toute référence.
