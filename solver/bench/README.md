# Banc d'essai HiGHS / Choco

Compare HiGHS et Choco-Solver sur le modèle de menus complet, extensions futures comprises (voir
`docs/modele_solveur.typ`, section « Formulation PLNE et comparaison »). Rien ici n'est utilisé par l'application.

| Fichier | Rôle |
|---|---|
| `data/prepare.py` | télécharge les données publiques et produit `pool.json` |
| `instance.py` | format d'instance, générateur, vérificateur indépendant, force brute |
| `highs_solver.py`, `highs_lns.py` | modèle PLNE avec `highspy`, seul puis en recherche à voisinage large (LNS) |
| `choco/` | modèle PPC avec Choco (recherche aléatoire, guidée ou LNS) |
| `menu.mzn`, `to_minizinc.py` | le même modèle en MiniZinc |
| `cpsat_solver.py` | le modèle PLNE dans OR-Tools CP-SAT, comme témoin |
| `run.py`, `bench.py`, `report.py` | exécution avec échéance ferme, campagne, tableaux |
| `validate.py` | compare chaque modèle à la force brute |

## Installation

Tout s'installe hors du dépôt, dans `~/.cache/menu-bench` (variable `MENU_BENCH_CACHE`) :

```
python3 -m venv ~/.cache/menu-bench/venv
~/.cache/menu-bench/venv/bin/pip install highspy ortools numpy pyarrow
~/.cache/menu-bench/venv/bin/python data/prepare.py
../mvnw -f choco/pom.xml package
```

MiniZinc 2.11.1 se décompresse dans `~/.cache/menu-bench/minizinc`. Choco s'y ajoute avec
`java -jar choco-solver-6.0.5-light.jar --install-minizinc ~/.cache/menu-bench/choco`.

## Utilisation

```
python3 validate.py 40      # exactitude des modèles, sur de petites instances
python3 bench.py            # toute la campagne, environ 35 min ; ou bench.py real scale
python3 report.py           # tableaux Markdown
```

## Données

- Recettes : [datahiveai/recipes-with-nutrition](https://huggingface.co/datasets/datahiveai/recipes-with-nutrition),
  CC BY-NC 4.0, usage non commercial. Ne pas les ajouter au dépôt.
- Prix : [Open Prices](https://huggingface.co/datasets/openfoodfacts/open-prices), ODbL. Un prix absent est remplacé
  par un ordre de grandeur de sa famille de produits.
- Stocks, péremptions, notes et historique sont tirés au hasard avec une graine fixe.
