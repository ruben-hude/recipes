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
#let v-ecart = V1         // min_gap
#let v-comptage = V1      // keyword_count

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

*Écart et comptage.* `technical_doc.md` les classe dans les objectifs ultérieurs, mais le contrat JSON
2.0, le compilateur, le vérificateur et le solveur Choco les prennent déjà en charge.

= Paramètres <sec-parametres>

Toutes ces valeurs sont connues avant la résolution. Les variables sont définies à part, dans la section
« Variables » de chaque modèle.

#let groupe(texte) = table.cell(colspan: 2, fill: luma(245))[*#texte*]
#table(
  columns: (auto, 1fr),
  inset: 6pt,
  stroke: 0.5pt + luma(180),
  fill: (_, y) => if y == 0 { luma(235) },
  table.header([*Paramètre*], [*Définition*]),
  groupe[Créneaux et recettes #V1],
  [$H$, $J = {0, ..., H-1}$], [nombre de jours ($1 <= H <= 14$) et ensemble des jours],
  [$S = S^"lib" union.sq S^"fix"$], [créneaux libres et créneaux fixés (existants ou verrouillés)],
  [$jour(s)$, $S_d = {s in S : jour(s) = d}$], [jour du créneau $s$, créneaux du jour $d$],
  [$R$], [univers des recettes candidates, indexées à partir de 0],
  [$D_s subset.eq R$], [recettes permises au créneau $s$ après filtrage, @sec-domaines],
  [$q_s$], [nombre de portions du créneau $s$],
  groupe[Nutrition #V1],
  [$P$], [nutriments visés par au moins une borne],
  [$t_(p,r)$], [apport en nutriment $p$ d'une portion de la recette $r$],
  [$T_(s,p)[r]$], [apport entier de la recette $r$ servie au créneau $s$, @eq-table],
  [$o_(d,p) >= 0$], [apport constant du jour $d$ ; le compilateur envoie actuellement 0],
  [$I = I^"dur" union.sq I^"sou"$], [bornes nutritionnelles strictes et souples],
  [$p_i$, $J_i$], [nutriment et jours concernés par la borne $i$],
  [$ell_i, h_i$], [minimum et maximum de la borne $i$ (l'un des deux peut être absent)],
  groupe[Variété #V1],
  [$K >= 1$], [nombre maximal d'occurrences d'une recette (défaut : 1)],
  [$G >= 2$], [nombre minimal de jours entre deux occurrences, @sec-ecart],
  [$S_v$, $R_v$], [créneaux et recettes visés par la règle de comptage $v$, @sec-comptage],
  [$n_v^-, n_v^+$], [nombre minimal et maximal de repas pour la règle $v$],
  groupe[Objectif et arrêt #V1],
  [$gamma_i$], [poids entier de la borne souple $i$, @eq-poids],
  [$Gamma$, $omega$, $sigma$], [échelle commune, importance d'un critère, ordre de grandeur de ce critère],
  [$Z^"tol"$], [seuil d'arrêt de la recherche, @sec-recherche],
  groupe[Extensions #Futur],
  [$Y_s$], [portions permises au créneau $s$, @sec-portions],
  [$C_s [r]$, $B$], [coût de la recette $r$ au créneau $s$, budget],
  [$g_(s,r)$], [pénalité de goût et d'historique],
  [$A$, $A^"per" subset.eq A$], [ingrédients, ingrédients en stock qui périment],
  [$a_(s,k)[r]$], [quantité de l'ingrédient $k$ utilisée par la recette $r$ au créneau $s$],
  [$E_k$, $L_k$, $d_k$], [stock, taille du paquet et jour de péremption de l'ingrédient $k$],
  [$lambda$], [poids des critères ajoutés, @sec-combine],
  [$pi_e$], [priorité de la contrainte stricte $e$, @sec-explication],
)

Les apports sont convertis en entiers avec un facteur 10, portions comprises :
$ T_(s,p)[r] = arrondi(10 dot q_s dot t_(p,r)). $ <eq-table>
Les bornes $ell_i$ et $h_i$ sont multipliées par le même facteur. Elles portent donc sur le
*total des portions servies*, et non sur l'apport d'une personne.

= Variables #V1 <sec-variables>

Seules les $x_s$ sont décidées par la recherche. Les autres variables s'en déduisent.

#table(
  columns: (auto, auto, 1fr),
  inset: 6pt,
  stroke: 0.5pt + luma(180),
  fill: (_, y) => if y == 0 { luma(235) },
  table.header([*Variable*], [*Domaine*], [*Sens*]),
  [*$x_s$*, $s in S$], [$D_s$], [recette du créneau $s$ (décision)],
  [$n_(s,p)$, $s in S, p in P$], [$NN$], [apport du créneau $s$ en nutriment $p$],
  [$N_(d,p)$, $d in J, p in P$], [$NN$], [apport total du jour $d$ en nutriment $p$],
  [$N_i$, $i in I$], [$NN$], [apport total visé par la borne $i$],
  [$u_i, w_i$, $i in I^"sou"$], [$NN$], [manque et excès par rapport à la borne souple $i$],
)

= Calcul des domaines #V1 <sec-domaines>

Les domaines $D_s$ sont calculés avant la résolution.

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

= Contraintes de la version initiale #V1

== Apports nutritionnels #V1 <sec-nutrition>

La contrainte $Element$ relie la recette choisie à son apport :
$ Element(x_s, T_(s,p), n_(s,p)) quad <==> quad n_(s,p) = T_(s,p)[x_s],
  quad forall s in S, p in P. $ <eq-element>
Les totaux journaliers s'en déduisent :
$ N_(d,p) = o_(d,p) + sum_(s in S_d) n_(s,p), quad forall d in J, p in P. $ <eq-total>

== Bornes nutritionnelles #V1 <sec-bornes>

Une borne $i$ porte sur un jour ($J_i = {d}$) ou sur la période ($J_i = J$). Son total est
$ N_i = sum_(d in J_i) N_(d, p_i). $
Une borne demandée « par jour » crée une borne $i$ pour chaque jour.

*Borne stricte* ($i in I^"dur"$) :
$ ell_i <= N_i <= h_i. $ <eq-dur>

*Borne souple* ($i in I^"sou"$, cas par défaut) :
$ u_i = max(0, ell_i - N_i), quad w_i = max(0, N_i - h_i). $ <eq-souple>

Si $ell_i$ est absent, l'inégalité correspondante disparaît et $u_i = 0$. De même pour $h_i$ et $w_i$.

== Répétition maximale #v-repetition <sec-repetition>

Chaque recette apparaît au plus $K$ fois, créneaux fixés compris :
$ Gcc((x_s)_(s in S), R, ("occ"_r)_(r in R)), quad 0 <= "occ"_r <= K quad forall r in R, $ <eq-gcc>
où $"occ"_r = |{s in S : x_s = r}|$. Pour $K = 1$, valeur par défaut, cela revient à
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
    & N_i = sum_(d in J_i) N_(d,p_i) && forall i in I \
    & ell_i <= N_i <= h_i && forall i in I^"dur" \
    & u_i = max(0, ell_i - N_i), quad w_i = max(0, N_i - h_i) quad && forall i in I^"sou" \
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

= Extensions

Les deux premières extensions sont déjà implémentées. Chaque extension s'ajoute au modèle V1 sans en
modifier les contraintes, sauf les portions variables, qui remplacent l'@eq-element. Les formulations des sections @sec-portions[] à @sec-explication[] sont des
propositions : elles ne sont implémentées que dans les modèles comparés par `solver/bench/`, @sec-plne, pas encore
dans l'application.

== Écart minimal entre répétitions #v-ecart <sec-ecart>

Deux occurrences d'une même recette sont séparées d'au moins $G >= 2$ jours :
$ x_s = x_(s') ==> |jour(s) - jour(s')| >= G, quad forall s, s' in S, s != s'. $
Forme globale, sur des fenêtres glissantes de $G$ jours :
$ AllDiff({x_s : t <= jour(s) < t + G}), quad forall t in {0, ..., max(0, H - G)}. $ <eq-ecart>
Cette contrainte n'a d'effet que si $K >= 2$.

== Nombre de repas par mot-clé #v-comptage <sec-comptage>

Pour chaque règle $v$, portant sur les créneaux $S_v$ (un jour ou la période, créneaux fixés compris)
et les recettes $R_v$ associées aux mots-clés :
$ Among(n_v^-, n_v^+, (x_s)_(s in S_v), R_v) quad <==> quad
  n_v^- <= |{s in S_v : x_s in R_v}| <= n_v^+. $ <eq-among>
Exemple : au moins 2 repas « poisson » sur la période.

== Portions variables #Futur <sec-portions>

*Variable ajoutée :* $y_s in Y_s$, la portion du créneau $s$, elle aussi décidée par la recherche, où $Y_s$ est un ensemble fini (par exemple
${1, 1.5, 2}$, indexé par des entiers). La table reçoit une seconde dimension :
$ n_(s,p) = T'_p [x_s, y_s], quad T'_p [r, q] = arrondi(10 dot q dot t_(p,r)). $
Cette relation s'exprime par un $Element$ 2D ou une contrainte $"Table"(x_s, y_s, n_(s,p))$.

== Budget #Futur <sec-budget>

Le coût $C_s [r]$ est un entier, portions comprises. En version stricte :
$ sum_(s in S) C_s [x_s] <= B. $
*Variable ajoutée* en version souple : $kappa in NN$, le dépassement du budget, qui rejoint l'objectif, @sec-combine :
$ kappa = max(0, sum_(s in S) C_s [x_s] - B). $

== Goûts et historique #Futur <sec-gouts>

La pénalité $g_(s,r) >= 0$ combine note, fréquence et date de dernière cuisson. Son total
rejoint l'objectif, @sec-combine :
$ sum_(s in S^"lib") g_(s, x_s). $
Pour interdire les recettes cuisinées depuis moins de $delta$ jours, un filtre de domaine suffit :
$ D_s <- D_s without {r : "dernière"(r) > "date"(s) - delta}, quad forall s in S^"lib". $

== Liste de courses #Futur <sec-courses>

*Variables ajoutées*, pour chaque ingrédient $k in A$ : $U_k in NN$, la quantité utilisée ; $m_k in NN$, le nombre de
paquets achetés ; $z_k in {0, 1}$, qui vaut 1 si l'ingrédient est acheté.
$ U_k = sum_(s in S) a_(s,k)[x_s], quad m_k = ceil(max(0, U_k - E_k) \/ L_k), quad z_k = 1 <==> m_k > 0,
  quad forall k in A. $ <eq-courses>
Le nombre d'articles $sum_k z_k$ et le nombre de paquets $sum_k m_k$ rejoignent l'objectif, @sec-combine.

== Dates de péremption #Futur <sec-peremption>

Le stock $E_k$ d'un ingrédient $k in A^"per"$ est à utiliser au plus tard le jour $d_k$.
*Variable ajoutée :* $rho_k in NN$, la quantité perdue, qui rejoint l'objectif, @sec-combine :
$ rho_k = max(0, E_k - sum_(s in S : jour(s) <= d_k) a_(s,k)[x_s]), quad forall k in A^"per". $
Plusieurs lots d'un même ingrédient demanderaient une variable d'affectation par lot.

== Objectif combiné #Futur <sec-combine>

Les nouveaux critères s'ajoutent aux écarts nutritionnels dans une seule somme pondérée :
$ min_x Z, quad Z = Z_1 + lambda^"bud" kappa + lambda^"goût" sum_(s in S^"lib") g_(s, x_s)
  + sum_(k in A) (lambda^"art" z_k + lambda^"paq" m_k) + sum_(k in A^"per") lambda_k^"per" rho_k. $ <eq-combine>
Un ordre strict entre critères serait trop rigide : dès que les bornes ne peuvent pas toutes être
respectées, deux menus ont très rarement les mêmes écarts nutritionnels, et les critères suivants ne
joueraient presque jamais. La somme autorise au contraire un
compromis, par exemple un léger écart nutritionnel pour un menu plus apprécié.

*Poids.* Ils suivent la normalisation de l'@eq-poids, avec $omega$ l'importance choisie par
l'utilisateur et $sigma$ l'ordre de grandeur du critère (le budget $B$, par exemple) :
$ lambda = max(1, arrondi(Gamma dot omega / sigma)). $
Le majorant de $Z$ doit lui aussi tenir dans l'entier maximal du solveur.

*Condition d'arrêt.* Le seuil de l'@eq-arret suppose un objectif proche de 0, ce qui n'est plus vrai avec ces
critères. Il faudra le redéfinir, par exemple par un écart relatif à la borne inférieure de $Z$.

== Explication des infaisabilités #Futur <sec-explication>

*Variable ajoutée :* $beta_e in {0, 1}$ pour chaque contrainte stricte relâchable $e in cal(E)$, qui vaut 1 si la
contrainte est gardée. Les bornes souples et l'objectif $Z$ disparaissent :
$ max sum_(e in cal(E)) pi_e beta_e, quad beta_e = 1 ==> e "est respectée", quad forall e in cal(E). $
C'est un _Max-CSP_ pondéré par les priorités $pi_e$. Les contraintes telles que $beta_e = 0$ sont celles
à assouplir pour obtenir un menu. Un sous-ensemble minimal de contraintes incompatibles (MUS) donnerait
une explication plus précise.

= Formulation PLNE et comparaison <sec-plne>

Cette section réécrit le modèle complet, extensions comprises, en programmation linéaire en nombres
entiers (PLNE), la forme attendue par HiGHS. Les deux formulations sont implémentées dans `solver/bench/`.

== Paramètres ajoutés

Avec les portions variables, un choix est un couple (recette, portion). Les paramètres de la @sec-parametres
sont donc indexés par $(r, q)$ au lieu de $(s, r)$.

#table(
  columns: (auto, 1fr),
  inset: 6pt,
  stroke: 0.5pt + luma(180),
  fill: (_, y) => if y == 0 { luma(235) },
  table.header([*Paramètre*], [*Définition*]),
  [$Q$], [ensemble des portions possibles],
  [$D_s^Q = D_s times Y_s$], [choix permis au créneau $s$],
  [$T_p [r, q]$, $C[r, q]$, $a_k [r, q]$], [apport, coût et quantité d'ingrédient $k$ du choix $(r, q)$],
  [$overline(m)_k$], [nombre de paquets de l'ingrédient $k$ nécessaire dans le pire cas],
)

== Variables

En PPC, la décision tient dans une variable entière par créneau, $c_s in D_s^Q$, dont se déduisent la recette $x_s$
et toutes les autres variables. En PLNE, elle demande une binaire par choix :

#table(
  columns: (auto, auto, 1fr),
  inset: 6pt,
  stroke: 0.5pt + luma(180),
  fill: (_, y) => if y == 0 { luma(235) },
  table.header([*Variable*], [*Domaine*], [*Sens*]),
  [*$x_(s,r,q)$*, $(r, q) in D_s^Q$], [${0, 1}$], [1 si le créneau $s$ reçoit la recette $r$ en portion $q$ (décision)],
  [$u_i, w_i$, $i in I^"sou"$], [réels $>= 0$], [manque et excès par rapport à la borne souple $i$],
  [$kappa$], [réel $>= 0$], [dépassement du budget],
  [$m_k$, $k in A$], [${0, ..., overline(m)_k}$], [nombre de paquets achetés de l'ingrédient $k$],
  [$z_k$, $k in A$], [${0, 1}$], [1 si l'ingrédient $k$ est acheté],
  [$rho_k$, $k in A^"per"$], [réel $>= 0$], [quantité de l'ingrédient $k$ perdue à la péremption],
)

Seuls $x$, $z$ et $m$ doivent être entiers : les autres prennent leur valeur exacte à l'optimum, car l'objectif les
pousse vers le bas. $N_i$ n'est pas une variable ici, seulement une abréviation.

== Contraintes

$ sum_((r, q) in D_s^Q) x_(s,r,q) = 1 quad & forall s in S \
  N_i := sum_(s : jour(s) in J_i) sum_(r,q) T_(p_i) [r, q] x_(s,r,q) quad & forall i in I \
  ell_i <= N_i <= h_i quad & forall i in I^"dur" \
  u_i >= ell_i - N_i, quad w_i >= N_i - h_i quad & forall i in I^"sou" \
  sum_(s in S) sum_q x_(s,r,q) <= K quad & forall r in R \
  sum_(s : t <= jour(s) < t + G) sum_q x_(s,r,q) <= 1 quad & forall r in R, t in {0, ..., max(0, H - G)} \
  n_v^- <= sum_(s in S_v) sum_(r in R_v, q) x_(s,r,q) <= n_v^+ quad & forall v \
  kappa >= sum_(s,r,q) C[r, q] x_(s,r,q) - B quad & \
  sum_(s,r,q) a_k [r, q] x_(s,r,q) <= E_k + L_k m_k, quad m_k <= overline(m)_k z_k quad & forall k in A \
  rho_k >= E_k - sum_(s : jour(s) <= d_k) sum_(r,q) a_k [r, q] x_(s,r,q) quad & forall k in A^"per" $ <eq-plne>
L'objectif est la somme pondérée
de l'@eq-combine, où le terme de goût devient $sum_(s in S^"lib") sum_(r,q) g_(s,r) x_(s,r,q)$.

*Explication des infaisabilités.* Chaque contrainte relâchable $e$ reçoit $beta_e in {0, 1}$. Une borne
$"total" <= h$ devient $"total" + (overline("total") - h) beta_e <= overline("total")$, et une borne
$"total" >= ell$ devient $"total" >= ell beta_e$, sans constante arbitraire puisque les totaux sont positifs.

== Nature et taille des contraintes

$n = |S|$ créneaux, $|R|$ recettes, $|Q|$ portions, $|A|$ ingrédients. « Linéarisable » : linéaire une fois les
binaires $x_(s,r,q)$ introduites.

#table(
  columns: (1.25fr, 1.35fr, 1.35fr, 1.1fr),
  inset: 5pt,
  stroke: 0.5pt + luma(180),
  fill: (_, y) => if y == 0 { luma(235) },
  table.header([*Contrainte*], [*PPC*], [*PLNE*], [*Nature*]),
  [Choix du repas], [$n$ entiers, domaine $<= |R| |Q|$], [$n |R| |Q|$ binaires, $n$ lignes], [linéarisable],
  [Apports et bornes], [$n |P|$ $Element$, sommes], [$|I|$ lignes denses], [linéarisable],
  [Écarts souples], [$max$], [2 inégalités], [linéarisable (minimisés)],
  [Répétition maximale], [1 $Gcc$], [$<= |R|$ lignes], [linéarisable],
  [Écart minimal], [$H - G + 1$ $AllDiff$], [$<= |R| (H - G + 1)$ lignes], [linéarisable],
  [Comptage], [$Among$], [1 ou 2 lignes], [linéarisable],
  [Portions variables], [$Element$ sur $(r, q)$], [binaires $times |Q|$], [linéarisable],
  [Budget], [$n$ $Element$, 1 somme], [1 ligne], [linéarisable],
  [Goûts], [$n$ $Element$], [coût de $x$, aucune ligne], [linéaire],
  [Historique], [filtre des domaines], [filtre des domaines], [hors modèle],
  [Courses et paquets], [$n |A|$ $Element$, ou propagateur dédié], [$2|A|$ lignes, $2|A|$ entiers], [linéarisable, big-M faible],
  [Péremption], [comme les courses], [1 ligne par ingrédient], [linéarisable],
  [Explication], [implications], [$beta_e$, big-M], [linéarisable, big-M],
)

*Pire cas des plafonds actuels*, 14 jours, 3 repas, 2 000 recettes, 3 portions : 42 variables de domaine
$<= 6 thin 000$ en PPC, contre $42 times 2 thin 000 times 3 = 252 thin 000$ binaires en PLNE. Sur une instance réelle de cette
taille, où un petit-déjeuner ne puise que dans les petits-déjeuners, il reste environ 140 000 colonnes,
30 000 lignes et 3,7 millions de coefficients non nuls.

== Ce que dit l'analyse seule, sans les mesures

- *Aucune contrainte n'est hors de portée d'un des deux outils.* Aucune n'est réellement non linéaire :
  tout produit fait intervenir une constante ou un choix fini. L'expressivité ne départage pas HiGHS et Choco.
- *Contre la PLNE :* la taille du modèle croît avec $|R| |Q|$, et les relaxations des courses et des écarts souples
  sont faibles : une fraction de paquet suffit à la relaxation là où le menu en paie un entier.
- *Contre la PPC :* les contraintes globales portent sur la variété, qui est facile ici (peu de créneaux, beaucoup
  de recettes). La difficulté est dans l'objectif, une somme de nombreux termes que la propagation borne
  mal. Choco trouvera vite des menus, mais ne prouvera presque jamais l'optimalité.
- *Courses :* la forme PPC directe demande $n |A|$ contraintes $Element$, soit environ 80 000 pour 1 900 ingrédients. Un
  propagateur dédié, qui ne parcourt que les ingrédients des repas choisis, l'évite.
- *Entiers 32 bits de Choco :* le majorant de l'objectif doit rester sous $2^31$. Les poids le permettent aux plafonds
  actuels, mais plus au-delà d'environ 28 jours, 5 repas et 20 000 recettes. HiGHS calcule en flottants et n'a pas cette limite.
- *Variété :* un tirage aléatoire des valeurs est natif en PPC. En PLNE, il faut l'ajouter autour du solveur
  (coûts bruités, recettes échantillonnées ou recherche à voisinage large).

Les mesures et la décision sont dans `technical_doc.md`, section « Solver choice ».

= Correspondance avec le code

Chemins relatifs à `cookbook/helper/menu_planner/`.

#table(
  columns: (1.3fr, 1.6fr),
  inset: 6pt,
  stroke: 0.5pt + luma(180),
  fill: (_, y) => if y == 0 { luma(235) },
  table.header([*Modèle*], [*Code*]),
  [Filtres et échantillonnage, @eq-domaine], [`service.py` : `plan_menu`],
  [$R^"vis"$, $M_f$ et $t_(p,r)$], [`candidates.py`],
  [Tables $T$, @eq-table], [`compiler.py` : `compile_problem`, champ `tables`],
  [Poids $gamma_i$, @eq-poids], [`compiler.py` : `_gammas`],
  [Seuil d'arrêt $Z^"tol"$, @eq-arret], [`compiler.py` : `STOP_TOLERANCE`, champ `objective.stop_at`],
  [Totaux, écarts et objectif, @eq-total à @eq-objectif], [`contract.py` : `evaluate`],
  [@eq-gcc, @eq-ecart et @eq-among], [`contract.py` : `_variety_violations`],
  [Modèle complet, @sec-plne], [hors de ce dossier : `solver/bench/`, `highs_solver.py`, `FullMenu.java` et `menu.mzn`],
  [Modèle Choco et recherche, @sec-recherche], [`solver/` : `MenuSolver.java`, appelé par `backends/choco.py`],
)
