from decimal import Decimal

from drf_spectacular.utils import PolymorphicProxySerializer, extend_schema_field
from rest_framework import serializers

from cookbook.helper.menu_planner.contract import MAX_HORIZON_DAYS

DEFAULT_TIME_LIMIT_S = 10
MAX_TIME_LIMIT_S = 60
DEFAULT_MAX_CANDIDATES = 1000
MAX_CANDIDATES_LIMIT = 2000
MAX_SEED = 2**31 - 1


class ScopeSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=['all', 'meal_type', 'day'], default='all')
    meal_type_id = serializers.IntegerField(required=False, allow_null=True)
    date = serializers.DateField(required=False, allow_null=True)

    def validate(self, attrs):
        if attrs['kind'] == 'meal_type' and not attrs.get('meal_type_id'):
            raise serializers.ValidationError({'meal_type_id': 'required for scope kind meal_type'})
        if attrs['kind'] == 'day' and not attrs.get('date'):
            raise serializers.ValidationError({'date': 'required for scope kind day'})
        return attrs


class KeywordFilterSerializer(serializers.Serializer):
    keywords = serializers.ListField(child=serializers.IntegerField(), min_length=1)
    mode = serializers.ChoiceField(choices=['and', 'or'], default='or')
    scope = ScopeSerializer(required=False, default=dict)


class KeywordIncludeSerializer(KeywordFilterSerializer):
    type = serializers.ChoiceField(choices=['keyword_include'])


class KeywordExcludeSerializer(KeywordFilterSerializer):
    type = serializers.ChoiceField(choices=['keyword_exclude'])


class KeywordCountSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=['keyword_count'])
    keywords = serializers.ListField(child=serializers.IntegerField(), min_length=1)
    mode = serializers.ChoiceField(choices=['and', 'or'], default='or')
    period = serializers.ChoiceField(choices=['day', 'plan'], default='plan')
    min = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    max = serializers.IntegerField(min_value=0, required=False, allow_null=True)

    def validate(self, attrs):
        if attrs.get('min') is None and attrs.get('max') is None:
            raise serializers.ValidationError('min or max is required')
        if None not in (attrs.get('min'), attrs.get('max')) and attrs['min'] > attrs['max']:
            raise serializers.ValidationError('min must be lower than or equal to max')
        return attrs


class NutritionSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=['nutrition'])
    property_type_id = serializers.IntegerField()
    period = serializers.ChoiceField(choices=['day', 'plan'], default='day')
    min = serializers.DecimalField(max_digits=12, decimal_places=4, required=False, allow_null=True)
    max = serializers.DecimalField(max_digits=12, decimal_places=4, required=False, allow_null=True)
    weight = serializers.IntegerField(min_value=1, default=1)
    hard = serializers.BooleanField(default=False)

    def validate(self, attrs):
        if attrs.get('min') is None and attrs.get('max') is None:
            raise serializers.ValidationError('min or max is required')
        if None not in (attrs.get('min'), attrs.get('max')) and attrs['min'] > attrs['max']:
            raise serializers.ValidationError('min must be lower than or equal to max')
        return attrs


class MaxRepeatSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=['max_repeat'])
    max = serializers.IntegerField(min_value=1, default=1)


class MinGapSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=['min_gap'])
    days = serializers.IntegerField(min_value=2)


CONSTRAINT_SERIALIZERS = {
    'keyword_include': KeywordIncludeSerializer,
    'keyword_exclude': KeywordExcludeSerializer,
    'keyword_count': KeywordCountSerializer,
    'nutrition': NutritionSerializer,
    'max_repeat': MaxRepeatSerializer,
    'min_gap': MinGapSerializer,
}


@extend_schema_field(PolymorphicProxySerializer(
    component_name='MealPlanSolverConstraint',
    serializers=[cls() for cls in CONSTRAINT_SERIALIZERS.values()],
    resource_type_field_name='type',
))
class ConstraintField(serializers.Field):
    """Discriminated union on `type`: each value is validated by its own serializer."""

    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError('expected an object')
        serializer_class = CONSTRAINT_SERIALIZERS.get(data.get('type'))
        if serializer_class is None:
            raise serializers.ValidationError({'type': f'expected one of {", ".join(CONSTRAINT_SERIALIZERS)}'})
        serializer = serializer_class(data=data)
        serializer.is_valid(raise_exception=True)
        return {'type': data['type'], **serializer.validated_data}

    def to_representation(self, value):
        return value


class MealSlotSerializer(serializers.Serializer):
    meal_type_id = serializers.IntegerField()
    servings = serializers.DecimalField(max_digits=8, decimal_places=4, min_value=Decimal('0.0001'))


class LockedMealSerializer(serializers.Serializer):
    date = serializers.DateField()
    meal_type_id = serializers.IntegerField()
    recipe_id = serializers.IntegerField()


class SolverOptionsSerializer(serializers.Serializer):
    account_existing_meals = serializers.BooleanField(default=True)
    # drawn at random for each request when omitted
    seed = serializers.IntegerField(required=False, allow_null=True, min_value=0, max_value=MAX_SEED)
    time_limit_s = serializers.IntegerField(default=DEFAULT_TIME_LIMIT_S, min_value=1, max_value=MAX_TIME_LIMIT_S)
    max_candidates = serializers.IntegerField(default=DEFAULT_MAX_CANDIDATES, min_value=1, max_value=MAX_CANDIDATES_LIMIT)


class MealPlanSolverSerializer(serializers.Serializer):
    start_date = serializers.DateField()
    end_date = serializers.DateField()
    slots = serializers.ListField(child=MealSlotSerializer(), min_length=1)
    locked = serializers.ListField(child=LockedMealSerializer(), required=False, default=list)
    constraints = serializers.ListField(child=ConstraintField(), required=False, default=list)
    options = SolverOptionsSerializer(required=False, default=dict)

    def validate(self, attrs):
        if attrs['end_date'] < attrs['start_date']:
            raise serializers.ValidationError({'end_date': 'must be on or after start_date'})
        horizon = (attrs['end_date'] - attrs['start_date']).days + 1
        if horizon > MAX_HORIZON_DAYS:
            raise serializers.ValidationError({'end_date': f'horizon is limited to {MAX_HORIZON_DAYS} days'})
        meal_type_ids = [slot['meal_type_id'] for slot in attrs['slots']]
        if len(set(meal_type_ids)) != len(meal_type_ids):
            raise serializers.ValidationError({'slots': 'each meal type can only appear once'})
        for kind in ('max_repeat', 'min_gap'):
            if sum(1 for c in attrs['constraints'] if c['type'] == kind) > 1:
                raise serializers.ValidationError({'constraints': f'at most one {kind} constraint'})
        return attrs


class MealAssignmentSerializer(serializers.Serializer):
    date = serializers.DateField()
    meal_type_id = serializers.IntegerField()
    recipe_id = serializers.IntegerField()
    servings = serializers.DecimalField(max_digits=8, decimal_places=4, min_value=Decimal('0.0001'))


class MealPlanApplySerializer(serializers.Serializer):
    assignments = serializers.ListField(child=MealAssignmentSerializer(), min_length=1)
    addshopping = serializers.BooleanField(default=False)
