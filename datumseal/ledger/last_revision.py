"""Q-08: last revision of a year/quarter, preserving unknown range ends."""
import argparse
from pathlib import Path
import re

from datumseal.envelope import envelope, finding
from .asof import _issue_finding, _selected_version_findings, _valid_query
from .ledger import _quarter, result_with_source


def last_revision(ledger: str | Path, statistic: str, series: str, period: str,
                  d: str, *, base: str | None = None, prefer: str | None = None) -> dict:
    """Return the latest overlapping record, or explicit uncertainty (exit 1).

    A year is Q1..Q4; any overlap counts. partial describes the combined
    known ranges of the selected version. Missing ends are never inferred.
    The complete ledger is validated before selection, without rewriting it.
    """
    def invalid(findings, code=2):
        return dict(envelope('command_error', 'ledger last-revision', code, findings),
                    error='last-revision の入力が不正です：' + findings[0]['reason'])

    if (not _valid_query(statistic, series, d, base) or not isinstance(period, str)
            or re.fullmatch(r'(?!0000)[0-9]{4}(?:Q[1-4])?', period) is None):
        return invalid([finding('stop', 'invalid_query',
            '統計・系列・日付・基準、対象期（年または年Q1〜Q4）を確認してください', 'query')])
    from .sources import read_sources
    bundle = read_sources(ledger, 'ledger last-revision', prefer=prefer)
    if isinstance(bundle, dict):
        return bundle
    validated = bundle.validated
    findings = list(bundle.findings)

    low, high = _quarter(period), _quarter(period, end=True)
    known, unknown = [], []
    for line, row in enumerate(validated.records, 1):
        if (row['statistic'] != statistic or row['series'] != series
                or row['release_date'] > d or row['release_kind'] == 'withdrawal'
                or base is not None and row.get('base', '') != base
                or _quarter(row['revision_start']) > high):
            continue
        end = row.get('revision_end')
        if end is None:
            unknown.append((line, row))
        elif end == 'open' or _quarter(end, end=True) >= low:
            known.append((line, row))

    def rank(item):
        return item[1]['release_date'], item[1]['release_seq']

    def version(item):
        return item[1]['vintage_id'], item[1].get('base', '')

    latest = max(map(rank, known)) if known else None
    leaders = [item for item in known if rank(item) == latest]
    versions = {version(item) for item in leaders}
    unknown_records = []
    for item in unknown:
        line, row = item
        blocking = latest is None or rank(item) > latest or (rank(item) == latest and version(item) not in versions)
        reason = ('決められない：' if blocking else '終端不明の記録：') + 'revision_end を書けば決まる（一次の文書で確認してください）'
        original_line = bundle.record_locations[line - 1][1] if len(bundle.sources) > 1 else line
        unknown_records.append({'line': original_line, 'record': row, 'blocking': blocking, 'reason': reason})
        findings.append(finding('stop' if blocking else 'continue', 'unknown_revision_end', reason,
                                bundle.location(line) + ':revision_end'))

    selected = None
    partial = False
    if not any(item['blocking'] for item in unknown_records):
        if not known:
            findings.append(finding('stop', 'no_match', '該当なし：対象期を含む記録がありません', 'query'))
        elif len(versions) > 1:
            findings.append(finding('stop', 'ambiguous_release',
                '決められない：同じ公表日・release_seq の最大順位に複数の版があります',
                ';'.join(bundle.location(line) for line, _ in leaders)))
        else:
            selected = leaders[0][1]
            findings.extend(_selected_version_findings(bundle, selected))
            if 'Q' not in period:
                covered = {q for q in range(low, high + 1)
                           if any(_quarter(row['revision_start']) <= q
                                  and (row['revision_end'] == 'open'
                                       or q <= _quarter(row['revision_end'], end=True))
                                  for _, row in leaders)}
                partial = len(covered) < 4
    return result_with_source(dict(envelope('last_revision_result', 'ledger last-revision', 0 if selected else 1, findings),
        query={'statistic': statistic, 'series': series, 'period': period, 'date': d, 'base': base},
        records=list(validated.records), found=selected is not None, selected=selected,
        partial=partial, unknown_records=unknown_records,
        conditions={'release_date_lte': d, 'exclude_release_kinds': ['withdrawal'],
                    'maximize': ['release_date', 'release_seq'], 'default_release_seq': 1,
                    'range_match': 'overlap_inclusive_quarters', 'year_start': 'Q1', 'year_end': 'Q4',
                    'open_end': 'unbounded', 'unknown_end': 'stop_if_newer_or_tied_distinct_version'}), bundle)


def register_last_revision(actions):
    """Keep the shared CLI integration confined to register_ledger."""
    parser = actions.add_parser('last-revision', help='指定年・期を最後に改定した版を照会')
    parser.add_argument('ledger', nargs='+')
    parser.add_argument('--prefer')
    for option in ('statistic', 'series', 'period', 'date'):
        parser.add_argument('--' + option, required=True)
    parser.add_argument('--base', default=None)
    parser.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
    parser.set_defaults(handler=_cli_last_revision, canonical='ledger last-revision')


def _cli_last_revision(args):
    value = last_revision(args.ledger, args.statistic, args.series, args.period, args.date, base=args.base, prefer=args.prefer)
    lines = []
    if value.get('found'):
        row = value['selected']
        lines.append(f"最後の改定版: {row['vintage_id']}（公表日 {row['release_date']}、順番 {row['release_seq']}、partial={value['partial']}）")
    lines.extend(f"{item['where']}: {item['reason']}" for item in value['findings'])
    return value, '\n'.join(lines)
