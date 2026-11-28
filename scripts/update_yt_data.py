#!/usr/bin/env python3
"""
Refresh data.json from @HaddKardiFahad on YouTube using yt-dlp.
Fetches live views, likes, comment counts, and recent comments for streams & shorts,
auto-maps newly uploaded Shorts to queued local clips, and records hourly history.
Never zeroes out existing likes/comments if a single video extraction fails.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_PATH = os.path.join(ROOT, 'data.json')
CHANNEL_URL = 'https://www.youtube.com/@HaddKardiFahad'
IST = timezone(timedelta(hours=5, minutes=30))


def js_runtime_args():
    node_path = shutil.which('node')
    if node_path:
        return ['--js-runtimes', f'node:{node_path}', '--remote-components', 'ejs:github']
    return []


def run_yt_dlp(args):
    cmd = ['yt-dlp'] + js_runtime_args() + args
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return proc.stdout, proc.stderr, proc.returncode


def fetch_flat(tab_url):
    out, err, rc = run_yt_dlp(['--flat-playlist', '--dump-single-json', tab_url])
    if not out.strip():
        print(f'flat empty for {tab_url} (rc={rc}): {err[:300]}', file=sys.stderr)
        return {}
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return {}


def fetch_full_with_comments(target_urls):
    if not target_urls:
        return {}
    urls = target_urls if isinstance(target_urls, list) else [target_urls]
    out, err, rc = run_yt_dlp([
        '-i',
        '--skip-download',
        '--write-comments',
        '--extractor-args', 'youtube:max_comments=25,all,15,10',
        '--dump-json',
    ] + urls)
    items = {}
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
            if d.get('id'):
                items[d['id']] = d
        except json.JSONDecodeError:
            continue
    if err.strip():
        for line in err.splitlines():
            if 'ERROR:' in line:
                print('yt-dlp:', line, file=sys.stderr)
    return items


def format_date(ud, fallback=''):
    if ud and len(ud) == 8 and ud.isdigit():
        return f'{ud[:4]}-{ud[4:6]}-{ud[6:]}'
    return fallback


def clean_comments(raw_comments, limit=12):
    out = []
    for c in (raw_comments or [])[:limit]:
        text = (c.get('text') or '').strip()
        if not text:
            continue
        out.append({
            'author': c.get('author') or 'Viewer',
            'text': text,
            'likes': c.get('like_count') or 0,
            'time_text': c.get('_time_text') or '',
            'is_pinned': bool(c.get('is_pinned')),
        })
    return out


def tokenize(s):
    return set(re.findall(r'[a-z0-9]+', (s or '').lower())) - {
        'gta', 'gta6', 'gtavi', 'shorts', 'short', 'the', 'and', 'for', 'to', 'in', 'my', 'me', 'i', 'a', 'of', 'mp4'
    }


def match_clip(yt_id, yt_title, clips, yt_to_local):
    mapped_file = yt_to_local.get(yt_id)
    for c in clips:
        if c.get('yt_id') == yt_id or (mapped_file and c['file'] == mapped_file):
            return c
    yt_toks = tokenize(yt_title)
    best_c, best_score = None, 0.0
    for c in clips:
        if c.get('uploaded'):
            continue
        c_toks = tokenize(c.get('headline', '')) | tokenize(c.get('file', '')[6:-4].replace('-', ' ')) | set(
            k.lower() for k in c.get('keys', [])
        )
        if not c_toks or not yt_toks:
            continue
        inter = len(yt_toks & c_toks)
        if inter >= 2:
            score = inter / max(len(c_toks), 1)
            if score > best_score:
                best_score = score
                best_c = c
    return best_c if best_score >= 0.35 else None


def main():
    if not os.path.exists(DATA_PATH):
        print('Missing data.json', file=sys.stderr)
        sys.exit(1)

    data = json.load(open(DATA_PATH))
    yt_to_local = data.get('yt_to_local', {})

    streams_flat_doc = fetch_flat(f'{CHANNEL_URL}/streams')
    shorts_flat_doc = fetch_flat(f'{CHANNEL_URL}/shorts')

    streams_flat = {e['id']: e for e in (streams_flat_doc.get('entries') or []) if e.get('id')}
    shorts_flat = {e['id']: e for e in (shorts_flat_doc.get('entries') or []) if e.get('id')}

    # Fetch full details + comments directly by video URLs (more reliable than tab expansion)
    stream_urls = [f'https://www.youtube.com/watch?v={sid}' for sid in streams_flat.keys()]
    short_urls = [f'https://www.youtube.com/shorts/{yid}' for yid in shorts_flat.keys()]

    streams_full = fetch_full_with_comments(stream_urls)
    shorts_full = fetch_full_with_comments(short_urls)
    print(f'Fetched flat: {len(streams_flat)} streams, {len(shorts_flat)} shorts | full: {len(streams_full)} streams, {len(shorts_full)} shorts')

    sub_count = (
        streams_flat_doc.get('channel_follower_count')
        or shorts_flat_doc.get('channel_follower_count')
        or next((d.get('channel_follower_count') for d in shorts_full.values() if d.get('channel_follower_count')), None)
        or data['channel'].get('subscribers')
    )
    if sub_count is not None:
        data['channel']['subscribers'] = sub_count

    existing_stream_ids = {s['id']: s for s in data['streams']}
    for s in data['streams']:
        sid = s['id']
        fl = streams_flat.get(sid, {})
        fu = streams_full.get(sid, {})
        if fu.get('title') or fl.get('title'):
            s['title'] = fu.get('title') or fl.get('title')
        if fu.get('upload_date'):
            s['upload_date'] = format_date(fu['upload_date'], s['upload_date'])
        if fu.get('duration') or fl.get('duration'):
            s['duration_sec'] = fu.get('duration') or fl.get('duration')
        if fu.get('view_count') is not None:
            s['views'] = fu['view_count']
        elif fl.get('view_count') is not None:
            s['views'] = fl['view_count']
        if fu:
            if fu.get('like_count') is not None:
                s['likes'] = fu['like_count']
            raw_c = clean_comments(fu.get('comments'))
            cc = fu.get('comment_count')
            if cc is not None or raw_c:
                s['comments'] = max(cc if cc is not None else 0, len(raw_c))
                if raw_c:
                    s['comment_list'] = raw_c

    next_idx = len(data['streams']) + 1
    for sid, fl in reversed(list(streams_flat.items())):
        if sid in existing_stream_ids:
            continue
        fu = streams_full.get(sid, {})
        code = f's{next_idx}'
        next_idx += 1
        raw_c = clean_comments(fu.get('comments'))
        cc = fu.get('comment_count')
        data['streams'].append({
            'code': code,
            'id': sid,
            'label': f'Stream {next_idx - 1}',
            'title': fu.get('title') or fl.get('title') or sid,
            'url': f'https://www.youtube.com/live/{sid}',
            'thumb': f'https://i.ytimg.com/vi/{sid}/hqdefault.jpg',
            'thumb_yt': f'https://i.ytimg.com/vi/{sid}/hqdefault.jpg',
            'thumb_data_uri': f'https://i.ytimg.com/vi/{sid}/hqdefault.jpg',
            'upload_date': format_date(fu.get('upload_date'), datetime.now(IST).strftime('%Y-%m-%d')),
            'duration_sec': fu.get('duration') or fl.get('duration') or 0,
            'views': fu.get('view_count') if fu.get('view_count') is not None else (fl.get('view_count') or 0),
            'likes': fu.get('like_count'),
            'comments': max(cc if cc is not None else 0, len(raw_c)) if fu else None,
            'comment_list': raw_c,
            'age_restricted': not bool(fu),
            'work_dir': code,
            'cam_pos': 'TBD',
        })

    all_yt_short_ids = list(shorts_flat.keys()) or list(shorts_full.keys())
    for yt_id in all_yt_short_ids:
        fl = shorts_flat.get(yt_id, {})
        fu = shorts_full.get(yt_id, {})
        yt_title = fu.get('title') or fl.get('title') or ''
        views = fu.get('view_count') if fu.get('view_count') is not None else fl.get('view_count')
        upload_date = format_date(fu.get('upload_date'), '')
        yt_dur = fu.get('duration') or fl.get('duration')

        c = match_clip(yt_id, yt_title, data['clips'], yt_to_local)
        if c:
            c['uploaded'] = True
            c['yt_id'] = yt_id
            c['yt_url'] = f'https://www.youtube.com/shorts/{yt_id}'
            if yt_title:
                c['yt_title'] = yt_title
            if yt_dur:
                c['yt_duration'] = yt_dur
            if upload_date:
                c['upload_date'] = upload_date
            if views is not None:
                c['views'] = views
            if fu:
                if fu.get('like_count') is not None:
                    c['likes'] = fu['like_count']
                raw_c = clean_comments(fu.get('comments'))
                cc = fu.get('comment_count')
                if cc is not None or raw_c:
                    c['comments'] = max(cc if cc is not None else 0, len(raw_c))
                if raw_c:
                    c['comment_list'] = raw_c
            yt_to_local[yt_id] = c['file']
        else:
            raw_c = clean_comments(fu.get('comments')) if fu else []
            cc = fu.get('comment_count') if fu else 0
            latest_stream = data['streams'][-1]['code'] if data['streams'] else 's5'
            data['clips'].append({
                'file': f'yt-{yt_id}',
                'stream': latest_stream,
                'clip_num': 'YT',
                'headline': yt_title,
                'keys': [],
                'local_duration': yt_dur or 0,
                'size_mb': 0,
                'uploaded': True,
                'yt_id': yt_id,
                'yt_url': f'https://www.youtube.com/shorts/{yt_id}',
                'yt_title': yt_title,
                'yt_duration': yt_dur or 0,
                'upload_date': upload_date or datetime.now(IST).strftime('%Y-%m-%d'),
                'views': views or 0,
                'likes': (fu.get('like_count') or 0) if fu else 0,
                'comments': max(cc if cc is not None else 0, len(raw_c)),
                'comment_list': raw_c,
            })

    data['yt_to_local'] = yt_to_local

    now_utc = datetime.now(timezone.utc)
    now_ist = now_utc.astimezone(IST)
    data['generated_at'] = now_ist.strftime('%Y-%m-%d %H:%M IST')
    data['generated_at_iso'] = now_utc.strftime('%Y-%m-%dT%H:%M:%SZ')

    shorts_views = sum(c.get('views') or 0 for c in data['clips'] if c.get('uploaded'))
    stream_views = sum(s.get('views') or 0 for s in data['streams'])
    total_likes = sum(c.get('likes') or 0 for c in data['clips'] if c.get('uploaded')) + sum(
        s.get('likes') or 0 for s in data['streams']
    )
    total_comments = sum(c.get('comments') or 0 for c in data['clips'] if c.get('uploaded')) + sum(
        s.get('comments') or 0 for s in data['streams']
    )
    history = data.get('history', [])
    hour_key = now_ist.strftime('%Y-%m-%d %H:00')
    snap = {
        'hour': hour_key,
        'ts_iso': data['generated_at_iso'],
        'total_views': shorts_views + stream_views,
        'shorts_views': shorts_views,
        'stream_views': stream_views,
        'likes': total_likes,
        'comments': total_comments,
        'subscribers': data['channel'].get('subscribers', 0),
    }
    if history and history[-1].get('hour') == hour_key:
        history[-1] = snap
    else:
        history.append(snap)
    data['history'] = history[-168:]

    with open(DATA_PATH, 'w') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    print(
        f"Updated data.json @ {data['generated_at']}: "
        f"subs={data['channel']['subscribers']}, "
        f"stream_views={stream_views}, shorts_views={shorts_views}, "
        f"likes={total_likes}, comments={total_comments}"
    )


if __name__ == '__main__':
    main()
