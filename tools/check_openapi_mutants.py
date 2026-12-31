#!/usr/bin/env python3
"""Mutation gate for openapi/validate_openapi.py.

Each mutant is a known defect injected into a copy of the real spec. The validator must report exactly the
rules named for the mutant: no rule means the defect escaped, and a different set means another rule caught
it by accident (so the intended rule may be dead). Every rule the validator declares must be named by at
least one mutant, and the "controls" (harmless edits) must keep passing so a rule cannot hide by rejecting
too much.

Exit codes: 0 everything held; 1 a verdict failed (a mutant escaped or was caught by other rules, a control
was refused, a rule has no mutant, the real spec already fails); 2 the gate itself is broken (spec unreadable,
a mutant that does not apply or changes nothing, an exception inside the validator). A broken gate never
counts as a "rejected" mutant.
"""

from __future__ import annotations

import copy
import sys
import traceback
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, NoReturn

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "openapi"))

import validate_openapi as vo  # noqa: E402

SPEC_PATH = ROOT / "openapi" / "simut-api.yaml"

Mutate = Callable[[dict[str, Any]], None]
MutateText = Callable[[str], str]


@dataclass(frozen=True)
class Mutant:
    name: str
    rules: frozenset[str]
    doc: Mutate | None = None
    text: MutateText | None = None
    hint: str = ""


MUTANTS: list[Mutant] = []
CONTROLS: list[tuple[str, Mutate | None, MutateText | None]] = []


def mutant(*rules: str) -> Callable[[Mutate], Mutate]:
    """Register a mutant of the parsed spec; its name is the function name."""

    def register(fn: Mutate) -> Mutate:
        MUTANTS.append(Mutant(fn.__name__, frozenset(rules), doc=fn))
        return fn

    return register


def text_mutant(*rules: str) -> Callable[[MutateText], MutateText]:
    """Register a mutant of the YAML text (what the parsed spec can no longer show, like repeated keys)."""

    def register(fn: MutateText) -> MutateText:
        MUTANTS.append(Mutant(fn.__name__, frozenset(rules), text=fn))
        return fn

    return register


def control(fn: Mutate) -> Mutate:
    """Register an edit the validator must accept."""
    CONTROLS.append((fn.__name__, fn, None))
    return fn


def text_control(fn: MutateText) -> MutateText:
    CONTROLS.append((fn.__name__, None, fn))
    return fn


def _replace_once(text: str, anchor: str, replacement: str) -> str:
    # An anchor that moved or repeats would turn the mutant into a no-op or a different defect.
    if text.count(anchor) != 1:
        raise ValueError(f"anchor must occur exactly once, found {text.count(anchor)}: {anchor!r}")
    return text.replace(anchor, replacement)


def _probe_operation(op_id: str = "probe", **extra: Any) -> dict[str, Any]:
    """A minimal operation that satisfies every rule; mutants break exactly one thing in it.

    Probes live on paths outside EXPECTED_OPERATIONS so a mutant never trips operations_inventory by moving
    a real operation. The 409 is the barrier's, which every /api/* operation outside PASSWORD_BARRIER_EXEMPT must
    document (password_barrier); a probe that lacks it is the mutant probe_route_without_barrier_409.
    """
    responses = {"200": {"description": "ok"}, "409": {"$ref": "#/components/responses/PasswordChangeRequired"}}
    return {"operationId": op_id, "summary": "Probe", "responses": responses, **extra}


# --- yaml_duplicate_key / top_level_shape (root) ------------------------------------------------------------


@text_mutant("yaml_duplicate_key")
def duplicate_path_key(text: str) -> str:
    # Inserted before the real key, so the last (real) one wins and nothing else in the document changes.
    anchor = "  /api/users:\n    get:\n"
    return _replace_once(text, anchor, "  /api/users: {}\n" + anchor)


@text_mutant("yaml_duplicate_key")
def duplicate_nested_key(text: str) -> str:
    anchor = "    UserAccount:\n      type: object\n      required: [id, name, perms]\n      properties:\n"
    return _replace_once(text, anchor, anchor + "        name:\n          type: string\n")


@text_mutant("top_level_shape")
def root_not_a_mapping(text: str) -> str:
    return "- openapi\n- 3.1.0\n"


# --- openapi_version / top_level_shape / info_fields --------------------------------------------------------


@mutant("openapi_version")
def wrong_openapi_version(doc: dict[str, Any]) -> None:
    doc["openapi"] = "3.0.3"


@mutant("openapi_version")
def openapi_minor_version_changed(doc: dict[str, Any]) -> None:
    doc["openapi"] = "3.2.0"


@mutant("openapi_version")
def openapi_version_not_text(doc: dict[str, Any]) -> None:
    doc["openapi"] = 3.1


@mutant("top_level_shape")
def missing_info(doc: dict[str, Any]) -> None:
    del doc["info"]


@mutant("top_level_shape")
def info_not_a_mapping(doc: dict[str, Any]) -> None:
    doc["info"] = ["SIMUT"]


@mutant("info_fields")
def missing_info_title(doc: dict[str, Any]) -> None:
    del doc["info"]["title"]


@mutant("info_fields")
def missing_info_version(doc: dict[str, Any]) -> None:
    del doc["info"]["version"]


# --- path items and operations ---------------------------------------------------------------------------


@mutant("path_item_shape")
def path_item_not_a_mapping(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/probe"] = "oops"


@mutant("path_item_keys")
def unknown_path_item_key(doc: dict[str, Any]) -> None:
    item = doc["paths"]["/api/users"]
    item["gett"] = copy.deepcopy(item["get"])


@mutant("path_item_keys", "operations_inventory")
def method_typo_replaces_get(doc: dict[str, Any]) -> None:
    item = doc["paths"]["/api/users"]
    item["gett"] = item.pop("get")


@mutant("root_keys")
def root_key_typo(doc: dict[str, Any]) -> None:
    doc["securty"] = []


@mutant("operation_keys")
def operation_key_typo(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/users"]["get"]["deprecatd"] = True


@mutant("operation_keys", "sample_schema")  # the misspelled body is no body: the samples aimed at it cannot be judged
def request_body_key_typo_on_operation(doc: dict[str, Any]) -> None:
    op = doc["paths"]["/api/commit_all"]["post"]
    op["requestBdy"] = op.pop("requestBody")


@mutant("operation_keys")
def security_key_typo_on_operation(doc: dict[str, Any]) -> None:
    op = doc["paths"]["/api/login_init"]["get"]
    op["securty"] = op.pop("security")


@mutant("parameter_keys")
def parameter_key_typo(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/status"]["get"]["parameters"][0]["requierd"] = True


@mutant("parameter_keys")
def component_parameter_key_typo(doc: dict[str, Any]) -> None:
    doc["components"]["parameters"] = {"Probe": {"name": "p", "in": "query", "requierd": True}}


@mutant("request_body_keys")
def request_body_key_typo(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/login"]["post"]["requestBody"]["requird"] = True


@mutant("request_body_keys")
def component_request_body_key_typo(doc: dict[str, Any]) -> None:
    content = {"application/json": {"schema": {"type": "object"}}}
    doc["components"]["requestBodies"] = {"Probe": {"content": content, "requird": True}}


@mutant("response_keys")
def response_content_key_typo(doc: dict[str, Any]) -> None:
    response = doc["paths"]["/api/users"]["get"]["responses"]["200"]
    response["contnt"] = response.pop("content")


@mutant("response_keys")
def response_reference_with_extra_key(doc: dict[str, Any]) -> None:
    # A Reference Object may only add summary and description; anything else is ignored by readers.
    doc["paths"]["/api/perms"]["get"]["responses"]["401"] = {"$ref": "#/components/responses/Unauthorized", "content": {}}


@mutant("media_type_keys")
def media_type_schema_key_typo(doc: dict[str, Any]) -> None:
    media = doc["paths"]["/api/users"]["get"]["responses"]["200"]["content"]["application/json"]
    media["schma"] = media.pop("schema")


@mutant("header_keys")
def header_key_typo(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/login_init"]["get"]["responses"]["429"]["headers"]["Retry-After"]["desciption"] = "x"


@mutant("header_keys")
def component_header_key_typo(doc: dict[str, Any]) -> None:
    doc["components"]["headers"] = {"Probe": {"schema": {"type": "string"}, "desciption": "x"}}


@mutant("parameter_keys")
def path_item_parameter_key_typo(doc: dict[str, Any]) -> None:
    param = {"name": "p", "in": "query", "requierd": True, "schema": {"type": "string"}}
    doc["paths"]["/api/status"]["parameters"] = [param]


@mutant("response_keys")
def component_response_key_typo(doc: dict[str, Any]) -> None:
    doc["components"]["responses"]["Unauthorized"]["contnt"] = {}


@mutant("media_type_keys", "sample_schema")  # login has body samples: a media type with no `schema` leaves them unjudged
def request_body_media_type_key_typo(doc: dict[str, Any]) -> None:
    media = doc["paths"]["/api/login"]["post"]["requestBody"]["content"]["application/x-www-form-urlencoded"]
    media["schma"] = media.pop("schema")


@mutant("media_type_keys")
def parameter_media_type_key_typo(doc: dict[str, Any]) -> None:
    param = {"name": "filter", "in": "query", "content": {"application/json": {"schma": {"type": "string"}}}}
    doc["paths"]["/api/status"]["get"]["parameters"].append(param)


@mutant("media_type_keys")
def component_parameter_media_type_key_typo(doc: dict[str, Any]) -> None:
    param = {"name": "p", "in": "query", "content": {"application/json": {"schma": {"type": "string"}}}}
    doc["components"]["parameters"] = {"Probe": param}


@mutant("media_type_keys")
def header_media_type_key_typo(doc: dict[str, Any]) -> None:
    header = {"content": {"application/json": {"schma": {"type": "string"}}}}
    doc["paths"]["/api/login_init"]["get"]["responses"]["429"]["headers"]["X-Probe"] = header


@mutant("parameter_fields")
def parameter_without_name(doc: dict[str, Any]) -> None:
    del doc["paths"]["/api/status"]["get"]["parameters"][0]["name"]


@mutant("parameter_fields")
def parameter_location_typo(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/status"]["get"]["parameters"][0]["in"] = "qeury"


@mutant("operation_shape")
def operation_not_a_mapping(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/probe"] = {"get": None}


@mutant("operation_id")
def missing_operation_id(doc: dict[str, Any]) -> None:
    del doc["paths"]["/api/users"]["get"]["operationId"]


@mutant("operation_id")
def operation_id_not_text(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/users"]["get"]["operationId"] = ["listUsers"]


@mutant("operation_id_unique")
def duplicate_operation_id(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/users"]["get"]["operationId"] = "loginInit"


@mutant("operation_summary")
def missing_summary(doc: dict[str, Any]) -> None:
    del doc["paths"]["/api/users"]["get"]["summary"]


@mutant("operation_responses")
def missing_responses(doc: dict[str, Any]) -> None:
    del doc["paths"]["/api/users"]["get"]["responses"]


@mutant("operation_responses")
def empty_responses(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/users"]["get"]["responses"] = {}


# The invalid code is ADDED beside the real "200": renaming the real one would also remove a documented status,
# which responses_inventory reports (status_code_typo_replaces_the_real_one below).
@mutant("response_status_code")
def non_string_status_code(doc: dict[str, Any]) -> None:
    resp = doc["paths"]["/api/perms"]["get"]["responses"]
    resp[200] = copy.deepcopy(resp["200"])


@mutant("response_status_code")
def status_code_arabic_digits(doc: dict[str, Any]) -> None:
    # str.isdigit() accepts these; HTTP status codes are ASCII digits.
    resp = doc["paths"]["/api/perms"]["get"]["responses"]
    resp["٢٠٠"] = copy.deepcopy(resp["200"])


@mutant("response_status_code")
def status_code_out_of_range(doc: dict[str, Any]) -> None:
    resp = doc["paths"]["/api/perms"]["get"]["responses"]
    resp["99999"] = copy.deepcopy(resp["200"])


@mutant("response_status_code")
def status_range_with_lowercase_x(doc: dict[str, Any]) -> None:
    resp = doc["paths"]["/api/perms"]["get"]["responses"]
    resp["2xx"] = copy.deepcopy(resp["200"])


@mutant("response_status_code", "responses_inventory")
def status_code_typo_replaces_the_real_one(doc: dict[str, Any]) -> None:
    resp = doc["paths"]["/api/perms"]["get"]["responses"]
    resp["2OO"] = resp.pop("200")  # letter O for the zeros: invalid, and the documented 200 is gone


@mutant("response_description")
def response_without_description(doc: dict[str, Any]) -> None:
    del doc["paths"]["/api/users"]["get"]["responses"]["200"]["description"]


@mutant("response_description")
def webhook_response_without_description(doc: dict[str, Any]) -> None:
    del doc["webhooks"]["alarmLineEvent"]["post"]["responses"]["200"]["description"]


@mutant("response_description")
def component_response_without_description(doc: dict[str, Any]) -> None:
    del doc["components"]["responses"]["Forbidden"]["description"]


# --- path_params ---------------------------------------------------------------------------------------------


@mutant("path_params")
def path_param_undeclared(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/probe/{id}"] = {"get": _probe_operation()}


@mutant("path_params")
def path_param_declared_in_query(doc: dict[str, Any]) -> None:
    param = {"name": "id", "in": "query", "required": True, "schema": {"type": "string"}}
    doc["paths"]["/api/probe/{id}"] = {"get": _probe_operation(parameters=[param])}


@mutant("path_params")
def path_param_not_required(doc: dict[str, Any]) -> None:
    param = {"name": "id", "in": "path", "schema": {"type": "string"}}
    doc["paths"]["/api/probe/{id}"] = {"get": _probe_operation(parameters=[param])}


@control
def path_param_declared_on_operation(doc: dict[str, Any]) -> None:
    param = {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}
    doc["paths"]["/api/probe/{id}"] = {"get": _probe_operation(parameters=[param])}


@control
def path_param_declared_on_path_item(doc: dict[str, Any]) -> None:
    param = {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}
    doc["paths"]["/api/probe/{id}"] = {"parameters": [param], "get": _probe_operation()}


@control
def path_param_declared_by_reference(doc: dict[str, Any]) -> None:
    doc["components"].setdefault("parameters", {})["ProbeId"] = {
        "name": "id",
        "in": "path",
        "required": True,
        "schema": {"type": "string"},
    }
    doc["paths"]["/api/probe/{id}"] = {"get": _probe_operation(parameters=[{"$ref": "#/components/parameters/ProbeId"}])}


# --- security_refs ---------------------------------------------------------------------------------------------


@mutant("security_refs")
def security_not_a_list(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/users"]["get"]["security"] = {"BearerAuth": []}


@mutant("security_refs")
def security_null(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/users"]["get"]["security"] = None


@mutant("security_refs")
def security_requirement_null(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/users"]["get"]["security"] = [None]


@mutant("security_refs")
def security_requirement_not_a_mapping(doc: dict[str, Any]) -> None:
    # A list of scheme names would pass if the shape were not checked: "BearerAuth" does exist.
    doc["paths"]["/api/users"]["get"]["security"] = [["BearerAuth"]]


@mutant("security_refs")
def operation_security_undefined_scheme(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/users"]["get"]["security"] = [{"Nope": []}]


@mutant("security_refs")
def global_security_undefined_scheme(doc: dict[str, Any]) -> None:
    doc["security"] = [{"Nope": []}]


@mutant("security_refs")
def security_scheme_removed(doc: dict[str, Any]) -> None:
    del doc["components"]["securitySchemes"]["BearerAuth"]


# --- $ref rules ---------------------------------------------------------------------------------------------


@mutant("refs_present")
def all_refs_inlined(doc: dict[str, Any]) -> None:
    original = copy.deepcopy(doc)
    for section in ("paths", "webhooks", "components"):
        doc[section] = vo.dereference_schema(original, original[section])


@mutant("refs_resolve")
def broken_ref(doc: dict[str, Any]) -> None:
    schema = doc["paths"]["/api/users"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    schema["items"]["$ref"] = "#/components/schemas/NonExistent"


@mutant("refs_resolve")
def external_ref_in_parameter(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/status"]["get"]["parameters"].append({"$ref": "other.yaml#/components/parameters/Quiet"})


@mutant("refs_resolve", "schemas_valid")
def non_string_ref_in_schema(doc: dict[str, Any]) -> None:
    doc["components"]["schemas"]["Probe"] = {"$ref": 5}


@mutant("refs_resolve")
def relative_ref_without_hash(doc: dict[str, Any]) -> None:
    # Dropping the first two characters would turn this into the valid pointer "components/responses/...".
    doc["paths"]["/api/status"]["get"]["parameters"].append({"$ref": "./components/responses/Unauthorized"})


@mutant("refs_resolve")
def ref_through_a_list(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/status"]["get"]["parameters"].append({"$ref": "#/components/schemas/ErrorResponse/required/0"})


@mutant("ref_target_kind")
def schema_ref_to_security_scheme(doc: dict[str, Any]) -> None:
    content = doc["paths"]["/api/users"]["get"]["responses"]["200"]["content"]["application/json"]
    content["schema"] = {"$ref": "#/components/securitySchemes/BearerAuth"}


@mutant("ref_target_kind")
def response_ref_to_schema(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/perms"]["get"]["responses"]["401"] = {"$ref": "#/components/schemas/ErrorResponse"}


# --- schemas_valid: one mutant per place where a schema can sit ----------------------------------------------


@mutant("schemas_valid")
def invalid_inline_response_schema(doc: dict[str, Any]) -> None:
    content = doc["paths"]["/api/users"]["get"]["responses"]["200"]["content"]["application/json"]
    content["schema"] = {"type": "strin"}


@mutant("schemas_valid")
def invalid_unsampled_component_schema(doc: dict[str, Any]) -> None:
    # ActionBusyResponse had no sample of its own until ActionResponse got one per form; this one still has none.
    doc["components"]["schemas"]["ScanStartedResponse"]["type"] = "integr"


@mutant("schemas_valid")
def invalid_orphan_component_schema(doc: dict[str, Any]) -> None:
    doc["components"]["schemas"]["Orphan"] = {"type": "object", "minProperties": "many"}


@mutant("schemas_valid", "sample_schema")  # as sampled_schema_invalid: an invalid schema cannot judge its samples
def invalid_request_body_schema(doc: dict[str, Any]) -> None:
    body = doc["paths"]["/api/login"]["post"]["requestBody"]["content"]["application/x-www-form-urlencoded"]
    body["schema"]["properties"]["user"]["maxLength"] = "long"


@mutant("schemas_valid")
def invalid_parameter_schema(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/status"]["get"]["parameters"][0]["schema"]["type"] = "strin"


@mutant("schemas_valid")
def invalid_response_header_schema(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/login_init"]["get"]["responses"]["429"]["headers"]["Retry-After"]["schema"]["type"] = "integr"


@mutant("schemas_valid")
def invalid_component_response_header_schema(doc: dict[str, Any]) -> None:
    doc["components"]["responses"]["DisplayInUse"]["headers"]["Retry-After"]["schema"]["type"] = "integr"


@mutant("schemas_valid")
def invalid_component_response_content_schema(doc: dict[str, Any]) -> None:
    doc["components"]["responses"]["Unauthorized"]["content"]["application/json"]["schema"] = {"type": "strin"}


@mutant("schemas_valid")
def invalid_webhook_parameter_schema(doc: dict[str, Any]) -> None:
    doc["webhooks"]["alarmLineEvent"]["post"]["parameters"][0]["schema"] = {"type": "strin"}


@mutant("schemas_valid")
def invalid_webhook_request_body_schema(doc: dict[str, Any]) -> None:
    doc["webhooks"]["alarmLineEvent"]["post"]["requestBody"]["content"]["application/json"]["schema"]["minItems"] = "one"


@mutant("response_keys", "schemas_valid")
def invalid_schema_under_misspelled_container(doc: dict[str, Any]) -> None:
    # The walk keys on the name `schema`, so a typo in the container must not hide the schema below it.
    response = doc["paths"]["/api/users"]["get"]["responses"]["200"]
    response["contnt"] = {"application/json": {"schema": {"type": "strin"}}}


# --- schema_keywords: a misspelled keyword is ignored by jsonschema, so only this rule sees it ------------------


def _rename_key(node: dict[str, Any], old: str, new: str) -> None:
    node[new] = node.pop(old)


@mutant("schema_keywords")
def keyword_typo_required_in_component(doc: dict[str, Any]) -> None:
    # ErrorResponse has no sample, so nothing but the vocabulary notices that `required` is gone.
    _rename_key(doc["components"]["schemas"]["ErrorResponse"], "required", "requird")


@mutant("schema_keywords")
def keyword_typo_maxlength_in_request_body(doc: dict[str, Any]) -> None:
    body = doc["paths"]["/api/login"]["post"]["requestBody"]["content"]["application/x-www-form-urlencoded"]
    _rename_key(body["schema"]["properties"]["user"], "maxLength", "maxLenght")


@mutant("schema_keywords")
def keyword_typo_enum_in_parameter(doc: dict[str, Any]) -> None:
    _rename_key(doc["paths"]["/api/status"]["get"]["parameters"][0]["schema"], "enum", "enm")


@mutant("schema_keywords")
def keyword_typo_minimum_in_header_schema(doc: dict[str, Any]) -> None:
    header = doc["paths"]["/api/login_init"]["get"]["responses"]["429"]["headers"]["Retry-After"]
    _rename_key(header["schema"], "minimum", "minimun")


@mutant("schema_keywords")
def keyword_typo_in_items(doc: dict[str, Any]) -> None:
    items = doc["components"]["schemas"]["SecStatusResponse"]["properties"]["slots"]["items"]
    _rename_key(items, "required", "requird")


@mutant("schema_keywords")
def keyword_typo_next_to_a_ref(doc: dict[str, Any]) -> None:
    doc["components"]["schemas"]["UserAction"]["oneOf"][0]["descripton"] = "x"


@mutant("schema_keywords")
def keyword_typo_in_additional_properties(doc: dict[str, Any]) -> None:
    doc["components"]["schemas"]["CalibSensorEdit"]["properties"]["refs"]["additionalProperties"]["mnimum"] = 0


@mutant("schema_keywords")
def keyword_typo_in_webhook_body(doc: dict[str, Any]) -> None:
    body = doc["webhooks"]["alarmLineEvent"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    body["minItem"] = 1


@mutant("schema_keywords")
def keyword_typo_in_default_response(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/status"]["get"]["responses"]["default"] = {
        "description": "Unexpected error",
        "content": {
            "application/json": {
                "schema": {
                    "type": "object",
                    "requird": ["error"],
                    "properties": {"error": {"type": "string", "maxLenght": 3}},
                }
            }
        },
    }


@mutant("schema_keywords")
def keyword_of_openapi_30_left_behind(doc: dict[str, Any]) -> None:
    # `nullable` is OAS 3.0; in 3.1 a nullable value is type: [x, "null"], and this keyword constrains nothing.
    doc["components"]["schemas"]["LoginInitResponse"]["properties"]["name"]["nullable"] = True


@control
def schema_extension_keywords(doc: dict[str, Any]) -> None:
    doc["components"]["schemas"]["ErrorResponse"]["x-probe"] = True
    doc["components"]["schemas"]["ErrorResponse"]["properties"]["error"]["x-probe"] = {"requird": 1}


@control
def schema_property_named_like_a_typo(doc: dict[str, Any]) -> None:
    # A name under `properties` is data about the payload, not a keyword: "requird" is a legal property name.
    doc["components"]["schemas"]["ErrorResponse"]["properties"]["requird"] = {"type": "string"}


@control
def schema_keywords_next_to_a_ref(doc: dict[str, Any]) -> None:
    # OAS 3.1 / JSON Schema 2020-12 let any keyword sit beside a $ref.
    doc["components"]["schemas"]["UserAction"]["oneOf"][0].update({"description": "x", "x-note": 1})


@control
def schema_data_keywords_hold_anything(doc: dict[str, Any]) -> None:
    node = doc["components"]["schemas"]["ErrorResponse"]["properties"]["error"]
    node["default"] = {"requird": 1}
    node["examples"] = [{"maxLenght": 2}]
    node["example"] = {"minimun": 3}


@control
def schema_boolean_subschema_and_defs(doc: dict[str, Any]) -> None:
    schema = doc["components"]["schemas"]["ErrorResponse"]
    schema["properties"]["anything"] = True
    schema["$defs"] = {"later": {"type": "string"}}
    schema["if"] = {"required": ["error"]}
    schema["then"] = {"properties": {"error": {"minLength": 1}}}


# --- operations_inventory ---------------------------------------------------------------------------------------


@mutant("operations_inventory")
def delete_whole_path(doc: dict[str, Any]) -> None:
    del doc["paths"]["/api/users"]


def _delete_operation(section: str, name: str, method: str, doc: dict[str, Any]) -> None:
    del doc[section][name][method]


# --- password_barrier ----------------------------------------------------------------------------------------------


# Deleting the 409 of each /api/* route is covered by the generated mutants delete_response[... -> 409]: they
# expect responses_inventory and password_barrier together. A route no inventory lists is the isolated case.


@mutant("password_barrier")
def barrier_409_without_a_json_body(doc: dict[str, Any]) -> None:
    doc["components"]["responses"]["PasswordChangeRequired"] = {"description": "sem corpo"}


@mutant("password_barrier", "positive_samples")
def barrier_409_refuses_the_real_body(doc: dict[str, Any]) -> None:
    error = doc["components"]["schemas"]["PasswordChangeRequiredError"]["properties"]["error"]
    error["const"] = "Password change needed"


@mutant("password_barrier")
def probe_route_without_barrier_409(doc: dict[str, Any]) -> None:
    probe = _probe_operation()
    del probe["responses"]["409"]
    doc["paths"]["/api/probe"] = {"get": probe}


@control
def barrier_409_declared_inline(doc: dict[str, Any]) -> None:
    probe = _probe_operation()
    body = {"type": "object", "required": ["error"]}
    probe["responses"]["409"] = {"description": "inline", "content": {"application/json": {"schema": body}}}
    doc["paths"]["/api/probe"] = {"get": probe}


@control
def route_outside_api_needs_no_barrier_409(doc: dict[str, Any]) -> None:
    # The barrier reads /api/ only: "/logout" and the pages are not 409'd.
    probe = _probe_operation()
    del probe["responses"]["409"]
    doc["paths"]["/probe"] = {"get": probe}


# --- samples ----------------------------------------------------------------------------------------------------


@mutant("sample_schema")
def sampled_schema_missing(doc: dict[str, Any]) -> None:
    # CommitPayload is only described in prose, so deleting it breaks no $ref: only its samples notice.
    del doc["components"]["schemas"]["CommitPayload"]


@mutant("sample_schema", "schemas_valid")
def sampled_schema_invalid(doc: dict[str, Any]) -> None:
    doc["components"]["schemas"]["UserAccount"]["properties"]["id"]["type"] = "integr"


@mutant("sample_schema", "schemas_valid")
def sampled_negative_schema_invalid(doc: dict[str, Any]) -> None:
    doc["components"]["schemas"]["UserActionAdd"]["properties"]["name"]["type"] = "strin"


@mutant("sample_schema")
def cyclic_ref_in_sampled_schema(doc: dict[str, Any]) -> None:
    doc["components"]["schemas"]["UserAccount"]["properties"]["id"] = {"$ref": "#/components/schemas/UserAccount"}


# Samples aimed at the request body of an operation (RequestBodyOf) read it where the operation declares it. The
# generated delete_operation[...] mutants prove that a deleted operation is reported by operations_inventory alone.


@mutant("sample_schema")
def sampled_request_body_deleted(doc: dict[str, Any]) -> None:
    # The operation stays, so operations_inventory is silent: only the samples aimed at its body see that it is gone.
    del doc["paths"]["/api/login"]["post"]["requestBody"]


@mutant("sample_schema")
def sampled_request_body_media_type_renamed(doc: dict[str, Any]) -> None:
    content = doc["paths"]["/api/commit_all"]["post"]["requestBody"]["content"]
    content["application/json"] = content.pop("application/x-www-form-urlencoded")


@mutant("positive_samples")
def commit_all_403_cites_only_the_section_body(doc: dict[str, Any]) -> None:
    # The text of the 403 named the licence body while its schema was the section one alone: the licence body, and the
    # refusal of the entry (no section), are refused again. Samples aimed at the response see what the operation cites.
    responses = doc["paths"]["/api/commit_all"]["post"]["responses"]
    responses["403"]["content"]["application/json"]["schema"] = {"$ref": "#/components/schemas/SectionForbiddenError"}


@mutant("negative_enum_values", "negative_forbidden_license_incomplete")
def commit_all_403_cites_the_plain_error_body(doc: dict[str, Any]) -> None:
    # ErrorResponse takes any {"error": ...}: a section outside the six and a licence body with no verdict go through.
    responses = doc["paths"]["/api/commit_all"]["post"]["responses"]
    responses["403"]["content"]["application/json"]["schema"] = {"$ref": "#/components/schemas/ErrorResponse"}


@control
def sampled_request_body_by_reference(doc: dict[str, Any]) -> None:
    # An operation may declare its body in components/requestBodies and point to it: the samples follow the reference.
    operation = doc["paths"]["/api/login"]["post"]
    doc["components"].setdefault("requestBodies", {})["LoginForm"] = operation["requestBody"]
    operation["requestBody"] = {"$ref": "#/components/requestBodies/LoginForm"}


@mutant("positive_samples")
def ref_sibling_keyword_refuses_sample(doc: dict[str, Any]) -> None:
    # OpenAPI 3.1 lets keywords sit next to a $ref; dropping them would let this schema accept anything.
    doc["components"]["schemas"]["CommitPayload"]["properties"]["slots"]["properties"]["s"]["items"]["not"] = {}


@mutant("positive_samples")
def valid_sample_refused(doc: dict[str, Any]) -> None:
    doc["components"]["schemas"]["UserAccount"]["required"] = ["id", "name", "does_not_exist"]


# What the closed answers state, one restriction at a time (closure, each required field, each constant, each enum), is in
# ANSWER_SHAPES below, with the mutants generated from it. These two relax every field but one at once.


@mutant("negative_action_progress_incomplete", "negative_required_fields")
def relaxed_scan_progress_required(doc: dict[str, Any]) -> None:
    doc["components"]["schemas"]["ScanProgressResponse"]["required"] = ["scanning"]


@mutant("negative_forbidden_license_incomplete", "negative_required_fields")
def license_error_without_required_fields(doc: dict[str, Any]) -> None:
    doc["components"]["schemas"]["LicenseRequiredError"]["required"] = ["error"]


# --- the security restrictions of the contract: each relaxation is refused by the sample that states it -----------


def _schema(doc: dict[str, Any], name: str) -> dict[str, Any]:
    node: dict[str, Any] = doc["components"]["schemas"][name]
    return node


@mutant("negative_admin_id_zero")
def relaxed_admin_id_floor(doc: dict[str, Any]) -> None:
    _schema(doc, "UserActionById")["properties"]["id"]["minimum"] = 0


@mutant("schema_keywords", "negative_admin_id_zero")
def keyword_typo_minimum_of_admin_id(doc: dict[str, Any]) -> None:
    _rename_key(_schema(doc, "UserActionById")["properties"]["id"], "minimum", "minumum")


@mutant("negative_user_action_type", "negative_required_fields")
def relaxed_user_action_type(doc: dict[str, Any]) -> None:
    # One defect, two samples: with the enum gone UserActionById takes any type, so {"type": "promote", "id": 3} passes and so
    # does {"type": "perm", "id": 3}, the `perm` without `perms` that v3.1.0-pro refuses (it has the shape of a `del` or `reset`).
    del _schema(doc, "UserActionById")["properties"]["type"]["enum"]


@mutant("negative_max_items")
def relaxed_slots_max_items(doc: dict[str, Any]) -> None:
    _schema(doc, "CommitPayload")["properties"]["slots"]["properties"]["s"]["maxItems"] = 1000


@mutant("schema_keywords", "negative_max_items")
def keyword_typo_max_items_of_slots(doc: dict[str, Any]) -> None:
    slots = _schema(doc, "CommitPayload")["properties"]["slots"]["properties"]["s"]
    _rename_key(slots, "maxItems", "maxItem")


@mutant("negative_max_items")
def relaxed_user_actions_max_items(doc: dict[str, Any]) -> None:
    _schema(doc, "CommitPayload")["properties"]["users"]["properties"]["actions"]["maxItems"] = 1000


@mutant("negative_max_items")
def relaxed_alarm_sensors_max_items(doc: dict[str, Any]) -> None:
    _schema(doc, "CommitPayload")["properties"]["alarms"]["properties"]["sensors"]["maxItems"] = 1000


@mutant("negative_max_items")
def relaxed_calib_sensors_max_items(doc: dict[str, Any]) -> None:
    _schema(doc, "CalibUpdateRequest")["properties"]["sensors"]["maxItems"] = 1000


@mutant("negative_enum_values")
def relaxed_auth_err_enum(doc: dict[str, Any]) -> None:
    _schema(doc, "AuthError")["properties"]["err"]["enum"] = [1, 2, 3, 4, 5]


@mutant("positive_samples")
def auth_err_enum_without_3_and_5(doc: dict[str, Any]) -> None:
    # The board answers err 3 (sessions full) and err 5 (new password equal to the old one).
    _schema(doc, "AuthError")["properties"]["err"]["enum"] = [1, 2]


@mutant("negative_enum_values")
def relaxed_commit_status_enum(doc: dict[str, Any]) -> None:
    _schema(doc, "CommitResponse")["properties"]["status"]["enum"] = ["ok", "dry", "maybe"]


@mutant("positive_samples")
def commit_status_enum_without_dry(doc: dict[str, Any]) -> None:
    _schema(doc, "CommitResponse")["properties"]["status"]["enum"] = ["ok"]


@mutant("negative_enum_values")
def relaxed_slot_type_enum(doc: dict[str, Any]) -> None:
    del _schema(doc, "SlotEditItem")["properties"]["t"]["enum"]


@mutant("negative_enum_values")
def relaxed_login_redirect_enum(doc: dict[str, Any]) -> None:
    del _schema(doc, "LoginSuccessResponse")["properties"]["redirect"]["enum"]


@mutant("positive_samples", "negative_const_values")
def ok_const_turned_false(doc: dict[str, Any]) -> None:
    _schema(doc, "OkTrueResponse")["properties"]["ok"]["const"] = False


@mutant("negative_const_values")
def relaxed_login_ok_const(doc: dict[str, Any]) -> None:
    del _schema(doc, "LoginSuccessResponse")["properties"]["ok"]["const"]


@mutant("negative_const_values")
def relaxed_conflict_next_const(doc: dict[str, Any]) -> None:
    del _schema(doc, "CommitConflictError")["properties"]["next"]["const"]


@mutant("negative_required_fields")
def login_success_redirect_not_required(doc: dict[str, Any]) -> None:
    _schema(doc, "LoginSuccessResponse")["required"] = ["ok"]


@mutant("schema_keywords", "negative_required_fields")
def keyword_typo_required_of_login_success(doc: dict[str, Any]) -> None:
    _rename_key(_schema(doc, "LoginSuccessResponse"), "required", "requird")


@mutant("negative_required_fields")
def user_add_name_not_required(doc: dict[str, Any]) -> None:
    _schema(doc, "UserActionAdd")["required"] = ["type"]


@mutant("negative_required_fields")
def commit_reboot_not_required(doc: dict[str, Any]) -> None:
    _schema(doc, "CommitResponse")["required"] = ["status"]


@mutant("negative_required_fields")
def login_init_nonce_not_required(doc: dict[str, Any]) -> None:
    _schema(doc, "LoginInitResponse")["required"] = ["locked", "lockSec"]


# --- x-max-bytes: the limit in bytes, which maxLength (characters) leaves loose for a name with accents ---------

# The eight limits are written out in BYTE_LIMITS (below, with their generated mutants: delete, lower by one, raise by
# one). What stays here are the two defects that are not about one limit: a value that is not an integer and a keyword
# that is misspelled.


@mutant("positive_samples")
def byte_limit_not_an_integer(doc: dict[str, Any]) -> None:
    _schema(doc, "UserActionAdd")["properties"]["name"]["x-max-bytes"] = "15"


@mutant("negative_max_bytes")
def byte_limit_keyword_misspelled(doc: dict[str, Any]) -> None:
    # schema_keywords lets any x-* through, so a misspelled extension is silent there; only the sample sees the limit go.
    _rename_key(_schema(doc, "UserActionAdd")["properties"]["name"], "x-max-bytes", "x-max-byte")


@mutant("positive_samples")
def server_name_refused_by_the_schema(doc: dict[str, Any]) -> None:
    # `server` is an ordinary name on v3.0.4-pro, which the contract also describes, and only v3.1.0-pro refuses it (with
    # users.name in `rejected`): a `not` or a pattern that refuses it, in any case, makes the contract refuse what that firmware accepts.
    _schema(doc, "UserActionAdd")["properties"]["name"]["not"] = {"pattern": "^[sS][eE][rR][vV][eE][rR]$"}


@mutant("positive_samples")
def user_action_without_the_perm_alternative(doc: dict[str, Any]) -> None:
    # A UserAction that no longer lists `perm` refuses the action of v3.1.0-pro in every payload (UserAction and CommitPayload).
    alternatives = _schema(doc, "UserAction")["oneOf"]
    alternatives[:] = [a for a in alternatives if not str(a.get("$ref", "")).endswith("/UserActionPerm")]


def _t_port_of_commit_payload(doc: dict[str, Any]) -> dict[str, Any]:
    node: dict[str, Any] = _schema(doc, "CommitPayload")["properties"]["sys"]["properties"]["t_port"]
    return node


@mutant("positive_samples")
def t_port_without_the_empty_string(doc: dict[str, Any]) -> None:
    # v3.0.4-pro refused ""; v3.1.0-pro reads it as 0, so the contract has to take it.
    del _t_port_of_commit_payload(doc)["oneOf"][1]


@mutant("negative_t_port")
def t_port_takes_any_text(doc: dict[str, Any]) -> None:
    _t_port_of_commit_payload(doc)["oneOf"][1] = {"type": "string"}


@mutant("negative_t_port")
def t_port_takes_null(doc: dict[str, Any]) -> None:
    _t_port_of_commit_payload(doc)["oneOf"][0]["type"] = ["integer", "null"]


@mutant("negative_t_port")
def config_t_port_takes_the_empty_string(doc: dict[str, Any]) -> None:
    # GET /api/config sends the stored integer; the "" that a request may carry is not a value of the answer.
    _schema(doc, "ConfigResponse")["properties"]["t_port"]["type"] = ["integer", "string"]


@mutant("positive_samples")
def config_log_n_required(doc: dict[str, Any]) -> None:
    # v3.0.4-pro does not send log_n: requiring it makes the contract refuse the body of the firmware it still describes.
    _schema(doc, "ConfigResponse")["required"].append("log_n")


@mutant("negative_perms_ceiling")
def relaxed_perms_ceiling(doc: dict[str, Any]) -> None:
    doc["components"]["schemas"]["UserActionAdd"]["properties"]["perms"]["maximum"] = 65535


@mutant("negative_pin_uppercase")
def relaxed_pin_uppercase(doc: dict[str, Any]) -> None:
    del doc["components"]["schemas"]["UserActionAdd"]["properties"]["pin"]["pattern"]


@mutant("negative_pin_uppercase")
def relaxed_user_action_pin_uppercase(doc: dict[str, Any]) -> None:
    doc["components"]["schemas"]["UserActionPin"]["properties"]["pin"]["pattern"] = "^([0-9A-Za-z]{4,16})?$"


@mutant("negative_slot_range")
def relaxed_slot_range(doc: dict[str, Any]) -> None:
    doc["components"]["schemas"]["SlotEditItem"]["properties"]["i"]["maximum"] = 99


@mutant("negative_slot_range")
def relaxed_calib_slot_range(doc: dict[str, Any]) -> None:
    doc["components"]["schemas"]["CalibSensorEdit"]["properties"]["slot"]["maximum"] = 99


@mutant("negative_slot_range")
def relaxed_action_slot_param_range(doc: dict[str, Any]) -> None:
    params = doc["paths"]["/api/action"]["post"]["parameters"]
    slot_param = next(p for p in params if p.get("name") == "slot")
    slot_param["schema"]["maximum"] = 99


@mutant("negative_slot_range")
def relaxed_status_sensor_param_max(doc: dict[str, Any]) -> None:
    params = doc["paths"]["/api/status"]["get"]["parameters"]
    sensor_param = next(p for p in params if p.get("name") == "sensor")
    sensor_param["schema"]["maximum"] = 16


@mutant("negative_slot_range")
def relaxed_status_sensor_param_min(doc: dict[str, Any]) -> None:
    params = doc["paths"]["/api/status"]["get"]["parameters"]
    sensor_param = next(p for p in params if p.get("name") == "sensor")
    sensor_param["schema"]["minimum"] = -1


@mutant("negative_slot_range")
def relaxed_sensor_detail_slot_range(doc: dict[str, Any]) -> None:
    _schema(doc, "SensorDetailResponse")["properties"]["slot"]["maximum"] = 16


@mutant("negative_enum_values")
def status_cb_const_removed(doc: dict[str, Any]) -> None:
    del _schema(doc, "StatusSensor")["properties"]["cb"]["const"]


@mutant("negative_enum_values")
def sensor_detail_cb_enum_removed(doc: dict[str, Any]) -> None:
    del _schema(doc, "SensorDetailResponse")["properties"]["cb"]["enum"]


@mutant("negative_enum_values")
def calib_blocked_type_removed(doc: dict[str, Any]) -> None:
    del _schema(doc, "CalibSensor")["properties"]["blocked"]["type"]


@mutant("negative_enum_values")
def calib_default_type_removed(doc: dict[str, Any]) -> None:
    del _schema(doc, "CalibSensorEdit")["properties"]["default"]["type"]


@mutant("negative_enum_values")
def sensor_detail_cm_enum_removed(doc: dict[str, Any]) -> None:
    del _schema(doc, "SensorDetailChannel")["properties"]["cm"]["enum"]


@mutant("negative_enum_values")
def sensor_detail_err_enum_removed(doc: dict[str, Any]) -> None:
    del _schema(doc, "SensorDetailResponse")["properties"]["err"]["enum"]


@mutant("negative_hwid_charset")
def relaxed_hwid_charset(doc: dict[str, Any]) -> None:
    del doc["components"]["schemas"]["SlotEditItem"]["properties"]["hwId"]["pattern"]


@mutant("negative_hwid_charset")
def relaxed_calib_hwid_charset(doc: dict[str, Any]) -> None:
    del doc["components"]["schemas"]["CalibSensorEdit"]["properties"]["hwId"]["pattern"]


@mutant("negative_maint_window")
def relaxed_maint_window(doc: dict[str, Any]) -> None:
    doc["components"]["schemas"]["AlarmSensorEdit"]["properties"]["maint"]["maximum"] = 99999999


# --- controls: harmless edits the validator must keep accepting --------------------------------------------------


@control
def extra_valid_operation(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/probe"] = {"get": _probe_operation()}


@control
def required_response_description_with_ref_sibling(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/perms"]["get"]["responses"]["401"] = {
        "$ref": "#/components/responses/Unauthorized",
        "description": "Sobrescrita local",
    }


@control
def extension_on_path_item(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/users"]["x-internal"] = True


@control
def extension_in_every_object(doc: dict[str, Any]) -> None:
    # OpenAPI 3.1 allows x-* in every extensible object, so none of the key rules may refuse it.
    doc["x-probe"] = True
    doc["paths"]["/api/status"]["x-probe"] = True
    operation = doc["paths"]["/api/status"]["get"]
    operation["x-probe"] = True
    operation["parameters"][0]["x-probe"] = True
    doc["paths"]["/api/login"]["post"]["requestBody"]["x-probe"] = True
    response = doc["paths"]["/api/users"]["get"]["responses"]["200"]
    response["x-probe"] = True
    response["content"]["application/json"]["x-probe"] = True
    doc["paths"]["/api/login_init"]["get"]["responses"]["429"]["headers"]["Retry-After"]["x-probe"] = True


@control
def openapi_patch_version(doc: dict[str, Any]) -> None:
    doc["openapi"] = "3.1.1"


@control
def response_default(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/users"]["get"]["responses"]["default"] = {"description": "Erro inesperado"}


@control
def extra_response_header_documented(doc: dict[str, Any]) -> None:
    # The inventory is a floor: a header the firmware sends and the inventory does not list may be documented.
    doc["paths"]["/api/perms"]["get"]["responses"]["200"]["headers"] = {
        "Cache-Control": {"schema": {"type": "string"}}
    }


@control
def response_status_range(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/users"]["get"]["responses"]["2XX"] = {"description": "Qualquer sucesso"}


@control
def schema_key_inside_example_payload(doc: dict[str, Any]) -> None:
    # Example payloads are data: a key named "schema" in one is not a schema to validate.
    content = doc["paths"]["/api/users"]["get"]["responses"]["200"]["content"]["application/json"]
    content["example"] = {"schema": {"type": "strin"}}


@control
def schema_key_under_extension(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/users"]["get"]["x-probe"] = {"schema": {"type": "strin"}}


@control
def webhook_name_with_braces(doc: dict[str, Any]) -> None:
    # A webhook name is a label, not a URL template, so {id} needs no path parameter.
    doc["webhooks"]["probe/{id}"] = {"post": _probe_operation("probeHook")}


@text_control
def merge_key_is_not_a_duplicate(text: str) -> str:
    # "<<" merges let an explicit key override a merged one on purpose; that is not a repeated key.
    return text + "x-probe:\n  base: &base {a: 1}\n  derived:\n    <<: *base\n    a: 2\n"


# One property of each valid sample in POSITIVE_CASES, as (schema, property). Refusing that property in the
# spec must make that sample fail. Written out here, not read from the validator: a list taken from the
# validator would shrink together with it, and a sample deleted there would go unnoticed.
POSITIVE_GUARDS: tuple[tuple[str, str], ...] = (
    ("LoginInitResponse", "nonce"),
    ("LoginSuccessResponse", "redirect"),
    ("UserAccount", "perms"),
    ("SensorsResponse", "nslot"),
    ("AlarmsResponse", "sensors"),
    ("StatusResponse", "sys"),
    ("CommitPayload", "users"),
    ("CommitPayload", "slots"),
    ("CommitPayload", "alarms"),
    ("CommitPayload", "sys"),
    ("CommitResponse", "status"),
    ("ScanProgressResponse", "scanning"),
    ("ScanResultsResponse", "found"),
    ("ConfigResponse", "log_n"),
    ("ConfigResponse", "t_port"),
    ("AlarmLineEvent", "ts"),
    ("CalibUpdateRequest", "sensors"),
    ("CalibUpdateResponse", "version"),
    ("OkTrueResponse", "ok"),
    ("AuthError", "err"),
    ("LoginSlotsFullError", "retryAfter"),
    ("SectionForbiddenError", "section"),
    ("SensorDetailResponse", "slot"),
    ("LowRssiError", "rssi"),
)

# Schemas that are a oneOf and have a sample for each alternative: dropping any alternative must refuse its sample.
ONE_OF_SAMPLED: tuple[str, ...] = (
    "ActionResponse",
    "ForbiddenError",
    "CommitForbiddenError",
    "StatusOrSensorDetailResponse",
    "ActionUnavailableError",
)


def _drop_alternative(schema: str, index: int, doc: dict[str, Any]) -> None:
    del doc["components"]["schemas"][schema]["oneOf"][index]


# The /api/* routes the barrier of a pending password change lets through. Written out here, not read from the
# validator: the expectation of a generated mutant must not move together with the rule it judges.
BARRIER_EXEMPT = frozenset({"/api/login_init", "/api/login", "/api/perms", "/api/force_chpass"})


def _response_node(section: str, name: str, method: str, status: str, doc: dict[str, Any]) -> dict[str, Any]:
    """The response object of a status, with an internal $ref followed (the 503 of force_chpass is a component)."""
    node: dict[str, Any] = vo.resolve_local(doc, doc[section][name][method]["responses"][status])
    return node


def _delete_response(section: str, name: str, method: str, status: str, doc: dict[str, Any]) -> None:
    del doc[section][name][method]["responses"][status]


def _delete_header(section: str, name: str, method: str, status: str, header: str, doc: dict[str, Any]) -> None:
    del _response_node(section, name, method, status, doc)["headers"][header]


def _flip_header_required(section: str, name: str, method: str, status: str, header: str, doc: dict[str, Any]) -> None:
    node = _response_node(section, name, method, status, doc)["headers"][header]
    node["required"] = node.get("required") is not True


def _refuse_property(schema: str, prop: str, doc: dict[str, Any]) -> None:
    doc["components"]["schemas"][schema]["properties"][prop] = False


def _schema_field(schema: str, *route: str) -> tuple[str, ...]:
    """Where a field of a named schema sits in the spec: the key path from the root of the document."""
    return ("components", "schemas", schema, "properties", *route)


def _form_field(path: str, field: str) -> tuple[str, ...]:
    """Where a field of the form body of a POST operation sits: the body is inline, with no name of its own."""
    return ("paths", path, "post", "requestBody", "content", "application/x-www-form-urlencoded", "schema", "properties", field)


# Every x-max-bytes of the contract, written out (label, where it sits, limit in bytes), the firmware's limits of
# isValidName( ) and of the commit payload. Written out, not read from the spec: a limit deleted from the spec would
# vanish from a list read from it, together with its mutants. Each row yields three mutants, which delete the limit,
# lower it by one byte and raise it by one: the first and the last need a sample one byte over the limit, the middle one a
# sample exactly on it, in openapi/validate_openapi.py. _byte_limit_table_failures( ) holds the table to the spec both
# ways, so an x-max-bytes added there without a row, or a row the spec no longer backs, fails the gate.
BYTE_LIMITS: tuple[tuple[str, tuple[str, ...], int], ...] = (
    ("UserActionAdd.name", _schema_field("UserActionAdd", "name"), 15),
    ("UserAccount.name", _schema_field("UserAccount", "name"), 15),
    ("SlotEditItem.name", _schema_field("SlotEditItem", "name"), 31),
    ("CommitPayload.sys.name", _schema_field("CommitPayload", "sys", "properties", "name"), 31),
    ("CalibSensorEdit.name", _schema_field("CalibSensorEdit", "name"), 31),
    ("POST /api/login user", _form_field("/api/login", "user"), 31),
    ("POST /api/login_chpass user", _form_field("/api/login_chpass", "user"), 31),
    ("POST /api/commit_all _payload", _form_field("/api/commit_all", "_payload"), 6144),
)


def _node_at(doc: dict[str, Any], where: tuple[str | int, ...]) -> dict[str, Any]:
    node: Any = doc
    for key in where:
        node = node[key]
    assert isinstance(node, dict)
    return node


def _delete_byte_limit(where: tuple[str, ...], doc: dict[str, Any]) -> None:
    del _node_at(doc, where)["x-max-bytes"]


def _shift_byte_limit(where: tuple[str, ...], limit: int, delta: int, doc: dict[str, Any]) -> None:
    _node_at(doc, where)["x-max-bytes"] = limit + delta


def _byte_limits_of(node: Any, where: tuple[Any, ...] = ()) -> Iterator[tuple[tuple[Any, ...], Any]]:
    """Every x-max-bytes found in a document, as (where it sits, its value)."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "x-max-bytes":
                yield where, value
            else:
                yield from _byte_limits_of(value, (*where, key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _byte_limits_of(value, (*where, index))


def _byte_limit_table_failures(base_doc: dict[str, Any]) -> list[str]:
    """BYTE_LIMITS against the spec, both ways: nothing the spec limits is missing from the table, and no row is stale."""
    in_spec = dict(_byte_limits_of(base_doc))
    failures = []
    for label, where, limit in BYTE_LIMITS:
        if where not in in_spec:
            failures.append(f"BYTE_LIMITS cita {label}, mas a spec não tem x-max-bytes em {'/'.join(where)}")
        elif in_spec[where] != limit:
            failures.append(f"BYTE_LIMITS diz {limit} bytes para {label}, a spec diz {in_spec[where]!r}")
    listed = {where for _, where, _ in BYTE_LIMITS}
    for where in in_spec:
        if where not in listed:
            failures.append(
                f"a spec limita {'/'.join(map(str, where))} em x-max-bytes sem linha em BYTE_LIMITS: acrescente a linha, "
                "uma amostra exatamente no limite e outra 1 byte acima (openapi/validate_openapi.py)"
            )
    return failures


@dataclass(frozen=True)
class NumericRange:
    """One inclusive range of numbers that v3.1.0-pro put in the contract, written out from the limits of the firmware.

    `below` and `above` name the rule that owns the negative sample sitting one step outside each edge, and are None for an
    edge that no negative sample states. Each row yields up to four mutants, all one step from the real edge, which is the
    strictest test of a sample: relax the minimum and relax the maximum (each must be refused by the rule that owns the
    sample just outside that edge) and raise the minimum and lower the maximum (each must be refused by `positive_samples`,
    which needs a sample exactly on that edge). A sample that sits farther from the edge lets its mutant escape.
    """

    label: str
    where: tuple[str | int, ...]
    low: int
    high: int
    below: str | None
    above: str | None


# The ranges including the v3.3.0-pro grant limits, written out and not read from the spec: a range deleted from the spec would vanish from a list
# read from it, together with its mutants. The floor of UserActionPerm.perms (0) has no negative sample, the same gap that
# UserActionAdd.perms has, so only its other three mutants exist. _numeric_range_table_failures( ) holds each row to the spec; it
# does not look for ranges of the spec that the table lacks (the older ones have the mutants above).
NUMERIC_RANGES: tuple[NumericRange, ...] = (
    NumericRange(
        "UserActionAdd.perms", _schema_field("UserActionAdd", "perms"), 0, 32767, below=None, above="negative_perms_ceiling"
    ),
    NumericRange(
        "UserActionPerm.id",
        _schema_field("UserActionPerm", "id"),
        1,
        31,
        below="negative_admin_id_zero",
        above="negative_user_id_ceiling",
    ),
    NumericRange(
        "UserActionPerm.perms", _schema_field("UserActionPerm", "perms"), 0, 32767, below=None, above="negative_perms_ceiling"
    ),
    NumericRange(
        "CommitPayload.sys.log_n",
        _schema_field("CommitPayload", "sys", "properties", "log_n"),
        2,
        64,
        below="negative_log_n_range",
        above="negative_log_n_range",
    ),
    NumericRange(
        "ConfigResponse.log_n",
        _schema_field("ConfigResponse", "log_n"),
        2,
        64,
        below="negative_log_n_range",
        above="negative_log_n_range",
    ),
    NumericRange(
        "CommitPayload.sys.t_port",
        (*_schema_field("CommitPayload", "sys", "properties", "t_port"), "oneOf", 0),
        0,
        65535,
        below="negative_t_port",
        above="negative_t_port",
    ),
    NumericRange(
        "ConfigResponse.t_port",
        _schema_field("ConfigResponse", "t_port"),
        0,
        65535,
        below="negative_t_port",
        above="negative_t_port",
    ),
)


def _set_bound(where: tuple[str | int, ...], keyword: str, value: int, doc: dict[str, Any]) -> None:
    _node_at(doc, where)[keyword] = value


def _numeric_range_table_failures(base_doc: dict[str, Any]) -> list[str]:
    """NUMERIC_RANGES against the spec: each row names a node that has exactly the minimum and the maximum it says."""
    failures = []
    for row in NUMERIC_RANGES:
        try:
            node = _node_at(base_doc, row.where)
        except (KeyError, IndexError, TypeError, AssertionError):
            failures.append(f"NUMERIC_RANGES cita {row.label}, mas a spec não tem esse nó em {'/'.join(map(str, row.where))}")
            continue
        for keyword, expected in (("minimum", row.low), ("maximum", row.high)):
            if node.get(keyword) != expected:
                failures.append(f"NUMERIC_RANGES diz {keyword} {expected} para {row.label}, a spec diz {node.get(keyword)!r}")
    return failures


@dataclass(frozen=True)
class AnswerShape:
    """What the contract states about one answer the board sends with a fixed shape, written out from the firmware's JSON.

    Every answer listed is closed (additionalProperties: false). `consts` maps each property that is a constant to the
    rule that owns the sample which states it; `enums` names the properties whose value is one of a closed set.
    """

    required: tuple[str, ...]
    consts: dict[str, str]
    enums: tuple[str, ...] = ()


_CONST_RULE = "negative_const_values"

# The nine closed answers (the three 403 bodies, the 409 of the barrier and the five forms of the 200 of /api/action), one
# row each, written out and not read from the spec: a restriction deleted from the spec would vanish from a list read from
# it, together with its mutants. Each row yields one mutant per restriction (closure, each required field, each constant,
# each enum), and each mutant removes just that restriction and must be caught by the rule of its kind: that is what holds
# the samples of CLOSED_ANSWERS (openapi/validate_openapi.py) to their restrictions. _answer_shape_table_failures( ) holds
# each row to the spec, so a restriction added to a schema without a row fails the gate.
ANSWER_SHAPES: dict[str, AnswerShape] = {
    "PasswordChangeRequiredError": AnswerShape(
        ("error", "next"), {"error": _CONST_RULE, "next": "negative_barrier_next_route"}
    ),
    "PermissionDeniedError": AnswerShape(("error",), {"error": _CONST_RULE}),
    "SectionForbiddenError": AnswerShape(("error", "section"), {"error": _CONST_RULE}, enums=("section",)),
    "LicenseRequiredError": AnswerShape(
        ("error", "licensed", "verdict"), {"error": _CONST_RULE, "licensed": _CONST_RULE}, enums=("verdict",)
    ),
    "OkTrueResponse": AnswerShape(("ok",), {"ok": _CONST_RULE}),
    "ActionBusyResponse": AnswerShape(("busy",), {"busy": _CONST_RULE}),
    "ScanProgressResponse": AnswerShape(
        ("scanning", "step", "total", "pin", "bus", "found"), {"scanning": _CONST_RULE}
    ),
    "ScanResultsResponse": AnswerShape(("scanning", "found"), {"scanning": _CONST_RULE}),
    "SensorAcceptResponse": AnswerShape(("ok", "epoch_moved"), {"ok": _CONST_RULE}),
    "LowRssiError": AnswerShape(("ok", "error", "rssi", "min"), {"ok": _CONST_RULE, "error": _CONST_RULE}),
}

# Rules that fire besides the one of the kind, for the mutants that are one defect seen by two samples. Each is a real
# overlap of the oneOf of /api/action or of the 403, with the reason; a name here that no mutant has fails the gate.
ANSWER_OVERLAPS: dict[str, frozenset[str]] = {
    # With OkTrueResponse open, {"ok":true,"busy":true} matches it alone (negative_action_body_mixed) and the real answer of
    # sensor_accept, {"ok":true,"epoch_moved":false}, matches it and SensorAcceptResponse, so oneOf refuses it.
    "delete_closure[OkTrueResponse]": frozenset({"negative_action_body_mixed", "positive_samples"}),
    # With ActionBusyResponse open, {"ok":true,"busy":true} matches it alone.
    "delete_closure[ActionBusyResponse]": frozenset({"negative_action_body_mixed"}),
    # Without epoch_moved required, {"ok":true} matches SensorAcceptResponse and OkTrueResponse alike, so oneOf refuses it.
    "drop_required[SensorAcceptResponse.epoch_moved]": frozenset({"positive_samples"}),
    # Without its constant, PermissionDeniedError takes {"error":"License required"}: the sample of an incomplete licence body.
    "delete_const[PermissionDeniedError.error]": frozenset({"negative_forbidden_license_incomplete"}),
    # In the oneOf of the 403 of commit_all, with PermissionDeniedError open {"error":"Forbidden","section":"net"} matches it
    # and SectionForbiddenError (the oneOf refuses it) and {"error":"Forbidden","section":"files"} matches it alone.
    "delete_closure[PermissionDeniedError]": frozenset({"positive_samples", "negative_enum_values"}),
    # Without section required, {"error":"Forbidden"} matches SectionForbiddenError and PermissionDeniedError alike.
    "drop_required[SectionForbiddenError.section]": frozenset({"positive_samples"}),
}


def _delete_closure(schema: str, doc: dict[str, Any]) -> None:
    del _schema(doc, schema)["additionalProperties"]


def _drop_required(schema: str, field: str, doc: dict[str, Any]) -> None:
    _schema(doc, schema)["required"].remove(field)


def _delete_keyword(schema: str, prop: str, keyword: str, doc: dict[str, Any]) -> None:
    del _schema(doc, schema)["properties"][prop][keyword]


def _answer_shape_table_failures(base_doc: dict[str, Any]) -> list[str]:
    """ANSWER_SHAPES against the spec: a row says what its schema states, no more and no less."""
    failures = []
    schemas = base_doc["components"]["schemas"]
    for name, shape in ANSWER_SHAPES.items():
        node = schemas.get(name)
        if not isinstance(node, dict):
            failures.append(f"ANSWER_SHAPES cita {name}, que a spec não tem")
            continue
        props = node.get("properties") or {}
        stated = {
            "additionalProperties: false": node.get("additionalProperties") is False,
            "required": sorted(node.get("required") or []),
            "const": sorted(p for p, v in props.items() if "const" in v),
            "enum": sorted(p for p, v in props.items() if "enum" in v),
        }
        written = {
            "additionalProperties: false": True,
            "required": sorted(shape.required),
            "const": sorted(shape.consts),
            "enum": sorted(shape.enums),
        }
        for what, value in written.items():
            if stated[what] != value:
                failures.append(f"ANSWER_SHAPES diz {value} em {name} ({what}), a spec diz {stated[what]}")
    return failures


def _generated_mutants(base_doc: dict[str, Any]) -> list[Mutant]:
    """One deletion mutant per operation found in the spec itself, plus one per POSITIVE_GUARDS entry.

    The operations come from the spec, not from EXPECTED_OPERATIONS: the validator's inventory is what is
    under test, and a mutant list read from it would shrink together with it.
    """
    hint = "se a operação é nova, acrescente-a a EXPECTED_OPERATIONS em openapi/validate_openapi.py"
    mutants = []
    for section, name, method, _ in vo.iter_operations(base_doc):
        label = f"{method.upper()} {name}" if section == "paths" else f"{method.upper()} webhook {name}"
        mutants.append(
            Mutant(
                f"delete_operation[{label}]",
                frozenset({"operations_inventory"}),
                doc=partial(_delete_operation, section, name, method),
                hint=hint,
            )
        )
    guard_hint = "a amostra desse schema saiu de POSITIVE_CASES em openapi/validate_openapi.py?"
    for schema, prop in POSITIVE_GUARDS:
        mutants.append(
            Mutant(
                f"refuse_sample[{schema}.{prop}]",
                frozenset({"positive_samples"}),
                doc=partial(_refuse_property, schema, prop),
                hint=guard_hint,
            )
        )
    inventory_hint = "se o status ou o cabeçalho é novo, acrescente-o a EXPECTED_RESPONSES em openapi/validate_openapi.py"
    for section, name, method, op in vo.iter_operations(base_doc):
        label = f"{method.upper()} {name}" if section == "paths" else f"{method.upper()} webhook {name}"
        barred = section == "paths" and name.startswith("/api/") and name not in BARRIER_EXEMPT
        for status, response in op["responses"].items():
            rules = {"responses_inventory"}
            if len(op["responses"]) == 1:
                rules = {"operation_responses"}  # the only answer: no responses left, which that rule owns
            if status == "409" and barred:
                rules.add("password_barrier")
            mutants.append(
                Mutant(
                    f"delete_response[{label} -> {status}]",
                    frozenset(rules),
                    doc=partial(_delete_response, section, name, method, status),
                    hint=inventory_hint,
                )
            )
            for header in vo.resolve_local(base_doc, response).get("headers") or {}:
                for kind, fn in (("delete_header", _delete_header), ("flip_header_required", _flip_header_required)):
                    mutants.append(
                        Mutant(
                            f"{kind}[{label} -> {status} {header}]",
                            frozenset({"responses_inventory"}),
                            doc=partial(fn, section, name, method, status, header),
                            hint=inventory_hint,
                        )
                    )
    for schema in ONE_OF_SAMPLED:
        for index, alternative in enumerate(base_doc["components"]["schemas"][schema]["oneOf"]):
            target = str(alternative["$ref"]).rsplit("/", 1)[-1]
            mutants.append(
                Mutant(
                    f"drop_alternative[{schema}.{target}]",
                    frozenset({"positive_samples"}),
                    doc=partial(_drop_alternative, schema, index),
                    hint=guard_hint,
                )
            )
    limit_hint = "falta a amostra exatamente no limite (POSITIVE_CASES) ou a de 1 byte acima (NEGATIVE_CASES) em openapi/validate_openapi.py"
    for label, where, limit in BYTE_LIMITS:
        for kind, rule, make in (
            ("delete", "negative_max_bytes", partial(_delete_byte_limit, where)),
            ("lower", "positive_samples", partial(_shift_byte_limit, where, limit, -1)),
            ("raise", "negative_max_bytes", partial(_shift_byte_limit, where, limit, 1)),
        ):
            mutants.append(Mutant(f"{kind}_byte_limit[{label}]", frozenset({rule}), doc=make, hint=limit_hint))
    range_hint = (
        "falta a amostra exatamente na borda (POSITIVE_CASES) ou a de um passo para fora (NEGATIVE_CASES) "
        "em openapi/validate_openapi.py"
    )
    for row in NUMERIC_RANGES:
        if row.below is not None:
            mutants.append(
                Mutant(
                    f"relax_minimum[{row.label}]",
                    frozenset({row.below}),
                    doc=partial(_set_bound, row.where, "minimum", row.low - 1),
                    hint=range_hint,
                )
            )
        if row.above is not None:
            mutants.append(
                Mutant(
                    f"relax_maximum[{row.label}]",
                    frozenset({row.above}),
                    doc=partial(_set_bound, row.where, "maximum", row.high + 1),
                    hint=range_hint,
                )
            )
        mutants.append(
            Mutant(
                f"raise_minimum[{row.label}]",
                frozenset({"positive_samples"}),
                doc=partial(_set_bound, row.where, "minimum", row.low + 1),
                hint=range_hint,
            )
        )
        mutants.append(
            Mutant(
                f"lower_maximum[{row.label}]",
                frozenset({"positive_samples"}),
                doc=partial(_set_bound, row.where, "maximum", row.high - 1),
                hint=range_hint,
            )
        )
    # The `perm` action of v3.1.0-pro is closed, has three required fields and a constant type: one mutant removes each, and the
    # sample of NEGATIVE_CASES that states it must then be taken. (Not a row of ANSWER_SHAPES: those are answers of the board.)
    perm_hint = "falta a amostra que enuncia a restrição de `perm` (NEGATIVE_CASES em openapi/validate_openapi.py)"
    for field in ("type", "id", "perms"):
        mutants.append(
            Mutant(
                f"drop_required[UserActionPerm.{field}]",
                frozenset({"negative_required_fields"}),
                doc=partial(_drop_required, "UserActionPerm", field),
                hint=perm_hint,
            )
        )
    mutants.append(
        Mutant(
            "delete_closure[UserActionPerm]",
            frozenset({"negative_closed_shapes"}),
            doc=partial(_delete_closure, "UserActionPerm"),
            hint=perm_hint,
        )
    )
    mutants.append(
        Mutant(
            "delete_const[UserActionPerm.type]",
            frozenset({"negative_user_action_type"}),
            doc=partial(_delete_keyword, "UserActionPerm", "type", "const"),
            hint=perm_hint,
        )
    )
    shape_hint ="falta a amostra que enuncia a restrição (CLOSED_ANSWERS e NEGATIVE_CASES em openapi/validate_openapi.py)"

    def add_restriction(kind: str, label: str, rule: str, make: Mutate) -> None:
        name = f"{kind}[{label}]"
        rules = frozenset({rule}) | ANSWER_OVERLAPS.get(name, frozenset())
        mutants.append(Mutant(name, rules, doc=make, hint=shape_hint))

    for schema, shape in ANSWER_SHAPES.items():
        add_restriction("delete_closure", schema, "negative_closed_shapes", partial(_delete_closure, schema))
        for field in shape.required:
            add_restriction(
                "drop_required", f"{schema}.{field}", "negative_required_fields", partial(_drop_required, schema, field)
            )
        for prop, rule in shape.consts.items():
            add_restriction("delete_const", f"{schema}.{prop}", rule, partial(_delete_keyword, schema, prop, "const"))
        for prop in shape.enums:
            add_restriction(
                "delete_enum", f"{schema}.{prop}", "negative_enum_values", partial(_delete_keyword, schema, prop, "enum")
            )
    return mutants


def _raises_with(fn: Callable[[dict[str, Any]], Any], doc: dict[str, Any], rule: str) -> bool:
    try:
        fn(doc)
    except AssertionError as exc:  # SpecError is an AssertionError, which is what older callers catch
        return f"[{rule}]" in str(exc)
    return False


def _entry_point_failures(base_doc: dict[str, Any]) -> list[str]:
    """The pieces around the rules.

    validate_structure and validate_samples are the entry points older callers (and the acceptance battery)
    use: they must return on the real spec and raise, naming the rule, when a rule fires. Report.add must
    refuse an id the registry does not know, or a typo would create a rule no mutant can reach.
    """
    failures: list[str] = []
    try:
        vo.validate_structure(base_doc)
        counts = vo.validate_samples(base_doc)
    except AssertionError as exc:
        return [f"validate_structure/validate_samples reprovaram a spec real: {exc}"]
    if counts != (len(vo.POSITIVE_CASES), len(vo.NEGATIVE_CASES)):
        failures.append(f"validate_samples devolveu {counts}, não as contagens de POSITIVE_CASES/NEGATIVE_CASES")
    if set(vo.EXPECTED_RESPONSES) != set(vo.EXPECTED_OPERATIONS):
        failures.append("EXPECTED_RESPONSES e EXPECTED_OPERATIONS não listam as mesmas operações")
    no_title = copy.deepcopy(base_doc)
    del no_title["info"]["title"]
    if not _raises_with(vo.validate_structure, no_title, "info_fields"):
        failures.append("validate_structure não levantou SpecError com [info_fields] para info.title ausente")
    relaxed = copy.deepcopy(base_doc)
    relaxed["components"]["schemas"]["UserActionAdd"]["properties"]["perms"]["maximum"] = 65535
    if not _raises_with(vo.validate_samples, relaxed, "negative_perms_ceiling"):
        failures.append("validate_samples não levantou SpecError com [negative_perms_ceiling] para o teto relaxado")
    try:
        vo.load_spec("? [a, b]\n: 1\n")
    except yaml.YAMLError:
        pass
    except Exception as exc:  # noqa: BLE001
        failures.append(f"load_spec deveria recusar chave não hashável com yaml.YAMLError, não {type(exc).__name__}")
    else:
        failures.append("load_spec aceitou uma chave YAML não hashável")
    try:
        vo.Report().add("__not_a_rule__", "x", "y")
    except KeyError:
        pass
    else:
        failures.append("Report.add aceitou um id de regra que RULES não declara")
    return failures


def _findings(doc: dict[str, Any], load_findings: list[vo.Finding]) -> list[vo.Finding]:
    return [*load_findings, *vo.structure_findings(doc), *vo.sample_findings(doc)]


def _abort(message: str) -> NoReturn:
    """The gate itself is broken, which is not a verdict about the validator: stderr and exit code 2."""
    print(f"FAIL: {message}", file=sys.stderr)
    raise SystemExit(2)


def _apply(m_name: str, fn: Callable[[Any], Any], arg: Any) -> Any:
    try:
        return fn(arg)
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
        _abort(f"mutante '{m_name}' não se aplica à spec atual (âncora mudou?): {exc!r}")


def _evaluate(
    name: str, base_doc: dict[str, Any], base_text: str, doc_fn: Mutate | None, text_fn: MutateText | None
) -> list[vo.Finding]:
    if text_fn is not None:
        mutated_text = _apply(name, text_fn, base_text)
        if mutated_text == base_text:
            _abort(f"mutante '{name}' não alterou a spec; ele não testa nada")
        try:
            doc, load_findings = vo.load_spec(mutated_text)
        except vo.SpecError as exc:
            return exc.findings
        return _findings(doc, load_findings)
    assert doc_fn is not None
    mutated = copy.deepcopy(base_doc)
    _apply(name, doc_fn, mutated)
    if mutated == base_doc:
        _abort(f"mutante '{name}' não alterou a spec; ele não testa nada")
    return _findings(mutated, [])


def main() -> int:
    try:
        base_text = SPEC_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"FAIL: não foi possível ler {SPEC_PATH}: {exc}", file=sys.stderr)
        return 2
    base_doc, base_load = vo.load_spec(base_text)

    # The baseline must be clean, or every verdict below would mean nothing.
    baseline = _findings(base_doc, base_load)
    if baseline:
        print("FAIL: a spec real já reprova; corrija-a antes de julgar os mutantes:", file=sys.stderr)
        for finding in baseline:
            print(f"  {finding}", file=sys.stderr)
        return 1

    mutants = [*MUTANTS, *_generated_mutants(base_doc)]
    names = [m.name for m in mutants] + [name for name, _, _ in CONTROLS]
    repeated = sorted({n for n in names if names.count(n) > 1})
    if repeated:
        print(f"FAIL: nomes de mutante repetidos: {', '.join(repeated)}", file=sys.stderr)
        return 2

    failures: list[str] = []
    for m in mutants:
        fired = {f.rule for f in _evaluate(m.name, base_doc, base_text, m.doc, m.text)}
        if fired == m.rules:
            continue
        expected = ", ".join(sorted(m.rules))
        hint = f" ({m.hint})" if m.hint else ""
        if not fired:
            failures.append(f"mutante '{m.name}' escapou: nenhuma regra disparou, esperado {expected}{hint}")
        else:
            failures.append(
                f"mutante '{m.name}' pego pelas regras erradas: esperado {expected}, obtido {', '.join(sorted(fired))}"
            )

    for name, doc_fn, text_fn in CONTROLS:
        fired_findings = _evaluate(name, base_doc, base_text, doc_fn, text_fn)
        if fired_findings:
            failures.append(f"controle '{name}' deveria passar, mas reprovou: {fired_findings[0]}")

    failures.extend(_entry_point_failures(base_doc))
    failures.extend(_byte_limit_table_failures(base_doc))
    failures.extend(_numeric_range_table_failures(base_doc))
    failures.extend(_answer_shape_table_failures(base_doc))
    stale = sorted(set(ANSWER_OVERLAPS) - {m.name for m in mutants})
    if stale:
        failures.append(f"ANSWER_OVERLAPS cita mutantes que não existem: {', '.join(stale)}")

    covered = {rule for m in mutants for rule in m.rules}
    uncovered = sorted(set(vo.RULES) - covered)
    if uncovered:
        failures.append(f"regras sem mutante: {', '.join(uncovered)}")
    unknown = sorted(covered - set(vo.RULES))
    if unknown:
        failures.append(f"mutantes citam regras que o validador não declara: {', '.join(unknown)}")

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1

    print(
        f"OK: check_openapi_mutants ({len(mutants)}/{len(mutants)} mutantes rejeitados pela regra certa, "
        f"{len(vo.RULES)}/{len(vo.RULES)} regras com mutante, {len(CONTROLS)}/{len(CONTROLS)} controles aceitos)"
    )
    return 0


def run() -> int:
    try:
        return main()
    except Exception:
        # An exception here is the validator or the gate failing, never a mutant caught: keep the trace, exit 2.
        traceback.print_exc()
        print("FAIL: exceção dentro do validador ou do portão; isto não conta como mutante pego", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(run())
