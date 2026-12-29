% Full menu model, one source for every solver. Data written by to_minizinc.py; indices start at 1.
include "globals.mzn";

int: S;  int: R;  int: Q;  int: P;  int: H;  int: K;       % slots, recipes, portions, nutrients, days, ingredients
bool: explain;                                             % drop constraints instead of minimising the objective
array[1..S] of int: day;
array[1..S] of bool: fixed;
array[1..S] of set of int: choices;                        % (r - 1) * Q + q
array[1..Q] of int: portions;                              % tenths of a serving
array[1..P, 1..R] of int: nutrition;

int: N;                                                    % nutrition ranges
array[1..N] of 1..P: rNutrient;
array[1..N] of set of int: rDays;
array[1..N] of int: rLo;                                   % 0: none
array[1..N] of int: rHi;                                   % -1: none
array[1..N] of int: rWeight;                               % 0: hard
array[1..N] of int: rPriority;

int: maxRepeat;  int: minGap;                              % 0: none
int: C;
array[1..C] of set of int: cSlots;
array[1..C] of set of int: cRecipes;
array[1..C] of int: cLo;
array[1..C] of int: cHi;
array[1..C] of int: cPriority;

array[1..R] of int: cost;
int: budgetMax;  int: budgetWeight;                        % max -1: none, weight 0: hard
array[1..R] of int: taste;  int: tasteWeight;

int: U;                                                    % sparse ingredient uses, sorted by ingredient
array[1..U] of int: uRecipe;
array[1..U] of int: uGrams;
array[1..K] of set of int: usesOf;
array[1..K] of int: stock;
array[1..K] of int: package;
int: itemWeight;  int: packageWeight;                      % 0: no shopping
int: E;
array[1..E] of int: eIngredient;
array[1..E] of int: eDay;
array[1..E] of int: eWeight;

set of int: ALL = 1..R * Q;
function int: recipeOf(int: c) = (c - 1) div Q + 1;
function int: servedOf(int: c) = portions[(c - 1) mod Q + 1];
array[1..P, ALL] of int: T = array2d(1..P, ALL, [(nutrition[p, recipeOf(c)] * servedOf(c) + 5) div 10 | p in 1..P, c in ALL]);
array[ALL] of int: choiceRecipe = [recipeOf(c) | c in ALL];
array[ALL] of int: choiceCost = [cost[recipeOf(c)] * servedOf(c) | c in ALL];
array[ALL] of int: choiceTaste = [taste[recipeOf(c)] | c in ALL];

array[1..S] of var ALL: c;
array[1..S] of var 1..R: x;
constraint forall(s in 1..S)(c[s] in choices[s] /\ x[s] = choiceRecipe[c[s]]);

% --- nutrition
array[1..P, 1..H] of var int: total = array2d(1..P, 1..H,
    [sum(s in 1..S where day[s] = d)(T[p, c[s]]) | p in 1..P, d in 1..H]);
array[1..N] of var bool: keepRange;
% finite bounds matter: without them, the LP relaxations and the CP propagation start from nothing
array[1..P, 1..S] of int: Tmax = array2d(1..P, 1..S, [max(k in choices[s])(T[p, k]) | p in 1..P, s in 1..S]);
array[1..N] of int: rMax = [sum(s in 1..S where day[s] in rDays[i])(Tmax[rNutrient[i], s]) | i in 1..N];
array[1..N] of var 0..max([0] ++ rLo): under;
array[1..N] of var 0..max([0] ++ rMax): over;
constraint forall(i in 1..N)(under[i] <= rLo[i] /\ over[i] <= max(0, rMax[i] - max(0, rHi[i])));
constraint forall(i in 1..N)(
    let { var int: eaten = sum(d in rDays[i])(total[rNutrient[i], d]) } in
    if rWeight[i] = 0 then
        under[i] = 0 /\ over[i] = 0
        /\ if explain then keepRange[i] -> (eaten >= rLo[i] /\ (rHi[i] = -1 \/ eaten <= rHi[i]))
           else keepRange[i] /\ eaten >= rLo[i] /\ (rHi[i] = -1 \/ eaten <= rHi[i]) endif
    else
        keepRange[i] /\ (if explain \/ rLo[i] = 0 then under[i] = 0 else under[i] = max(0, rLo[i] - eaten) endif)
        /\ (if explain \/ rHi[i] = -1 then over[i] = 0 else over[i] = max(0, eaten - rHi[i]) endif)
    endif);

% --- variety
var bool: keepRepeat;  var bool: keepGap;
array[1..C] of var bool: keepCount;
array[1..R] of int: domains = [sum(s in 1..S)(bool2int(exists(q in 1..Q)((r - 1) * Q + q in choices[s]))) | r in 1..R];
array[int] of int: crowded = [r | r in 1..R where domains[r] > maxRepeat];
constraint if explain then forall(r in crowded)(keepRepeat -> count(x, r) <= maxRepeat)
    else keepRepeat /\ if maxRepeat = 1 then all_different(x)
         elseif length(crowded) > 0 then global_cardinality(x, crowded, [0 | r in crowded], [maxRepeat | r in crowded])
         else true endif endif;
constraint if minGap = 0 then keepGap else
    (if explain then true else keepGap endif)
    /\ forall(a in 1..max(1, H - minGap + 1))(
        let { array[int] of var int: window = [x[s] | s in 1..S where day[s] in a..a + minGap - 1] } in
        if explain then keepGap -> forall(i, j in index_set(window) where i < j)(window[i] != window[j])
        else all_different(window) endif) endif;
constraint forall(i in 1..C)(
    % among() would be natural, but the FlatZinc parser of Choco 6.0.5 rejects it when the count is a variable
    let { var 0..S: found = sum(s in cSlots[i])(bool2int(x[s] in cRecipes[i])) } in
    if explain then keepCount[i] -> (found >= cLo[i] /\ found <= cHi[i])
    else keepCount[i] /\ found >= cLo[i] /\ found <= cHi[i] endif);

% --- budget
var bool: keepBudget;
var 0..max(0, sum(s in 1..S)(max(k in choices[s])(choiceCost[k])) - budgetMax): overspent;
constraint if budgetMax = -1 then keepBudget /\ overspent = 0 else
    let { var int: spent = sum(s in 1..S)(choiceCost[c[s]]) } in
    if budgetWeight = 0 then overspent = 0 /\ (if explain then keepBudget -> spent <= budgetMax
                                               else keepBudget /\ spent <= budgetMax endif)
    else keepBudget /\ (if explain then overspent = 0 else overspent = max(0, spent - budgetMax) endif) endif endif;

% --- shopping and expiry
array[1..S] of set of int: domRecipes = [{recipeOf(k) | k in choices[s]} | s in 1..S];
function var int: used(int: k, set of int: slots) =
    sum(s in slots, u in usesOf[k] where uRecipe[u] in domRecipes[s])(
        sum(q in 1..Q where (uRecipe[u] - 1) * Q + q in choices[s])(
            uGrams[u] * portions[q] * bool2int(c[s] = (uRecipe[u] - 1) * Q + q)));
function int: most(int: k) =
    sum(s in 1..S)(max([0] ++ [uGrams[u] * portions[q] | u in usesOf[k], q in 1..Q
                               where (uRecipe[u] - 1) * Q + q in choices[s]]));
array[1..K] of int: top = [if explain \/ itemWeight = 0 then 0 else most(k) endif | k in 1..K];
array[int] of int: BUY = [k | k in 1..K where top[k] > stock[k]];
array[int] of int: maxBought = [(top[k] - stock[k] + package[k] - 1) div package[k] | k in BUY];
array[index_set(BUY)] of var 0..max([0] ++ maxBought): bought;
array[index_set(BUY)] of var 0..1: buy;
constraint forall(i in index_set(BUY))(
    bought[i] <= maxBought[i] /\ bought[i] <= maxBought[i] * buy[i]
    /\ used(BUY[i], 1..S) <= stock[BUY[i]] + package[BUY[i]] * bought[i]);
array[1..E] of var 0..max([0] ++ [stock[k] | k in eIngredient]): lost;
constraint forall(i in 1..E)(
    if explain then lost[i] = 0
    else lost[i] <= stock[eIngredient[i]]
         /\ lost[i] >= stock[eIngredient[i]] - used(eIngredient[i], {s | s in 1..S where day[s] <= eDay[i]}) endif);

% --- objective
% the generator keeps the objective below 2^31: say so, Choco and Chuffed read 32-bit bounds
var -100000..2000000000: objective = if explain then
        - sum(i in 1..N where rWeight[i] = 0)(rPriority[i] * keepRange[i]) - sum(i in 1..C)(cPriority[i] * keepCount[i])
        - 5 * keepRepeat - (if minGap > 0 then 2 * keepGap else 0 endif)
        - (if budgetMax >= 0 /\ budgetWeight = 0 then 4 * keepBudget else 0 endif)
    else
        sum(i in 1..N)(rWeight[i] * (under[i] + over[i])) + budgetWeight * overspent
        + sum(s in 1..S where not fixed[s])(tasteWeight * choiceTaste[c[s]])
        + sum(i in index_set(BUY))(itemWeight * buy[i] + packageWeight * bought[i])
        + sum(i in 1..E)(eWeight[i] * lost[i]) endif;

ann: valueChoice;                                          % Chuffed does not draw random values
solve :: int_search(c, first_fail, valueChoice) minimize objective;
output ["{\"c\": \(c), \"claimed\": \(objective)}"];
