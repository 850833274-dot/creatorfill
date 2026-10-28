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
        # not a scraped ID. User explicitly permits a complete, unique full-ID
        # lookup even when the nickname or auxiliary values have changed.
        if not found and keys == ['douyin_id'] and len(candidates) == 1:
            candidate = candidates[0]
            if (candidate.evidence.get('search_id') == str(record['douyin_id']).strip()
                    and (not candidate.douyin_id or
                         str(candidate.douyin_id).strip() == str(record['douyin_id']).strip())):
                found = [candidate]
    else:
        found = [c for c in candidates if c.name.strip() == str(record.get('name', '')).strip()]
        for key, value in record.get('auxiliary', {}).items():
            if value not in (None, ''):
                found = [c for c in found if str(c.fields.get(key, '')).strip() == str(value).strip()]
    if len(found) == 1:
        found[0].evidence.update({'input_name': str(record.get('name', '')).strip(),
                                 'page_name': found[0].name})
        if keys == ['douyin_id']:
            found[0].evidence.update({'lookup_douyin_id': str(record['douyin_id']).strip(),
                'match': '完整抖音号匹配；用户授权不要求原表昵称和辅助字段一致'})
        return '已匹配', found[0]
    return ('未找到' if not candidates else '待人工确认'), None
