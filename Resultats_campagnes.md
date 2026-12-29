# Solveur de menus : compte rendu des campagnes HiGHS / Choco

## Conclusion

**Recommandation : garder Choco et sa recherche aléatoire, et ajouter un LNS derrière.** Le LNS (recherche à voisinage large) libère quelques repas du menu, les recalcule et garde le résultat s’il est meilleur.

- **Choco aléatoire seul** trouve toujours un menu valide, mais presque jamais un bon menu.
- **Choco + LNS** donne les meilleurs menus sur le modèle complet.
- **HiGHS + LNS** est le plus rapide sur la V1 et évite Java : très défendable si l’on renonce aux extensions.

## Modèles mathématiques

Les deux solveurs reçoivent les mêmes paramètres et le même objectif. Seules les variables et l’écriture des contraintes changent.

### Paramètres

Toutes ces valeurs sont connues avant le calcul.

| Paramètre | Définition |
| --- | --- |
| **Créneaux et choix** |  |
| S, H | ensemble des créneaux de repas, nombre de jours |
| S^libre ⊆ S | créneaux qui ne sont pas déjà fixés |
| j(s) | jour du créneau s |
| R | ensemble des recettes |
| D\_s | choix (recette r, portion q) permis au créneau s, après filtres |
| **Nutrition** |  |
| T\_p\[r, q\] | apport en nutriment p du choix (r, q) |
| I^dur, I^sou | bornes à respecter, bornes dont on pénalise l’écart |
| p\_i, J\_i | nutriment et jours concernés par la borne i |
| ℓ\_i, h\_i | minimum et maximum de la borne i |
| **Variété** |  |
| K | nombre maximal d’utilisations d’une recette |
| G | durée, en jours, d’une fenêtre sans répétition |
| S\_v, R\_v | créneaux et recettes visés par la règle de comptage v (exemple : poisson) |
| n\_v⁻, n\_v⁺ | nombre minimal et maximal de repas pour la règle v |
| **Budget, goûts, courses** |  |
| C\[r, q\], B | coût du choix (r, q), budget |
| g\_r | pénalité de goût et d’historique de la recette r |
| A, P ⊆ A | ingrédients, ingrédients en stock qui périment |
| a\_k\[r, q\] | quantité d’ingrédient k utilisée par le choix (r, q) |
| E\_k, L\_k, d\_k | stock, taille du paquet, jour de péremption de l’ingrédient k |
| **Poids** |  |
| γ\_i, λ | poids des termes de l’objectif, égaux à Γ·ω/σ arrondi |
| Γ, ω, σ | échelle commune, importance du critère, ordre de grandeur du critère (pour la nutrition, σ\_i est la borne elle-même) |

### Objectif

Le modèle complet minimise Z. Les grandeurs u, w, κ, z, m et ρ sont des variables, définies dans chaque modèle ; r(s) est la recette choisie au créneau s.

$$
\begin{aligned}
\min Z ={}& \sum_{i \in I^{\text{sou}}} \gamma_i (u_i + w_i) && \text{nutrition} \\
&+ \lambda^{\text{bud}} \kappa && \text{budget} \\
&+ \lambda^{\text{goût}} \sum_{s \in S^{\text{libre}}} g_{r(s)} && \text{goûts} \\
&+ \sum_{k \in A} \left( \lambda^{\text{art}} z_k + \lambda^{\text{paq}} m_k \right) && \text{courses} \\
&+ \sum_{k \in P} \lambda^{\text{per}}_k \rho_k && \text{péremption}
\end{aligned}
$$

La V1 ne garde que le terme de nutrition, avec une portion fixe.

### Modèle Choco (PPC)

#### Variables

Seules les c\_s sont décidées par la recherche ; les autres s’en déduisent.

| Variable | Domaine | Sens |
| --- | --- | --- |
| **c\_s** | D\_s | choix (recette, portion) du créneau s |
| x\_s | R | recette du créneau s, donc r(s) = x\_s |
| N\_i | entier ≥ 0 | total du nutriment p\_i sur les jours J\_i |
| u\_i, w\_i | entiers ≥ 0 | manque et excès par rapport à la borne souple i |
| κ | entier ≥ 0 | dépassement du budget |
| m\_k | entier ≥ 0 | nombre de paquets achetés de l’ingrédient k |
| z\_k | 0 ou 1 | 1 si l’ingrédient k est acheté |
| ρ\_k | entier ≥ 0 | quantité de l’ingrédient k perdue à la péremption |

Dans le code, m, z et ρ ne sont pas créées une par une : un composant dédié (`PropPantry`) calcule directement les coûts de courses et de péremption.

#### Contraintes

$$
\begin{aligned}
& x_s = \text{recette}(c_s) && \forall s \in S \\
& N_i = \sum_{s : j(s) \in J_i} T_{p_i}[c_s] && \forall i \\
& \ell_i \le N_i \le h_i && \forall i \in I^{\text{dur}} \\
& u_i = \max(0, \ell_i - N_i), \quad w_i = \max(0, N_i - h_i) && \forall i \in I^{\text{sou}} \\
& \text{Gcc} : \ |\{ s : x_s = r \}| \le K && \forall r \in R \\
& \text{AllDifferent}\left( x_s : t \le j(s) < t + G \right) && \forall t \in \{0, \dots, \max(0, H - G)\} \\
& \text{Among} : \ n_v^- \le |\{ s \in S_v : x_s \in R_v \}| \le n_v^+ && \forall v \\
& \kappa = \max\left(0, \textstyle\sum_s C[c_s] - B\right) \\
& m_k = \left\lceil \max\left(0, \textstyle\sum_s a_k[c_s] - E_k\right) / L_k \right\rceil && \forall k \in A \\
& z_k = 1 \Leftrightarrow m_k > 0 && \forall k \in A \\
& \rho_k = \max\left(0, E_k - \textstyle\sum_{s : j(s) \le d_k} a_k[c_s]\right) && \forall k \in P
\end{aligned}
$$

### Modèle HiGHS (PLNE)

#### Variables

| Variable | Domaine | Sens |
| --- | --- | --- |
| **x\_srq** | 0 ou 1 | 1 si le créneau s reçoit la recette r en portion q, pour (r, q) ∈ D\_s |
| u\_i, w\_i | réels ≥ 0 | manque et excès par rapport à la borne souple i |
| κ | réel ≥ 0 | dépassement du budget |
| m\_k | entier de 0 à m̄\_k | nombre de paquets achetés de l’ingrédient k |
| z\_k | 0 ou 1 | 1 si l’ingrédient k est acheté |
| ρ\_k | réel ≥ 0 | quantité de l’ingrédient k perdue à la péremption |

m̄\_k est un paramètre calculé : le nombre de paquets nécessaire dans le pire cas. N\_i n’est pas une variable ici, seulement une abréviation. Dans l’objectif, le terme de goût devient la somme des g\_r · x\_srq.

#### Contraintes

$$
\begin{aligned}
& \sum_{(r,q) \in D_s} x_{srq} = 1 && \forall s \in S \\
& N_i := \sum_{s : j(s) \in J_i} \sum_{r,q} T_{p_i}[r,q]\, x_{srq} && \forall i \\
& \ell_i \le N_i \le h_i && \forall i \in I^{\text{dur}} \\
& u_i \ge \ell_i - N_i, \quad w_i \ge N_i - h_i && \forall i \in I^{\text{sou}} \\
& \sum_{s,q} x_{srq} \le K && \forall r \in R \\
& \sum_{s : t \le j(s) < t + G} \sum_q x_{srq} \le 1 && \forall r \in R, \ \forall t \in \{0, \dots, \max(0, H - G)\} \\
& n_v^- \le \sum_{s \in S_v} \sum_{r \in R_v,\, q} x_{srq} \le n_v^+ && \forall v \\
& \kappa \ge \sum_{s,r,q} C[r,q]\, x_{srq} - B \\
& \sum_{s,r,q} a_k[r,q]\, x_{srq} \le E_k + L_k m_k && \forall k \in A \\
& m_k \le \overline{m}_k z_k && \forall k \in A \\
& \rho_k \ge E_k - \sum_{s : j(s) \le d_k} \sum_{r,q} a_k[r,q]\, x_{srq} && \forall k \in P
\end{aligned}
$$

À 14 jours, 3 repas, 2 000 recettes et 3 portions, on passe de 42 variables de choix pour Choco à 252 000 au plus pour HiGHS.

### Sous-problème du LNS

Chaque étape ajoute deux paramètres : c\*, le meilleur menu connu, et F ⊆ S, quelques créneaux à libérer, souvent du même jour.

#### Variables

Ce sont celles du modèle Choco ou HiGHS, mais seuls les choix des créneaux de F restent libres. Pour chacun, HiGHS ne considère que la recette actuelle et 20 autres tirées au hasard.

#### Contraintes ajoutées

$$
c_s = c^*_s \ \ \forall s \notin F, \qquad Z < Z(c^*)
$$

### Modèle des demandes impossibles

Quand aucun menu n’existe, on cherche quelles contraintes dures assouplir. Les bornes souples et l’objectif Z disparaissent. Un paramètre s’ajoute : π\_e, la priorité de la contrainte dure e.

#### Variables

| Variable | Domaine | Sens |
| --- | --- | --- |
| c\_s ou x\_srq | inchangé | choix du menu |
| β\_e | 0 ou 1 | 1 si la contrainte dure e est gardée |

#### Objectif et contraintes

$$
\max \sum_e \pi_e \beta_e \quad \text{avec} \quad \beta_e = 1 \Rightarrow e \text{ est respectée}
$$

HiGHS n’accepte que du linéaire : « total ≤ h » y devient la ligne suivante, où le paramètre M est le total dans le pire cas.

$$
\text{total} + (M - h)\, \beta_e \le M
$$

## Campagnes

| Campagne | Modèle | Arrêt |
| --- | --- | --- |
| Seuil | V1, puis complet | écart moyen ≤ 1 %, ou 10 s |
| Qualité | complet | 10 s |
| Taille | complet | 30 s |
| Effet des contraintes | complet, moins une famille à la fois | 10 s, ou 30 s sur la petite instance |
| Demandes impossibles | complet avec budget et protéines durs, puis explication | 10 s |

Les campagnes Seuil et Qualité portent sur 10 instances de 7 ou 14 jours, 1 ou 3 repas, 100 à 2 000 recettes. Les recettes ([recipes-with-nutrition](https://huggingface.co/datasets/datahiveai/recipes-with-nutrition)) et une partie des prix ([Open Prices](https://huggingface.co/datasets/openfoodfacts/open-prices)) sont réelles ; stocks, péremptions et notes sont générés. Un programme indépendant a réévalué chaque menu.

## Résultat au seuil de 1 %

C’est la mesure la plus proche de l’usage prévu : on s’arrête au premier menu assez bon, c’est-à-dire quand

$$
\frac{1}{|I^{\text{sou}}|} \sum_{i \in I^{\text{sou}}} \frac{u_i + w_i}{\sigma_i} \le 1\,\%
$$

| Recherche | V1 : seuil atteint | V1 : temps médian | Complet : seuil atteint | Complet : temps médian | Variété (complet) |
| --- | --- | --- | --- | --- | --- |
| Choco aléatoire (backend actuel) | 2/30 | 4,3 s | 0/50 | – | – |
| **Choco aléatoire + LNS** | 21/30 | 1,6 s | 25/50 | 3,0 s | 0,82 |
| Choco, meilleure de 40 recettes tirées + LNS | 21/30 | 0,8 s | 28/50 | 1,2 s | 0,79 |
| HiGHS + LNS | 21/30 | 0,3 s | 22/50 | 2,7 s | 0,82 |
| HiGHS seul | 3/30 | 7,9 s | non mesuré | non mesuré | non mesuré |

Le temps médian ne compte que les calculs qui atteignent le seuil. Variété : part des recettes qui changent d’une graine à l’autre, sur les instances où toutes les graines atteignent le seuil.

Les 9 échecs du LNS sur la V1 sont inévitables : HiGHS a prouvé que le seuil y est hors d’atteinte.

## Qualité après 10 secondes

Choco + LNS (meilleure de 40 recettes tirées) donne nettement les meilleurs menus. L’écart est mesuré sur Z, par rapport au meilleur menu trouvé pendant la campagne.

| Recherche | Menu valide | Écart médian | Pire écart | Variété | Mémoire max |
| --- | --- | --- | --- | --- | --- |
| **Choco + LNS** | 50/50 | 2 % | 12 % | 0,44 | 335 Mo |
| HiGHS + LNS | 50/50 | 22 % | 81 % | 0,65 | 102 Mo |
| HiGHS, 60 recettes par créneau | 45/50 | 210 % | 850 % | 0,72 | 155 Mo |
| Choco aléatoire (backend actuel) | 50/50 | 310 % | 1 229 % | 0,85 | 329 Mo |
| HiGHS seul | 3/20 | trop peu de menus | trop peu de menus | trop peu de menus | 452 Mo |
