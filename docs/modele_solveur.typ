// Modèle mathématique du solveur de menus (PPC).
// Compilation : typst compile docs/modele_solveur.typ

#set document(title: "Solveur de menus : modèle PPC")
#set page(paper: "a4", margin: 2cm, numbering: "1 / 1")
#set text(lang: "fr", size: 10.5pt)
#set par(justify: true)
#set heading(numbering: "1.1", supplement: [section])
#set math.equation(numbering: "(1)", supplement: [éq.])
#show heading: set block(above: 1.4em, below: 0.8em)

// ---------- Versions : changer une étiquette ici la change dans tout le document ----------
#let etiquette(texte, couleur) = box(
  fill: couleur.lighten(85%), stroke: 0.5pt + couleur, radius: 2pt,
  inset: (x: 4pt), outset: (y: 2.5pt),
  text(size: 0.8em, weight: "bold", fill: couleur.darken(20%), texte),
)
#let V1 = etiquette("V1", rgb("#1b7f4b"))
#let Futur = etiquette("FUTUR", rgb("#b35900"))

#let v-repetition = V1    // max_repeat
#let v-ecart = Futur      // min_gap
#let v-comptage = Futur   // keyword_count

// ---------- Notations ----------
#let AllDiff = math.op("AllDifferent")
#let Element = math.op("Element")
#let Among = math.op("Among")
#let Gcc = math.op("GlobalCardinality")
#let arrondi = math.op("arrondi")
#let jour = math.op("jour")

#align(center)[
  #text(size: 17pt, weight: "bold")[Solveur de menus : modèle PPC]
  #v(0.2em)
  Formulation en programmation par contraintes, version initiale et extensions
]
#v(0.8em)

Le solveur affecte une recette à chaque créneau de repas d'une période d'au plus 14 jours.
Le problème est un _problème d'optimisation sous contraintes_ (COP) $(X, D, C, Z)$ : variables,
domaines finis, contraintes, objectif. Toutes les grandeurs sont entières.

- #V1 : version initiale.
- #Futur : version ultérieure.

= Vue d'ensemble

#table(
  columns: (1fr, auto, 1.5fr),
  inset: 6pt,
  stroke: 0.5pt + luma(180),
  fill: (_, y) => if y == 0 { luma(235) },
  table.header([*Élément*], [*Version*], [*Forme PPC*]),
  [Filtres par mots-clés], V1, [réduction des domaines, @sec-domaines],
  [Repas existants ou verrouillés], V1, [domaines réduits à une valeur, @sec-domaines],
  [Apports nutritionnels], V1, [$Element$ et sommes, @sec-nutrition],
  [Bornes nutritionnelles strictes ou souples], V1, [inégalités, variables d'écart, @sec-bornes],
  [Répétition maximale], v-repetition, [$Gcc$, @sec-repetition],
  [Objectif], V1, [somme pondérée des écarts, @sec-objectif],
  [Variété des menus], V1, [recherche aléatoire et seuil d'arrêt, @sec-recherche],
  [Écart minimal entre répétitions], v-ecart, [$AllDiff$ sur fenêtres glissantes, @sec-ecart],
  [Nombre de repas par mot-clé], v-comptage, [$Among$, @sec-comptage],
  [Portions variables], Futur, [nouvelles variables, $Element$ 2D, @sec-portions],
  [Budget], Futur, [$Element$ et somme, @sec-budget],
  [Goûts et historique], Futur, [critère d'objectif, @sec-gouts],
  [Liste de courses], Futur, [booléens canalisés, @sec-courses],
  [Dates de péremption], Futur, [consommation cumulée, @sec-peremption],
  [Objectif combiné], Futur, [somme pondérée des critères, @sec-combine],
  [Explication des infaisabilités], Futur, [réification, Max-CSP, @sec-explication],
)

*Écart et comptage.* `technical_doc.md` les classe dans les objectifs ultérieurs, d'où leur
étiquette. Le contrat JSON 2.0, le compilateur et le vérificateur les prennent pourtant déjà en
charge : un solveur V1 doit les respecter ou refuser l'instance.

= Données #V1

#table(
  columns: (auto, 1fr),
  inset: 6pt,
  stroke: 0.5pt + luma(180),
  fill: (_, y) => if y == 0 { luma(235) },
  table.header([*Notation*], [*Signification*]),
  [$H$, $J = {0, ..., H-1}$], [nombre de jours ($1 <= H <= 14$) et ensemble des jours],
  [$R$], [univers des recettes candidates, indexées à partir de 0],
  [$P$], [nutriments visés par au moins une borne],
  [$S = S^"lib" union.sq S^"fix"$], [créneaux libres et créneaux fixés (existants ou verrouillés)],
  [$S_d = {s in S : jour(s) = d}$], [créneaux du jour $d$],
  [$q_s$], [nombre de portions du créneau $s$],
  [$v_(p,r)$], [apport en nutriment $p$ d'une portion de la recette $r$],
  [$o_(d,p) >= 0$], [apport constant du jour $d$ ; le compilateur envoie actuellement 0],
  [$I$], [bornes nutritionnelles ; $i in I$ porte sur le nutriment $p_i$ et les jours $J_i$],
  [$ell_i, h_i$], [minimum et maximum de la borne $i$ (l'un des deux peut être absent)],
  [$gamma_i$], [poids entier de la borne souple $i$],
  [$K >= 1$], [nombre maximal d'occurrences d'une recette (défaut : 1)],
  [$Z^"tol"$], [seuil d'arrêt de la recherche, @sec-recherche],
)

Les apports sont convertis en entiers avec un facteur 10, portions comprises :
$ T_(s,p)[r] = arrondi(10 dot q_s dot v_(p,r)). $ <eq-table>
Les bornes $ell_i$ et $h_i$ sont multipliées par le même facteur. Elles portent donc sur le
*total des portions servies*, et non sur l'apport d'une personne.

= Variables et domaines #V1 <sec-domaines>

Une seule famille de variables de décision : la recette de chaque créneau.
$ x_s in D_s subset.eq R, quad forall s in S. $

*Créneaux fixés.* Leur domaine contient une seule valeur, la recette $r_s$ déjà choisie :
$ D_s = {r_s}, quad forall s in S^"fix". $

*Créneaux libres.* Les filtres s'appliquent avant la résolution. Soit $F_s$ les filtres dont la
portée (tous les créneaux, un type de repas ou un jour) couvre $s$, et $M_f$ les recettes
correspondant aux mots-clés du filtre $f$ :
$ D_s = R^"cand" inter R^"nut" inter inter.big_(f in F_s) A_f,
  quad A_f = cases(
    M_f & "si" f "inclut",
    R^"vis" without M_f & "si" f "exclut",
  ) quad forall s in S^"lib". $ <eq-domaine>

- $R^"vis"$ : recettes visibles par l'utilisateur.
- $R^"cand" subset.eq R^"vis"$ : recettes gardées après échantillonnage, si le nombre de candidates
  dépasse la limite. L'optimalité est alors relative à cet échantillon.
- $R^"nut"$ : recettes dont l'apport est connu pour tout $p in P$.

Si $D_s = emptyset$ pour un créneau libre, le problème est infaisable et le solveur n'est pas appelé.

*Cas particuliers.* Une recette fixée dont l'apport est inconnu compte pour 0. Un repas existant sans
recette occupe sa case sans créer de variable.

*Variables auxiliaires*, toutes déterminées par les $x_s$ :

- $n_(s,p)$ : apport du créneau $s$ en nutriment $p$ ;
- $N_(d,p)$ : apport total du jour $d$ ;
- $u_i, w_i >= 0$ : manque et excès par rapport à la borne souple $i$.

= Contraintes de la version initiale #V1

== Apports nutritionnels #V1 <sec-nutrition>

La contrainte $Element$ relie la recette choisie à son apport :
$ Element(x_s, T_(s,p), n_(s,p)) quad <==> quad n_(s,p) = T_(s,p)[x_s],
  quad forall s in S, p in P. $ <eq-element>
Les totaux journaliers s'en déduisent :
$ N_(d,p) = o_(d,p) + sum_(s in S_d) n_(s,p), quad forall d in J, p in P. $ <eq-total>

== Bornes nutritionnelles #V1 <sec-bornes>

Une borne $i$ porte sur un jour ($J_i = {d}$) ou sur la période ($J_i = J$). Son total est
$ Q_i = sum_(d in J_i) N_(d, p_i). $
Une borne demandée « par jour » crée une borne $i$ pour chaque jour.

*Borne stricte* ($i in I^"dur"$) :
$ ell_i <= Q_i <= h_i. $ <eq-dur>

*Borne souple* ($i in I^"sou"$, cas par défaut) :
$ u_i = max(0, ell_i - Q_i), quad w_i = max(0, Q_i - h_i). $ <eq-souple>

Si $ell_i$ est absent, l'inégalité correspondante disparaît et $u_i = 0$. De même pour $h_i$ et $w_i$.

== Répétition maximale #v-repetition <sec-repetition>

Chaque recette apparaît au plus $K$ fois, créneaux fixés compris :
$ Gcc((x_s)_(s in S), R, (c_r)_(r in R)), quad 0 <= c_r <= K quad forall r in R, $ <eq-gcc>
où $c_r = |{s in S : x_s = r}|$. Pour $K = 1$, valeur par défaut, cela revient à
$ AllDiff((x_s)_(s in S)). $

*Conséquence.* Si les repas existants contiennent déjà une recette plus de $K$ fois, le
problème est infaisable quels que soient les créneaux libres.

== Objectif #V1 <sec-objectif>

On minimise la somme pondérée des écarts nutritionnels :
$ min_x Z_1, quad Z_1 = sum_(i in I^"sou") gamma_i (u_i + w_i). $ <eq-objectif>

Le modèle ne contient aucun terme aléatoire. La variété des menus vient de la stratégie de
recherche, @sec-recherche.

*Poids.* Pour comparer des calories et des grammes, chaque écart est rapporté à l'ordre de grandeur
de sa borne. Avec $omega_i$ le poids choisi par l'utilisateur :
$ gamma_i = max(1, arrondi(Gamma dot omega_i / sigma_i)), quad
  sigma_i = max(1, |ell_i|, |h_i|). $ <eq-poids>
$Gamma$ est la plus grande valeur parmi $10^5, 10^4, ..., 1$ pour laquelle le majorant de $Z_1$ tient
dans l'entier maximal du solveur ($2^31 - 1$) :
$ sum_(i in I^"sou") gamma_i dot max(|ell_i|, |h_i|, sum_(s in S) max_(r in R) T_(s,p_i)[r])
  <= "max_int". $

== Modèle V1 complet #V1

#block(stroke: 0.7pt + rgb("#1b7f4b"), radius: 3pt, inset: 10pt, width: 100%, breakable: false)[
  #set math.equation(numbering: none)
  $ min_x quad & sum_(i in I^"sou") gamma_i (u_i + w_i) \
    "s.c." quad
    & Element(x_s, T_(s,p), n_(s,p)) && forall s in S, p in P \
    & N_(d,p) = o_(d,p) + sum_(s in S_d) n_(s,p) && forall d in J, p in P \
    & Q_i = sum_(d in J_i) N_(d,p_i) && forall i in I \
    & ell_i <= Q_i <= h_i && forall i in I^"dur" \
    & u_i = max(0, ell_i - Q_i), quad w_i = max(0, Q_i - h_i) quad && forall i in I^"sou" \
    & |{s in S : x_s = r}| <= K && forall r in R \
    & x_s in D_s && forall s in S $
]

= Stratégie de recherche #V1 <sec-recherche>

La stratégie ne change pas l'ensemble des solutions, seulement l'ordre dans lequel le solveur les
découvre. C'est elle qui évite de proposer toujours le même menu.

- *Choix du créneau* : le créneau non affecté dont le domaine est le plus petit (_first-fail_).
- *Choix de la recette* : une valeur tirée au hasard dans $D_s$, selon une graine. Django en tire une
  nouvelle à chaque demande, sauf si le client en fournit une, et la renvoie avec le menu.

Avec Choco-Solver, le solveur retenu :
```java
Search.intVarSearch(new FirstFail(model), new IntDomainRandom(seed), x)
```

*Condition d'arrêt.* La recherche s'arrête dès qu'un menu est assez bon :
$ Z_1 <= Z^"tol", quad Z^"tol" = arrondi(tau dot Gamma dot |I^"sou"|), quad tau = 1 %. $ <eq-arret>
Pour des poids $omega_i = 1$, cela correspond à un écart relatif moyen d'environ $tau$ par borne souple.
Cette moyenne n'empêche pas l'écart de se concentrer sur une seule borne. Si le seuil n'est jamais
atteint, la recherche continue jusqu'à la preuve d'optimalité ou la limite de temps. Sans ce seuil,
des bornes serrées ramèneraient presque toujours le même menu.

*Statut.* Un arrêt sur le seuil donne `FEASIBLE`, sauf si l'optimalité est prouvée, par exemple
lorsque $Z_1 = 0$.

*Limites.* Le tirage n'est pas uniforme parmi les menus acceptables. Une graine ne reproduit un menu
qu'avec la même version du solveur et le même nombre de threads, et si la limite de temps n'est pas
atteinte.

= Extensions des versions futures #Futur

Chaque extension s'ajoute au modèle V1 sans en modifier les contraintes, sauf les portions
variables, qui remplacent l'@eq-element. Les formulations des sections @sec-portions[] à @sec-explication[] sont des
propositions : rien n'est encore implémenté.

== Écart minimal entre répétitions #v-ecart <sec-ecart>

Deux occurrences d'une même recette sont séparées d'au moins $G >= 2$ jours :
$ x_s = x_t ==> |jour(s) - jour(t)| >= G, quad forall s, t in S, s != t. $
Forme globale, sur des fenêtres glissantes de $G$ jours :
$ AllDiff({x_s : a <= jour(s) < a + G}), quad forall a in {0, ..., max(0, H - G)}. $ <eq-ecart>
Cette contrainte n'a d'effet que si $K >= 2$.

== Nombre de repas par mot-clé #v-comptage <sec-comptage>

Pour chaque règle $c$, portant sur les créneaux $S_c$ (un jour ou la période, créneaux fixés compris)
et les recettes $M_c$ associées aux mots-clés :
$ Among(m_c^-, m_c^+, (x_s)_(s in S_c), M_c) quad <==> quad
  m_c^- <= |{s in S_c : x_s in M_c}| <= m_c^+. $ <eq-among>
Exemple : au moins 2 repas « poisson » sur la période.

== Portions variables #Futur <sec-portions>

Les portions deviennent une décision $y_s in Y_s$, où $Y_s$ est un ensemble fini (par exemple
${1, 1.5, 2}$, indexé par des entiers). La table reçoit une seconde dimension :
$ n_(s,p) = T'_p [x_s, y_s], quad T'_p [r, q] = arrondi(10 dot q dot v_(p,r)). $
Cette relation s'exprime par un $Element$ 2D ou une contrainte $"Table"(x_s, y_s, n_(s,p))$.

== Budget #Futur <sec-budget>

Avec $C_s [r]$ le coût entier de la recette $r$ pour les portions de $s$, et $B$ le budget :
$ kappa_s = C_s [x_s], quad sum_(s in S) kappa_s <= B. $
En version souple, l'excès $Z_"budget" = max(0, sum_(s in S) kappa_s - B)$ rejoint l'objectif, @sec-combine.

== Goûts et historique #Futur <sec-gouts>

Un coût de préférence $g_(s,r) >= 0$ combine note, fréquence et date de dernière cuisson. Son total
rejoint l'objectif, @sec-combine :
$ Z_"goût" = sum_(s in S^"lib") g_(s, x_s). $
Pour interdire les recettes cuisinées depuis moins de $delta$ jours, un filtre de domaine suffit :
$ D_s <- D_s without {r : "dernière"(r) > "date"(s) - delta}, quad forall s in S^"lib". $

== Liste de courses #Futur <sec-courses>

Soit $A$ les ingrédients et $a_(s,k)[r]$ la quantité de l'ingrédient $k$ utilisée par la recette $r$
dans le créneau $s$. La quantité totale et le booléen d'achat, avec un stock $E_k$, sont :
$ U_k = sum_(s in S) a_(s,k)[x_s], quad z_k = 1 <==> U_k > E_k, quad forall k in A. $ <eq-courses>
Le nombre d'ingrédients à acheter, $Z_"courses" = sum_(k in A) z_k$, rejoint l'objectif, @sec-combine. Pour des paquets de taille $L_k$,
le nombre de paquets est $ceil(max(0, U_k - E_k) \/ L_k)$.

== Dates de péremption #Futur <sec-peremption>

Un ingrédient en stock $k$ a une quantité $E_k$, à utiliser au plus tard le jour $e_k$. La quantité
perdue est
$ rho_k = max(0, E_k - sum_(s in S : jour(s) <= e_k) a_(s,k)[x_s]), quad forall k in A, $
et $Z_"perte" = sum_(k in A) mu_k rho_k$ rejoint l'objectif, $mu_k$ étant le poids de l'ingrédient. Plusieurs lots
d'un même ingrédient demanderaient une variable d'affectation par lot.

== Objectif combiné #Futur <sec-combine>

Les nouveaux critères s'ajoutent aux écarts nutritionnels dans une seule somme pondérée :
$ min_x Z, quad Z = Z_1 + sum_(j in {"budget", "goût", "courses", "perte"}) lambda_j Z_j. $ <eq-combine>
Un ordre strict entre critères serait trop rigide : dès que les bornes ne peuvent pas toutes être
respectées, deux menus ont très rarement les mêmes écarts nutritionnels, et les critères suivants ne
joueraient presque jamais. La somme autorise au contraire un
compromis, par exemple un léger écart nutritionnel pour un menu plus apprécié.

*Poids.* Ils suivent la normalisation de l'@eq-poids, avec $omega_j$ l'importance choisie par
l'utilisateur et $sigma_j$ l'ordre de grandeur du critère (le budget $B$, par exemple) :
$ lambda_j = max(1, arrondi(Gamma dot omega_j / sigma_j)). $
Le majorant de $Z$ doit lui aussi tenir dans l'entier maximal du solveur.

*Condition d'arrêt.* Le seuil de l'@eq-arret suppose un objectif proche de 0, ce qui n'est plus vrai avec ces
critères. Il faudra le redéfinir, par exemple par un écart relatif à la borne inférieure de $Z$.

== Explication des infaisabilités #Futur <sec-explication>

Chaque contrainte stricte relâchable $c in C^"rel"$ reçoit un booléen $beta_c$ :
$ beta_c = 1 ==> c, quad max sum_(c in C^"rel") pi_c beta_c. $
C'est un _Max-CSP_ pondéré par les priorités $pi_c$. Les contraintes telles que $beta_c = 0$ sont celles
à assouplir pour obtenir un menu. Un sous-ensemble minimal de contraintes incompatibles (MUS) donnerait
une explication plus précise.

= Correspondance avec le code

Chemins relatifs à `cookbook/helper/menu_planner/`.

#table(
  columns: (1.3fr, 1.6fr),
  inset: 6pt,
  stroke: 0.5pt + luma(180),
  fill: (_, y) => if y == 0 { luma(235) },
  table.header([*Modèle*], [*Code*]),
  [Filtres et échantillonnage, @eq-domaine], [`service.py` : `plan_menu`],
  [$R^"vis"$, $M_f$ et $v_(p,r)$], [`candidates.py`],
  [Tables $T$, @eq-table], [`compiler.py` : `compile_problem`, champ `tables`],
  [Poids $gamma_i$, @eq-poids], [`compiler.py` : `_gammas`],
  [Seuil d'arrêt $Z^"tol"$, @eq-arret], [`compiler.py` : `STOP_TOLERANCE`, champ `objective.stop_at`],
  [Totaux, écarts et objectif, @eq-total à @eq-objectif], [`contract.py` : `evaluate`],
  [@eq-gcc, @eq-ecart et @eq-among], [`contract.py` : `_variety_violations`],
)
