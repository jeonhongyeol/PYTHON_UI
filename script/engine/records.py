"""JSON, DataFrame and text operations. Keep pandas lazy on startup."""

import datetime as dt
import html
import json
import re
import unicodedata
from copy import deepcopy
from urllib.parse import urljoin


def pandas():
    import pandas as pd

    return pd


def decode(text):
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON {exc.lineno}행 {exc.colno}열: {exc.msg}") from exc


def chunks(rows, size):
    if size < 1:
        raise ValueError("묶음 크기 확인")
    from itertools import islice

    it = iter(rows)
    while part := list(islice(it, size)):
        yield part


def flatten(row):
    out = {}

    def visit(obj, path):
        for k, v in obj.items():
            name = path + k
            if isinstance(v, dict):
                visit(v, name + ".")
            elif name in out:
                raise ValueError("열 이름 충돌")
            else:
                out[name] = v

    visit(row, "")
    return out


def mixed(rows):
    types = {}
    for row in rows:
        for k, v in row.items():
            types.setdefault(k, set()).add(type(v).__name__)
    return {k: sorted(v) for k, v in types.items() if len(v) > 1}


def drift(row, baseline):
    return {
        "removed": sorted(set(baseline) - row.keys()),
        "added": sorted(row.keys() - set(baseline)),
        "changed": sorted(
            k for k in row.keys() & baseline.keys() if type(row[k]) != type(baseline[k])
        ),
    }


def rename(row, mapping):
    result = {mapping.get(k, k): v for k, v in row.items()}
    if len(result) != len(row):
        raise ValueError("열 이름 충돌")
    return result


def nested(row, path, value):
    result = deepcopy(row)
    cursor = result
    for k in path[:-1]:
        cursor = cursor[k]
    cursor[path[-1]] = value
    return result


def dates(start, end):
    day = dt.date.fromisoformat(start)
    last = dt.date.fromisoformat(end)
    while day <= last:
        yield day.isoformat()
        if day == last:
            break
        day += dt.timedelta(days=1)


def epoch(number, unit=None):
    if unit is None:
        unit = "ms" if abs(number) >= 10**11 else "s"
    if unit not in ("ms", "s"):
        raise ValueError("초 또는 밀리초 필요")
    return dt.datetime.fromtimestamp(number / (1000 if unit == "ms" else 1), dt.UTC)


def korea(value):
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.UTC)
    return value.astimezone(dt.timezone(dt.timedelta(hours=9)))


def reorder(df, columns):
    if len(columns) != len(df.columns) or set(columns) != set(df.columns):
        raise ValueError("전체 열 순서 확인")
    return df.loc[:, columns]


def latest(df, key, date):
    order = (
        pandas()
        .to_datetime(df[date], utc=True)
        .sort_values(kind="stable", na_position="first")
        .index
    )
    if not df.index.is_unique:
        raise ValueError("행 인덱스 중복")
    return df.loc[order].drop_duplicates(key, keep="last")


def anti(df, right, key):
    merged = df.merge(
        right[[key]].drop_duplicates(), how="left", on=key, indicator=True
    )
    return merged.loc[merged["_merge"] == "left_only", df.columns]


def diff(df, right, key):
    a, b = df.set_index(key), right.set_index(key)
    if not a.index.is_unique or not b.index.is_unique:
        raise ValueError("행 인덱스 중복")
    shared = a.index.intersection(b.index)
    return a.loc[shared].compare(b.loc[shared])


def downcast(series):
    pd = pandas()
    small = pd.to_numeric(series, downcast="integer")
    if not small.astype(series.dtype).equals(series):
        raise ValueError("정밀도 손실")
    return small


JSON = {
    1: decode,
    5: lambda arr, index: arr[index],
    6: lambda row, key: row[key],
    7: lambda row, key, default=None: row.get(key, default),
    8: lambda row, key: (
        "missing" if key not in row else "null" if row[key] is None else "value"
    ),
    9: lambda row, keys: {k: row[k] for k in keys},
    10: rename,
    11: flatten,
    12: lambda row, key: [{**row, key: v} for v in row[key]],
    13: lambda row, key, parent: [{**child, parent: row[parent]} for child in row[key]],
    15: lambda obj: [{"key": k, "value": v} for k, v in obj.items()],
    16: mixed,
    17: lambda row, keys: sorted(set(keys) - row.keys()),
    18: drift,
    19: lambda lines: (decode(line) for line in lines if line.strip()),
    20: chunks,
}

DF = {
    1: lambda rows: pandas().DataFrame.from_records(rows),
    2: lambda df, columns: df.loc[:, columns],
    3: lambda df, mapping: df.rename(columns=mapping, errors="raise"),
    4: reorder,
    5: lambda df, columns: df.drop(columns=columns),
    6: lambda s: pandas().to_numeric(s),
    7: lambda s: pandas().to_numeric(s).astype("Int64"),
    8: lambda s: s.astype("category"),
    11: lambda df, key, values: df[df[key].isin(values)],
    12: lambda df, key, text: df[
        df[key].astype("string").str.contains(text, regex=False, na=False)
    ],
    13: lambda df, keys: df.dropna(subset=keys),
    14: lambda df, value: df.fillna(value),
    15: lambda df, group, key: df.groupby(group)[key].ffill(),
    16: lambda df, keys: df[df.duplicated(keys, keep=False)],
    18: latest,
    20: lambda df, group, key: df.groupby(group)[key].rank(
        method="dense", ascending=False
    ),
    21: lambda df, group, key, n: (
        df.sort_values(key, ascending=False).groupby(group).head(n)
    ),
    22: lambda df, right, key: df.merge(right, on=key, how="left"),
    23: lambda df, right, key: df.merge(right, on=key, how="inner"),
    24: lambda df, right, key: df.merge(right, on=key, how="outer"),
    25: anti,
    26: lambda df, key: not df.duplicated(key).any(),
    27: lambda frames: pandas().concat(frames, ignore_index=True),
    28: diff,
    29: lambda df, group, key: df.groupby(group)[key].agg(["sum", "mean"]),
    30: lambda df, group, key: df.groupby(group)[key].nunique(),
    31: lambda df, index, columns, values: df.pivot_table(
        index=index, columns=columns, values=values, aggfunc="sum"
    ),
    32: lambda df, keys: df.melt(id_vars=keys),
    33: lambda df, key: df.explode(key, ignore_index=True),
    34: lambda s, window: s.rolling(window).mean(),
    35: lambda df, group, key: df.groupby(group)[key].cumsum(),
    36: lambda df, num, den: df[num].div(df[den].where(df[den] != 0)),
    37: lambda df, n, seed=0: df.sample(n=n, random_state=seed),
    38: lambda df: df.memory_usage(index=False, deep=True),
    39: downcast,
    40: lambda frames, group, key: (
        pandas()
        .concat([f.groupby(group)[key].sum() for f in frames])
        .groupby(level=0)
        .sum()
    ),
}

PAG = {
    2: lambda page, limit: {"offset": (page - 1) * limit, "limit": limit},
    3: lambda state, cursor: {**state, "cursor": cursor},
    4: lambda url, next_url: urljoin(url, next_url),
    5: lambda body, page: {**body, "page": page},
    6: nested,
    7: lambda count, total: count >= total,
    8: lambda page, last: page >= last,
    9: lambda obj: obj["hasMore"] is False,
    12: lambda cursor, seen: cursor in seen,
    14: lambda checkpoint: checkpoint["completed"] + 1,
    15: lambda rows, key, previous: [r for r in rows if r[key] not in previous],
}

TXT = {
    1: lambda s: s.strip(),
    2: lambda s: " ".join(s.split()),
    3: lambda s: unicodedata.normalize("NFKC", s),
    4: html.unescape,
    5: lambda s, pattern: [m.groups() for m in re.finditer(pattern, s)],
    6: lambda s, mapping: (
        re.sub(
            "|".join(map(re.escape, sorted(mapping, key=len, reverse=True))),
            lambda m: mapping[m[0]],
            s,
        )
        if mapping
        else s
    ),
    7: lambda s, sep: s.split(sep),
    8: lambda parts, sep=" ": sep.join(map(str, parts)),
    9: lambda s, width: str(s).zfill(width),
    10: lambda values: pandas().to_datetime(values, format="mixed"),
    11: epoch,
    12: korea,
    13: lambda date: date.strftime("%Y-%m"),
    14: dates,
    15: lambda start, end: (end - start).total_seconds(),
}
