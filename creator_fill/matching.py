from dataclasses import dataclass, field


@dataclass
class Candidate:
    name: str
    creator_id: str = ''
    douyin_id: str = ''
    fields: dict = field(default_factory=dict)
    source: str = ''
    evidence: dict = field(default_factory=dict)


def match(record, candidates):
    """No fuzzy matching or rank-based selection; all supplied identifiers must agree."""
    keys = [k for k in ('creator_id', 'douyin_id') if record.get(k)]
    if keys:
        found = [c for c in candidates if all(str(getattr(c, k)).strip() == str(record[k]).strip() for k in keys)]
        # The inspected page does not display raw account IDs. An entered query is
        # not a scraped ID. Only accept a complete, unique full-account lookup
        # corroborated by an unchanged exact nickname and all auxiliary values.
        if not found and keys == ['douyin_id'] and len(candidates) == 1:
            candidate = candidates[0]
            if (candidate.evidence.get('search_id') == str(record['douyin_id']).strip()
                    and candidate.name.strip() == str(record.get('name', '')).strip()
                    and all(str(candidate.fields.get(k, '')).strip() == str(v).strip()
                            for k, v in record.get('auxiliary', {}).items() if v not in (None, ''))):
                found = [candidate]
    else:
        found = [c for c in candidates if c.name.strip() == str(record.get('name', '')).strip()]
        for key, value in record.get('auxiliary', {}).items():
            if value not in (None, ''):
                found = [c for c in found if str(c.fields.get(key, '')).strip() == str(value).strip()]
    if len(found) == 1:
        return '已匹配', found[0]
    return ('未找到' if not candidates else '待人工确认'), None
