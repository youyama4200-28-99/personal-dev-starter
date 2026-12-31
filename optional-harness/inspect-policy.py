"""Inspect the static policy and answer contract without a target checkout."""
import argparse
import json
import os
import stat
import sys

# Keep this diagnostic read-only even when Python is invoked without -B.
sys.dont_write_bytecode = True
import gate as g


MAX_JSON_BYTES = 128 * 1024
MAX_JSON_DEPTH = 64
MAX_POLICY_PATHS = 1024


class InputError(Exception):
    def __init__(self, reason, source=None):
        self.problem = {"reason": reason}
        if source is not None:
            self.problem["input"] = source


class DuplicateKey(ValueError):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise InputError("invalid-arguments")


class StoreOnce(argparse.Action):
    def __call__(self, parser, namespace, value, option_string=None):
        if getattr(namespace, self.dest) is not None:
            raise InputError("invalid-arguments")
        setattr(namespace, self.dest, value)


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateKey
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError


def validate_json_value(value, remaining=MAX_JSON_DEPTH):
    if isinstance(value, str):
        # The decoder accepts escaped lone surrogates, which cannot encode as UTF-8.
        value.encode("utf-8")
    elif isinstance(value, (list, dict)):
        if remaining == 0:
            raise ValueError
        if isinstance(value, dict):
            for key in value:
                key.encode("utf-8")
            value = value.values()
        for item in value:
            validate_json_value(item, remaining - 1)


def read_object(path, source):
    if os.path.basename(path) in ("", ".", ".."):
        raise InputError("not-regular-file", source)
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            raise InputError("not-regular-file", source)
        with open(path, "rb") as stream:
            data = stream.read(MAX_JSON_BYTES + 1)
    except OSError:
        raise InputError("unreadable-file", source) from None
    if len(data) > MAX_JSON_BYTES:
        raise InputError("input-too-large", source)
    try:
        value = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_keys,
                           parse_constant=reject_constant)
        validate_json_value(value)
    except DuplicateKey:
        raise InputError("duplicate-key", source) from None
    except (ValueError, RecursionError):
        raise InputError("invalid-json", source) from None
    if not isinstance(value, dict):
        raise InputError("expected-object", source)
    return value


def answer_problems(policy, answers, expected):
    if policy["operation"] == "none":
        return [] if answers is None else [{"reason": "unexpected-answers"}]
    if answers is None:
        return [{"reason": "answers-required"}]

    choices = g.TERMS[policy["operation"]]
    problems = []
    for field, allowed in choices.items():
        if field not in answers:
            reason = "missing-answer"
        elif answers[field] not in allowed:
            reason = "invalid-answer"
        elif answers[field] != expected[field]:
            reason = "different-answer"
        else:
            continue
        problems.append({"reason": reason, "field": field})
    extra = len(answers.keys() - choices.keys())
    if extra:
        problems.append({"reason": "extra-answers", "count": extra})
    if not problems:
        try:
            g.check_answers(policy, answers)
        except g.Block:
            raise InputError("invalid-policy", "policy") from None
    return problems


def inspect_policy(policy_path, answers_path):
    policy = read_object(policy_path, "policy")
    # Bound the pairwise comparisons that the gate uses to detect path overlaps.
    path_groups = (policy.get(key) for key in ("data", "protected", "tests", "sources"))
    if sum(len(group) for group in path_groups if isinstance(group, list)) > MAX_POLICY_PATHS:
        raise InputError("too-many-paths", "policy")
    try:
        g.policy(policy)
    except g.Block as exc:
        reason = "unsupported-decision-rule" if str(exc) == "unsupported-decision-rule" else "invalid-policy"
        raise InputError(reason, "policy") from None

    answers = read_object(answers_path, "answers") if answers_path is not None else None
    expected, code = g.rule(policy) if policy["operation"] != "none" else (None, None)
    problems = answer_problems(policy, answers, expected)
    return {
        "status": "mismatch" if problems else "match",
        "operation": policy["operation"],
        "decisionRule": policy.get("decisionRule"),
        "directChecks": g.required_checks(policy),
        "expectedAnswers": expected,
        "checkSha256": g.digest(code.encode("utf-8")) if code is not None else None,
        "problems": problems,
    }


def main():
    parser = Parser(prog="inspect-policy.py", allow_abbrev=False, description=__doc__)
    parser.add_argument("--policy", action=StoreOnce, required=True)
    parser.add_argument("--answers", action=StoreOnce)
    try:
        args = parser.parse_args()
        report = inspect_policy(args.policy, args.answers)
        exit_code = 1 if report["problems"] else 0
    except InputError as exc:
        report = {"status": "invalid-input", "problems": [exc.problem]}
        exit_code = 2
    print(json.dumps({"inspection": "static-policy", **report}, indent=2))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
