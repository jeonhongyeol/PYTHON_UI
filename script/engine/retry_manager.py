"""At most two repairs: the same model once, then one alternate. The last good source stays if both fail."""
from engine.code_validator import validate


def repair(original, generate, current, alternate, start=1, end=None, expect_name=None, cancel=None):
    errors = []
    produced = 0
    for model in (current, current, alternate):
        if cancel is not None and cancel():
            return _stop(original, produced, errors, True)
        candidate = generate(model)
        produced += 1
        report = validate(original, candidate, start, end, expect_name)
        if report["ok"]:
            return {"ok": True, "code": candidate, "model": model, "retries": produced - 1,
                    "errors": errors, "report": report, "cancelled": False}
        errors.append({"model": model, "checks": report["checks"]})
        if produced >= 3:
            break
    return _stop(original, produced, errors, False)


def _stop(original, produced, errors, cancelled):
    return {"ok": False, "code": original, "retries": max(0, produced - 1), "errors": errors, "cancelled": cancelled}
