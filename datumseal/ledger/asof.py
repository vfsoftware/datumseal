"""検査済みのローカル台帳から、指定暦日の時点で最新の版を選ぶ。"""
from datetime import date
from pathlib import Path
import re

from datumseal.envelope import envelope, finding

from .ledger import result_with_source


def _issue_finding(level, issue):
    where = f"line:{issue.line}" + (f":{issue.field}" if issue.field else "")
    if issue.related_line is not None:
        where += f";related_line:{issue.related_line}"
    return finding(level, issue.code, issue.reason, where)


def _invalid_input(findings, code=2):
    return dict(envelope("command_error", "ledger asof", code, findings),
                error="asof の入力が不正です：" + findings[0]["reason"])


def _valid_query(statistic, series, d, base):
    if any(not isinstance(name, str) or not name.strip() for name in (statistic, series)):
        return False
    if base is not None and not isinstance(base, str):
        return False
    if not isinstance(d, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", d) is None:
        return False
    try:
        date.fromisoformat(d)
        for name in (statistic, series, base):
            if name is not None:
                name.encode("utf-8")
    except (ValueError, UnicodeError):
        return False
    return True


def _selected_version_findings(bundle, selected):
    """Describe representative selection without changing the selected record."""
    def identity(row):
        return (row['statistic'], row['series'], row['release_date'], row['release_seq'],
                row['vintage_id'], row.get('base', ''))

    selected_identity = identity(selected)
    lines = [line for line, row in enumerate(bundle.validated.records, 1)
             if row['release_kind'] != 'withdrawal' and identity(row) == selected_identity]
    if len(lines) < 2:
        return []
    return [finding('continue', 'selected_is_one_of_many',
                    f'同じ版に記録が {len(lines)} 件あります。selected は先頭の1件です。'
                    '全部を見るには records を vintage_id で絞ってください',
                    ';'.join(bundle.location(line) for line in lines))]


def asof(ledger: str | Path, statistic: str, series: str, d: str, *, base: str | None = None, prefer: str | None = None) -> dict:
    """指定条件の最大 (release_date, release_seq) を共通外枠で返す。

    日付は厳密な YYYY-MM-DD、基準は完全一致。省略の順番は既存契約どおり1。
    異なる版が最大順位で並ぶと終了1。同一版の別 change_types は残し、
    selected に代表1行、records に検査済みの全行を返す。入力は書き換えない。
    """
    if not _valid_query(statistic, series, d, base):
        return _invalid_input([finding("stop", "invalid_query",
            "統計・系列は空白以外の文字列、日付は実在する YYYY-MM-DD、基準は文字列で指定してください",
            "query")])
    from .sources import read_sources
    bundle = read_sources(ledger, 'ledger asof', prefer=prefer)
    if isinstance(bundle, dict):
        return bundle
    validated = bundle.validated
    findings = list(bundle.findings)

    candidates = [(line, row) for line, row in enumerate(validated.records, 1)
                  if row["statistic"] == statistic and row["series"] == series
                  and row["release_date"] <= d and row["release_kind"] != "withdrawal"
                  and (base is None or row.get("base", "") == base)]
    selected = None
    if not candidates:
        findings.append(finding("stop", "no_match", "該当なし：条件に合う版がありません", "query"))
    else:
        rank = lambda item: (item[1]["release_date"], item[1]["release_seq"])
        latest = max(map(rank, candidates))
        leaders = [(line, row) for line, row in candidates if rank((line, row)) == latest]
        versions = {(row["vintage_id"], row.get("base", "")) for _, row in leaders}
        if len(versions) > 1:
            findings.append(finding("stop", "ambiguous_release",
                "決められない：同じ公表日・release_seq の最大順位に複数の版があります",
                ";".join(bundle.location(line) for line, _ in leaders)))
        else:
            selected = leaders[0][1]
            findings.extend(_selected_version_findings(bundle, selected))
    return result_with_source(dict(envelope("asof_result", "ledger asof", 0 if selected is not None else 1, findings),
                query={"statistic": statistic, "series": series, "date": d, "base": base},
                records=list(validated.records), found=selected is not None, selected=selected,
                conditions={"release_date_lte": d, "exclude_release_kinds": ["withdrawal"],
                            "maximize": ["release_date", "release_seq"], "default_release_seq": 1}), bundle)
