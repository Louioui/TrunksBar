"""Bounded, plain-text content accepted by the owner website editor."""

import json
import re
from datetime import datetime, timezone
from uuid import UUID
from pathlib import Path
from zoneinfo import ZoneInfo

SECTIONS = frozenset({'events', 'happy_hour', 'menu', 'photos'})


def event_scene(event):
    if event['art'] != 'amber':
        return event['art'] + '-scene'
    title = event['title'].strip().casefold().replace('’', "'")
    legacy = {'christmas': 'christmas', "new year's eve": 'new-year',
              'national margarita day': 'margarita'}
    return legacy.get(title, 'amber') + '-scene'


def validate_group_inquiry(content):
    if not isinstance(content, dict) or set(content) != {
        'submission_id', 'name', 'email', 'visit_day', 'guests', 'note', 'website',
    }:
        raise ValueError('Complete the group inquiry form')
    if content['website']:
        raise ValueError('Your inquiry could not be sent')
    try:
        submission_id = UUID(content['submission_id'])
        day = datetime.strptime(content['visit_day'], '%Y-%m-%d').date()
        guests = int(content['guests'])
    except (TypeError, ValueError, AttributeError):
        raise ValueError('Enter a valid date and guest count') from None
    if (day < datetime.now(ZoneInfo('America/Los_Angeles')).date()
            or not 1 <= guests <= 1000):
        raise ValueError('Choose a future date and 1 to 1,000 guests')
    name = _text(content['name'], 120)
    email = _text(content['email'], 254)
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
        raise ValueError('Enter a valid email address')
    return {'submission_id': submission_id, 'name': name,
            'email': email, 'visit_day': day, 'guests': guests,
            'note': _text(content['note'], 2000, required=False)}


def default_website_content(section, *, photos=()):
    """Seed an owner's first draft from the checked-in customer site."""
    if section == 'events':
        return {'items': [
            dict(id='1', title='Christmas', description='Join us at Trunks on Santa Monica Boulevard.',
                 starts_at='2026-12-25T11:00', ends_at='2026-12-26T02:00', art='amber',
                 visible=True, featured=False, annual=True),
            dict(id='2', title='New Year’s Eve', description='Celebrate at Trunks on Santa Monica Boulevard.',
                 starts_at='2026-12-31T11:00', ends_at='2027-01-01T02:00', art='amber',
                 visible=True, featured=False, annual=True),
            dict(id='3', title='National Margarita Day', description='Join us at Trunks for National Margarita Day.',
                 starts_at='2027-02-22T11:00', ends_at='2027-02-23T02:00', art='amber',
                 visible=True, featured=False, annual=True),
        ]}
    if section == 'happy_hour':
        return {'opens': '13:00', 'ends': '20:00', 'mode': 'schedule', 'override_until': None}
    if section == 'photos':
        return {'ids': [photo[0] for photo in photos]}
    if section == 'menu':
        source = (Path(__file__).resolve().parent / 'public-site' / 'index.html').read_text()
        match = re.search(r'window\.barMenu=(\{.*?\});window\.hours=', source)
        if not match:
            raise RuntimeError('The checked-in public menu is unavailable')
        groups = json.loads(match.group(1))
        return {'items': [dict(name=name, category=category, visible=True)
                          for category, rows in groups.items() for name, _ in rows]}
    raise ValueError('Unknown website section')


def _text(value, limit, *, required=True):
    if not isinstance(value, str) or len(value) > limit or '\x00' in value:
        raise ValueError('Invalid website text')
    value = value.strip()
    if required and not value:
        raise ValueError('Required website text is empty')
    return value


def _boolean(value):
    if type(value) is not bool:
        raise ValueError('Choose yes or no')
    return value


def _event_time(value):
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is not None:
        return parsed
    pacific = ZoneInfo('America/Los_Angeles')
    candidates = {
        candidate.astimezone(timezone.utc)
        for fold in (0, 1)
        if (candidate := parsed.replace(tzinfo=pacific, fold=fold))
        .astimezone(timezone.utc).astimezone(pacific).replace(tzinfo=None) == parsed
    }
    if len(candidates) != 1:
        raise ValueError('Pacific time is ambiguous or does not exist')
    return candidates.pop().astimezone(pacific)


def current_event_occurrence(event, *, now=None):
    """Roll an annual event forward in Pacific time, including its overnight end."""
    if not event['annual']:
        return event
    now = now or datetime.now(timezone.utc)
    start = datetime.fromisoformat(event['starts_at'])
    end = datetime.fromisoformat(event['ends_at'])
    year_offset = 0
    for _ in range(20):
        try:
            next_start = _event_time(start.replace(tzinfo=None, year=start.year + year_offset).isoformat())
            next_end = _event_time(end.replace(tzinfo=None, year=end.year + year_offset).isoformat())
        except ValueError:
            year_offset += 1
            continue
        if next_end > now:
            return {**event, 'starts_at': next_start.isoformat(), 'ends_at': next_end.isoformat()}
        year_offset += 1
    raise ValueError('Annual event date could not be calculated')


def validate_website_content(section, content, *, artwork=(), photos=()):
    if section not in SECTIONS or not isinstance(content, dict):
        raise ValueError('Choose a website section')
    if len(json.dumps(content, ensure_ascii=False)) > 60000:
        raise ValueError('Website content is too large')
    if section == 'events':
        if set(content) != {'items'} or not isinstance(content['items'], list) or len(content['items']) > 50:
            raise ValueError('Choose up to 50 events')
        result, ids, featured = [], set(), 0
        for item in content['items']:
            if not isinstance(item, dict) or set(item) != {
                'id', 'title', 'description', 'starts_at', 'ends_at', 'art',
                'visible', 'featured', 'annual',
            }:
                raise ValueError('Complete the event details')
            event_id = _text(item['id'], 32)
            if not re.fullmatch(r'[1-9][0-9]{0,8}', event_id) or event_id in ids:
                raise ValueError('Event IDs must be unique numbers')
            ids.add(event_id)
            art = _text(item['art'], 80)
            if art not in artwork:
                raise ValueError('Choose available event artwork')
            try:
                start = _event_time(item['starts_at'])
                end = _event_time(item['ends_at'])
            except (TypeError, ValueError):
                raise ValueError('Choose valid event dates') from None
            if start.utcoffset() is None or end.utcoffset() is None or end <= start:
                raise ValueError('Choose valid event dates')
            visible = _boolean(item['visible'])
            is_featured = _boolean(item['featured'])
            if visible and is_featured:
                featured += 1
            result.append({
                'id': event_id, 'title': _text(item['title'], 120),
                'description': _text(item['description'], 2000, required=False),
                'starts_at': start.isoformat(), 'ends_at': end.isoformat(),
                'art': art, 'visible': visible, 'featured': is_featured,
                'annual': _boolean(item['annual']),
            })
        if featured > 1:
            raise ValueError('Feature only one visible event')
        return {'items': result}
    if section == 'happy_hour':
        if set(content) not in ({'opens', 'ends', 'mode'},
                                {'opens', 'ends', 'mode', 'override_until'}) or content['mode'] not in ('schedule', 'on', 'off'):
            raise ValueError('Complete the Happy Hour schedule')
        for field in ('opens', 'ends'):
            if not isinstance(content[field], str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', content[field]):
                raise ValueError('Use a valid Happy Hour time')
        until = content.get('override_until')
        if content['mode'] == 'schedule':
            until = None
        else:
            try:
                until = _event_time(until)
            except (TypeError, ValueError):
                raise ValueError('Choose when the temporary override ends') from None
            now = datetime.now(timezone.utc)
            if until <= now or (until - now).total_seconds() > 7 * 86400:
                raise ValueError('Choose an override end within the next seven days')
            until = until.isoformat()
        return {**{key: content[key] for key in ('opens', 'ends', 'mode')},
                'override_until': until}
    if section == 'menu':
        if set(content) != {'items'} or not isinstance(content['items'], list) or len(content['items']) > 200:
            raise ValueError('Choose up to 200 drinks')
        result = []
        for item in content['items']:
            if not isinstance(item, dict) or set(item) != {'name', 'category', 'visible'}:
                raise ValueError('Enter a drink name, category, and visibility')
            result.append({'name': _text(item['name'], 120),
                           'category': _text(item['category'], 80),
                           'visible': _boolean(item['visible'])})
        return {'items': result}
    if set(content) != {'ids'} or not isinstance(content['ids'], list) or len(content['ids']) > 50:
        raise ValueError('Choose approved photos')
    ids = content['ids']
    if len(ids) != len(set(ids)) or any(not isinstance(value, str) or value not in photos for value in ids):
        raise ValueError('Choose each approved photo once')
    return {'ids': ids}
