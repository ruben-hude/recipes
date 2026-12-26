<template>
    <v-dialog max-width="800px" :activator="props.activator" v-model="dialog">
        <v-card :loading="loading">
            <v-closable-card-title v-model="dialog" :title="$t('Menu_Solver')" icon="fa-solid fa-wand-magic-sparkles"></v-closable-card-title>

            <v-card-text>
                <v-form>
                    <v-date-input :label="$t('Date')"
                                  multiple="range"
                                  v-model="dateRangeValue"
                                  :first-day-of-week="useUserPreferenceStore().deviceSettings.mealplan_startingDayOfWeek"
                                  prepend-icon=""
                                  prepend-inner-icon="$calendar"
                    ></v-date-input>

                    <v-model-select model="MealType" v-model="mealTypeId" :return-object="false" :label="$t('Meal_Type')"></v-model-select>
                    <v-number-input :label="$t('Servings')" v-model="servings"></v-number-input>

                    <v-model-select model="Keyword" v-model="includeKeywordIds" multiple chips :return-object="false" :label="$t('Include_Keywords')"></v-model-select>
                    <v-btn-toggle v-model="includeMode" mandatory divided border class="mb-2">
                        <v-btn value="and">AND</v-btn>
                        <v-btn value="or">OR</v-btn>
                    </v-btn-toggle>
                    <v-model-select model="Keyword" v-model="excludeKeywordIds" multiple chips :return-object="false" :label="$t('Exclude_Keywords')"></v-model-select>

                    <v-model-select model="PropertyType" v-model="nutrition.propertyTypeId" :return-object="false" :label="$t('Nutrition')"></v-model-select>
                    <div class="d-flex ga-2">
                        <v-number-input :label="$t('Min')" v-model="nutrition.min" :disabled="!nutrition.propertyTypeId"></v-number-input>
                        <v-number-input :label="$t('Max')" v-model="nutrition.max" :disabled="!nutrition.propertyTypeId"></v-number-input>
                    </div>
                    <v-checkbox v-model="nutrition.perDay" :label="$t('Per_Day')" hide-details></v-checkbox>

                    <v-number-input :label="$t('Max_Repeat')" v-model="maxRepeat" :min="1"></v-number-input>
                </v-form>

                <v-alert v-if="errorMessage" type="error" variant="tonal" class="mt-2">{{ errorMessage }}</v-alert>

                <div v-if="result" class="mt-4">
                    <div class="text-subtitle-1">{{ $t('Status') }}: {{ result.status }}</div>
                    <v-alert v-for="warning in result.warnings" :key="warning" type="warning" variant="tonal" density="compact" class="mt-1">{{ warning }}</v-alert>
                    <v-table density="compact" v-if="result.meals.length">
                        <thead>
                        <tr>
                            <th>{{ $t('Date') }}</th>
                            <th>{{ $t('Recipe') }}</th>
                            <th>{{ $t('Source') }}</th>
                        </tr>
                        </thead>
                        <tbody>
                        <tr v-for="meal in result.meals" :key="meal.date + meal.meal_type_id">
                            <td>{{ meal.date }}</td>
                            <td>{{ meal.recipe_name }}</td>
                            <td>{{ meal.source }}</td>
                        </tr>
                        </tbody>
                    </v-table>
                    <div v-for="deviation in result.deviations.filter(d => d.under > 0 || d.over > 0)" :key="deviation.target + deviation.date" class="text-caption">
                        {{ deviation.date || $t('Period') }}: {{ $t('Deviation') }} −{{ deviation.under }} / +{{ deviation.over }}
                    </div>
                </div>
            </v-card-text>
            <v-card-actions>
                <v-btn @click="dialog = false">{{ $t('Cancel') }}</v-btn>
                <v-spacer></v-spacer>
                <v-btn :disabled="!canApply" color="create" prepend-icon="fa-solid fa-check" @click="applyMenu()" :loading="loading">{{ $t('Apply') }}</v-btn>
                <v-btn color="primary" prepend-icon="fa-solid fa-wand-magic-sparkles" @click="proposeMenu()" :loading="loading">{{ $t('Propose') }}</v-btn>
            </v-card-actions>
        </v-card>
    </v-dialog>
</template>

<script setup lang="ts">

import VClosableCardTitle from "@/components/dialogs/VClosableCardTitle.vue";
import VModelSelect from "@/components/inputs/VModelSelect.vue";
import {VDateInput} from 'vuetify/labs/VDateInput'
import {computed, ref} from "vue";
import {useI18n} from "vue-i18n";
import {DateTime} from "luxon";
import {useDjangoUrls} from "@/composables/useDjangoUrls.ts";
import {getCookie} from "@/utils/cookie";
import {useUserPreferenceStore} from "@/stores/UserPreferenceStore.ts";
import {useMealPlanStore} from "@/stores/MealPlanStore.ts";
import {PreparedMessage, useMessageStore, ErrorMessageType} from "@/stores/MessageStore.ts";

interface SolverMeal {
    date: string
    meal_type_id: number
    recipe_id: number
    recipe_name: string
    servings: number
    source: 'existing' | 'locked' | 'generated'
}

interface SolverResult {
    status: string
    meals: SolverMeal[]
    warnings: string[]
    deviations: { target: number, date: string | null, under: number, over: number, period: string }[]
}

const {t} = useI18n()
const {getDjangoUrl} = useDjangoUrls()

const props = defineProps({
    activator: {type: String, default: 'parent'},
})

const dialog = defineModel<boolean>({default: false})
const loading = ref(false)
const errorMessage = ref('')
const result = ref<SolverResult | null>(null)

const dateRangeValue = ref([] as Date[])
const mealTypeId = ref<number | null>(null)
const servings = ref(1)
const includeKeywordIds = ref([] as number[])
const includeMode = ref('and')
const excludeKeywordIds = ref([] as number[])
const nutrition = ref({propertyTypeId: null as number | null, min: null as number | null, max: null as number | null, perDay: true})
const maxRepeat = ref(1)

const canApply = computed(() => !!result.value && result.value.meals.some(m => m.source === 'generated'))

/**
 * build the request body from the form (plan_menu in cookbook/helper/menu_planner/service.py)
 */
function buildRequest() {
    const dates = dateRangeValue.value
    const constraints: object[] = [
        {type: 'max_repeat', max: maxRepeat.value},
    ]
    if (includeKeywordIds.value.length) {
        constraints.push({type: 'keyword_include', keywords: includeKeywordIds.value, mode: includeMode.value})
    }
    if (excludeKeywordIds.value.length) {
        constraints.push({type: 'keyword_exclude', keywords: excludeKeywordIds.value, mode: 'or'})
    }
    if (nutrition.value.propertyTypeId && (nutrition.value.min !== null || nutrition.value.max !== null)) {
        constraints.push({
            type: 'nutrition',
            property_type_id: nutrition.value.propertyTypeId,
            period: nutrition.value.perDay ? 'day' : 'plan',
            min: nutrition.value.min,
            max: nutrition.value.max,
        })
    }
    return {
        start_date: DateTime.fromJSDate(dates[0]).toISODate(),
        end_date: DateTime.fromJSDate(dates[dates.length - 1]).toISODate(),
        slots: [{meal_type_id: mealTypeId.value, servings: servings.value}],
        constraints: constraints,
    }
}

function postJson(path: string, body: object) {
    return fetch(getDjangoUrl(path), {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-CSRFToken': getCookie('csrftoken')},
        body: JSON.stringify(body),
    }).then(async r => {
        const json = await r.json()
        if (!r.ok) {
            throw new Error(json.msg ?? JSON.stringify(json))
        }
        return json
    })
}

/**
 * ask the solver for a menu, nothing is written
 */
function proposeMenu() {
    if (!mealTypeId.value || dateRangeValue.value.length === 0) {
        errorMessage.value = t('Solver_Select_Period_And_Meal')
        return
    }
    loading.value = true
    errorMessage.value = ''
    postJson('api/meal-plan-solver/', buildRequest()).then((r: any) => {
        result.value = {
            status: r.status,
            warnings: r.warnings,
            deviations: r.deviations.map((d: any) => ({target: d.target, date: d.date, under: d.under, over: d.over, period: d.period})),
            meals: r.meals.map((m: any) => ({date: m.date, meal_type_id: m.meal_type_id, recipe_id: m.recipe_id, recipe_name: m.recipe_name, servings: m.servings, source: m.source})),
        }
    }).catch(err => {
        result.value = null
        errorMessage.value = err.message
    }).finally(() => {
        loading.value = false
    })
}

/**
 * persist the generated meals only, existing and locked meals stay as they are
 */
function applyMenu() {
    if (!result.value) return
    loading.value = true
    const assignments = result.value.meals.filter(m => m.source === 'generated').map(m => ({
        date: m.date,
        meal_type_id: m.meal_type_id,
        recipe_id: m.recipe_id,
        servings: m.servings,
    }))
    postJson('api/meal-plan-solver/apply/', {assignments: assignments, addshopping: false}).then(() => {
        dialog.value = false
        result.value = null
        useMealPlanStore().refreshLastUpdatedPeriod()
        useMessageStore().addPreparedMessage(PreparedMessage.CREATE_SUCCESS)
    }).catch(err => {
        useMessageStore().addError(ErrorMessageType.CREATE_ERROR, err)
    }).finally(() => {
        loading.value = false
    })
}

</script>
