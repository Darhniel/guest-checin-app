"""Structural validation for organizer recipes.

The app validates every recipe against this contract before it will use one, and
silently skips a recipe that fails. Without this check a typo in the dashboard
would reach a device as "this organizer is not supported yet" instead of a form
error.

Schema v1 stays valid. Schema v2 adds optional blocks for path/context
templating, richer response/mapping dot paths, cursor pagination, optional
auth, selectable context options, and roster-detail enrichment.

Keep in step with
``accreditations-app/src/services/organizerRecipes/schema.ts``.
"""

from __future__ import annotations

RECIPE_SCHEMA_VERSION = 2
SUPPORTED_RECIPE_SCHEMA_VERSIONS = (1, 2)

PAGINATION_VALUES = ('page_number', 'limit_offset', 'cursor', 'none')
SCOPE_VALUES = ('daily', 'lifetime')
DATE_FORMAT_VALUES = ('iso', 'dd/mm/yyyy')
SEARCH_MODE_VALUES = ('server', 'roster', 'none')
AUTH_TYPES = ('none', 'bearer', 'api_key', 'basic')
ENDPOINT_KEYS = (
    'scan',
    'manual',
    'manual_name',
    'gift',
    'gift_status',
    'staff_list',
    'staff_lookup',
    'staff_accredit',
)
GUEST_MAPPING_KEYS = (
    'id',
    'name',
    'names',
    'code',
    'email',
    'phone',
    'accredited',
    'accredited_at',
    'cards',
    'used_days',
    'remaining_days',
    'can_accredit',
    'package_type',
    'booking_status',
    'photo_url',
)
CARD_MAPPING_KEYS = (
    'token',
    'name',
    'type',
    'accredited',
    'accredited_at',
    'used_days',
    'remaining_days',
    'can_accredit',
    'photo_url',
)


def default_database_for_slug(slug: str) -> dict:
    """The ``database`` block a recipe gets when it does not bring one.

    A device keeps one SQLite file per organizer, named from the slug. Dashes
    become underscores, matching the dashboard form and the bundled recipes,
    so an organizer gets the same filename whether it was created in the form
    or reached the API without a ``database`` block.
    """

    key = (slug or '').strip() or 'new-organizer'
    return {
        'key': key,
        'filename': f'guest_accreditation_{key.replace("-", "_")}.db',
    }


def _is_record(value) -> bool:
    return isinstance(value, dict)


def _is_non_empty_string(value) -> bool:
    return isinstance(value, str) and value.strip() != ''


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_primitive(value) -> bool:
    return isinstance(value, (str, int, float, bool))


def _is_string_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _is_number_list(value) -> bool:
    return isinstance(value, list) and all(_is_number(item) for item in value)


def _validate_endpoint(path: str, endpoint, add) -> None:
    if endpoint is None:
        return
    if not _is_record(endpoint):
        add(path, 'expected an object or null')
        return

    if endpoint.get('method') not in ('GET', 'POST'):
        add(f'{path}.method', "expected 'GET' or 'POST'")
    if not _is_non_empty_string(endpoint.get('path')):
        add(f'{path}.path', 'expected a non-empty string')

    body = endpoint.get('body')
    if body is not None:
        if not _is_record(body):
            add(f'{path}.body', 'expected an object')
        else:
            for key, value in body.items():
                if not _is_primitive(value):
                    add(
                        f'{path}.body.{key}',
                        'expected a string, number, or boolean',
                    )

    query = endpoint.get('query')
    if query is not None:
        if not _is_record(query):
            add(f'{path}.query', 'expected an object')
        else:
            for key, value in query.items():
                if not isinstance(value, str):
                    add(f'{path}.query.{key}', 'expected a string')

    for flag in ('body_field', 'body_passthrough', 'optional_name'):
        if flag in endpoint and not isinstance(endpoint[flag], bool):
            add(f'{path}.{flag}', 'expected a boolean')


def _validate_auth(path: str, auth, add) -> None:
    if auth is None:
        return
    if not _is_record(auth):
        add(path, 'expected an object')
        return

    auth_type = auth.get('type')
    if auth_type not in AUTH_TYPES:
        add(f'{path}.type', f'expected one of {", ".join(AUTH_TYPES)}')
        return

    if auth_type == 'bearer':
        if not _is_non_empty_string(auth.get('token')):
            add(f'{path}.token', 'expected a non-empty string')
    elif auth_type == 'api_key':
        if auth.get('in') not in ('header', 'query'):
            add(f'{path}.in', "expected 'header' or 'query'")
        if not _is_non_empty_string(auth.get('name')):
            add(f'{path}.name', 'expected a non-empty string')
        if not _is_non_empty_string(auth.get('token')):
            add(f'{path}.token', 'expected a non-empty string')
    elif auth_type == 'basic':
        if not isinstance(auth.get('username'), str):
            add(f'{path}.username', 'expected a string')
        if not isinstance(auth.get('password'), str):
            add(f'{path}.password', 'expected a string')


def _validate_mapping_block(path: str, mapping, keys: tuple[str, ...], add) -> None:
    if mapping is None:
        return
    if not _is_record(mapping):
        add(path, 'expected an object')
        return
    for key, item in mapping.items():
        if key not in keys:
            add(f'{path}.{key}', 'unknown mapping key')
        elif not _is_non_empty_string(item):
            add(f'{path}.{key}', 'expected a non-empty string')


def validate_recipe(value) -> list[str]:
    """Return ``path: message`` lines for every contract violation."""

    errors: list[str] = []

    def add(path: str, message: str) -> None:
        errors.append(f'{path}: {message}')

    if not _is_record(value):
        return ['recipe: expected an object']

    version = value.get('schema_version')
    if version not in SUPPORTED_RECIPE_SCHEMA_VERSIONS:
        add(
            'schema_version',
            'expected one of '
            f'{", ".join(str(item) for item in SUPPORTED_RECIPE_SCHEMA_VERSIONS)}'
            f', received {version!r}',
        )
    if 'version' in value and not isinstance(value['version'], str):
        add('version', 'expected a string')
    if 'event_id' in value and not _is_number(value['event_id']):
        add('event_id', 'expected a number')

    organizer = value.get('organizer')
    if not _is_record(organizer):
        add('organizer', 'expected an object')
    else:
        if not _is_non_empty_string(organizer.get('slug')):
            add('organizer.slug', 'expected a non-empty string')
        if not _is_non_empty_string(organizer.get('name')):
            add('organizer.name', 'expected a non-empty string')

    database = value.get('database')
    if not _is_record(database):
        add('database', 'expected an object')
    else:
        if not _is_non_empty_string(database.get('key')):
            add('database.key', 'expected a non-empty string')
        if not _is_non_empty_string(database.get('filename')):
            add('database.filename', 'expected a non-empty string')

    api = value.get('api')
    if not _is_record(api):
        add('api', 'expected an object')
    else:
        if not _is_non_empty_string(api.get('base_url')):
            add('api.base_url', 'expected a non-empty string')
        _validate_auth('api.auth', api.get('auth'), add)

    if 'context' in value:
        context = value['context']
        if not _is_record(context):
            add('context', 'expected an object')
        else:
            for key, item in context.items():
                if not _is_primitive(item):
                    add(
                        f'context.{key}',
                        'expected a string, number, or boolean',
                    )

    if 'context_options' in value:
        context_options = value['context_options']
        if not _is_record(context_options):
            add('context_options', 'expected an object')
        else:
            for key, option in context_options.items():
                path = f'context_options.{key}'
                if not _is_record(option):
                    add(path, 'expected an object')
                    continue
                if not _is_non_empty_string(option.get('label')):
                    add(f'{path}.label', 'expected a non-empty string')
                if 'description' in option and not isinstance(
                    option['description'], str
                ):
                    add(f'{path}.description', 'expected a string')
                if 'required' in option and not isinstance(
                    option['required'], bool
                ):
                    add(f'{path}.required', 'expected a boolean')
                for field in ('path', 'items_path', 'value_path', 'label_path'):
                    if not _is_non_empty_string(option.get(field)):
                        add(f'{path}.{field}', 'expected a non-empty string')

    capabilities = value.get('capabilities')
    if not _is_record(capabilities):
        add('capabilities', 'expected an object')
    else:
        for flag in ('staff', 'gifts', 'roster_search'):
            if not isinstance(capabilities.get(flag), bool):
                add(f'capabilities.{flag}', 'expected a boolean')

    accreditation = value.get('accreditation')
    if not _is_record(accreditation):
        add('accreditation', 'expected an object')
    else:
        if accreditation.get('scope') not in SCOPE_VALUES:
            add(
                'accreditation.scope',
                f'expected one of {", ".join(SCOPE_VALUES)}',
            )
        if not isinstance(accreditation.get('unique'), bool):
            add('accreditation.unique', 'expected a boolean')

    roster = value.get('roster')
    if not _is_record(roster):
        add('roster', 'expected an object')
    else:
        if not _is_non_empty_string(roster.get('path')):
            add('roster.path', 'expected a non-empty string')
        if roster.get('pagination') not in PAGINATION_VALUES:
            add(
                'roster.pagination',
                f'expected one of {", ".join(PAGINATION_VALUES)}',
            )
        page_size = roster.get('page_size')
        if not _is_number(page_size) or page_size <= 0:
            add('roster.page_size', 'expected a positive number')
        for key in (
            'page_param',
            'page_size_param',
            'limit_param',
            'offset_param',
            'items_field',
            'total_field',
            'items_path',
            'total_path',
            'cursor_param',
            'cursor_path',
        ):
            if key in roster and not isinstance(roster[key], str):
                add(f'roster.{key}', 'expected a string')
        enrich = roster.get('enrich')
        if enrich is not None:
            if not _is_record(enrich):
                add('roster.enrich', 'expected an object or null')
            else:
                if not _is_non_empty_string(enrich.get('path')):
                    add('roster.enrich.path', 'expected a non-empty string')
                if 'response_path' in enrich and not isinstance(
                    enrich['response_path'], str
                ):
                    add('roster.enrich.response_path', 'expected a string')

    search = value.get('search')
    if not _is_record(search):
        add('search', 'expected an object')
    else:
        mode = search.get('mode', 'server')
        if mode not in SEARCH_MODE_VALUES:
            add('search.mode', f'expected one of {", ".join(SEARCH_MODE_VALUES)}')
        min_length = search.get('min_length')
        if not _is_number(min_length) or min_length < 1:
            add('search.min_length', 'expected a number of at least 1')
        # v1 always used a server endpoint; v2 may filter the cached roster or
        # hide search entirely, so path/query_param are optional in those modes.
        server_search_required = version == 1 or mode == 'server'
        if server_search_required:
            if not _is_non_empty_string(search.get('path')):
                add('search.path', 'expected a non-empty string')
            if not _is_non_empty_string(search.get('query_param')):
                add('search.query_param', 'expected a non-empty string')
        else:
            if 'path' in search and not _is_non_empty_string(search['path']):
                add('search.path', 'expected a non-empty string')
            if 'query_param' in search and not _is_non_empty_string(
                search['query_param']
            ):
                add('search.query_param', 'expected a non-empty string')
        if 'field_params' in search:
            field_params = search['field_params']
            if not _is_record(field_params):
                add('search.field_params', 'expected an object')
            else:
                for key, item in field_params.items():
                    if not isinstance(item, str):
                        add(f'search.field_params.{key}', 'expected a string')

    lookup = value.get('lookup')
    if lookup is not None:
        if not _is_record(lookup):
            add('lookup', 'expected an object or null')
        else:
            if not _is_non_empty_string(lookup.get('path')):
                add('lookup.path', 'expected a non-empty string')
            for key in ('guest_path', 'card_path'):
                if key in lookup and not isinstance(lookup[key], str):
                    add(f'lookup.{key}', 'expected a string')

    mapping = value.get('mapping')
    if mapping is not None:
        if not _is_record(mapping):
            add('mapping', 'expected an object or null')
        else:
            if 'guest' in mapping:
                _validate_mapping_block(
                    'mapping.guest',
                    mapping['guest'],
                    GUEST_MAPPING_KEYS,
                    add,
                )
            if 'card' in mapping:
                _validate_mapping_block(
                    'mapping.card',
                    mapping['card'],
                    CARD_MAPPING_KEYS,
                    add,
                )

    activity = value.get('activity')
    if activity is not None:
        if not _is_record(activity):
            add('activity', 'expected an object or null')
        else:
            if not _is_non_empty_string(activity.get('path')):
                add('activity.path', 'expected a non-empty string')
            if not _is_non_empty_string(activity.get('items_path')):
                add('activity.items_path', 'expected a non-empty string')
            for key in (
                'id_path',
                'name_path',
                'point_path',
                'time_path',
                'accredited_at_path',
                'ok_path',
            ):
                if key in activity and not isinstance(activity[key], str):
                    add(f'activity.{key}', 'expected a string')

    code = value.get('code')
    if not _is_record(code):
        add('code', 'expected an object')
    else:
        if not _is_non_empty_string(code.get('field')):
            add('code.field', 'expected a non-empty string')
        if not _is_string_list(code.get('aliases')):
            add('code.aliases', 'expected an array of strings')

    endpoints = value.get('endpoints')
    if not _is_record(endpoints):
        add('endpoints', 'expected an object')
    else:
        for key in ENDPOINT_KEYS:
            if key in endpoints:
                _validate_endpoint(f'endpoints.{key}', endpoints[key], add)
        if 'scan' not in endpoints and 'manual' not in endpoints:
            add('endpoints', 'expected a scan or manual endpoint')

    responses = value.get('responses')
    if not _is_record(responses):
        add('responses', 'expected an object')
    else:
        if not _is_number_list(responses.get('already_status')):
            add('responses.already_status', 'expected an array of numbers')
        if not _is_string_list(responses.get('already_codes')):
            add('responses.already_codes', 'expected an array of strings')
        if not _is_string_list(responses.get('conflict_codes')):
            add('responses.conflict_codes', 'expected an array of strings')
        for key in ('already_paths', 'conflict_paths', 'already_message_contains'):
            if key in responses and not _is_string_list(responses[key]):
                add(f'responses.{key}', 'expected an array of strings')
        for key in ('guest_path', 'message_path', 'print_path', 'accredited_at_path'):
            if key in responses and not _is_non_empty_string(responses[key]):
                add(f'responses.{key}', 'expected a non-empty string')

    time = value.get('time')
    if not _is_record(time):
        add('time', 'expected an object')
    else:
        if not _is_non_empty_string(time.get('timezone')):
            add('time.timezone', 'expected a non-empty string')
        if not _is_number(time.get('utc_offset_minutes')):
            add('time.utc_offset_minutes', 'expected a number')
        if time.get('date_format') not in DATE_FORMAT_VALUES:
            add(
                'time.date_format',
                f'expected one of {", ".join(DATE_FORMAT_VALUES)}',
            )

    return errors


def flatten_errors(detail, prefix: str = '') -> list[str]:
    """Turn DRF serializer errors into ``field: message`` lines.

    The dashboard only renders ``detail`` messages, so flattening here keeps
    every validation error visible instead of a bare "Request failed".
    """

    if isinstance(detail, dict):
        lines: list[str] = []
        for field, value in detail.items():
            key = '' if field == 'non_field_errors' else (
                f'{prefix}.{field}' if prefix else str(field)
            )
            lines.extend(flatten_errors(value, key))
        return lines

    if isinstance(detail, (list, tuple)):
        lines = []
        for item in detail:
            if isinstance(item, (dict, list, tuple)):
                lines.extend(flatten_errors(item, prefix))
            else:
                lines.append(f'{prefix}: {item}' if prefix else str(item))
        return lines

    return [f'{prefix}: {detail}' if prefix else str(detail)]
