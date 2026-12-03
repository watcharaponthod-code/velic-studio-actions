"""Scheduled Velic Studio Shorts production, on GitHub-hosted runners."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
import uuid

ROOT = Path(__file__).resolve().parent
VIDEO_API = 'https://gateway.maton.ai/youtube/'
CHANNEL = 'UCK7qxTpoIqyhgnyStqWVt5g'
MUSIC = 'Original gameplay edit with English narration.'
THAI_ZONE = dt.timezone(dt.timedelta(hours=7))
DAILY_LIMIT = 15
MATON_UPLOAD_RESERVE = 110
TOPIC_MARKER = 'Velic Studio Short: '
SCENE_COUNT = 6


def request(url, *, data=None, headers=None, limit=4_000_000, timeout=45, response_headers=None):
    try:
        with urlopen(Request(url, data=data, headers=headers or {}), timeout=timeout) as response:
            if response_headers is not None:
                response_headers.update(response.headers.items())
            body = response.read(limit + 1)
            if len(body) > limit:
                raise RuntimeError('Response exceeds size limit')
            return body
    except HTTPError as error:
        raise RuntimeError(f'{urlsplit(url).hostname} returned HTTP {error.code}') from None


class Media:
    def __init__(self, directory):
        self.process = subprocess.Popen([sys.executable, str(ROOT / 'media_mcp.py'), str(directory)],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8',
                                        env={name: os.environ[name] for name in ('SYSTEMROOT', 'VELIC_FOOTAGE_KEY') if name in os.environ})
        self.number = 0

    def __enter__(self):
        self.call('initialize', {'protocolVersion': '2025-11-25', 'capabilities': {},
                                 'clientInfo': {'name': 'vdstudio-render', 'version': '1'}})
        self.process.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        self.process.stdin.flush()
        return self

    def __exit__(self, *_exception):
        self.process.stdin.close()
        self.process.wait(timeout=10)

    def call(self, method, params):
        self.number += 1
        self.process.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': self.number, 'method': method, 'params': params}) + '\n')
        self.process.stdin.flush()
        response = json.loads(self.process.stdout.readline())
        if response['id'] != self.number or response['result'].get('isError'):
            raise RuntimeError(f'MCP request failed: {method}, {params.get("name", "")}, {params.get("arguments", {})}')
        return response['result']

    def tool(self, name, arguments=None):
        result = self.call('tools/call', {'name': name, 'arguments': arguments or {}})
        return json.loads(result['content'][0]['text'])


def validate_plan(plan, topic, *, reviewed=False):
    allowed = {asset['id'] for asset in topic['assets']}
    if not isinstance(plan['title'], str) or not 8 <= len(plan['title']) <= 88:
        raise ValueError('Invalid short title')
    shots = [scene['asset_id'] for scene in plan['scenes']]
    if (len(shots) != SCENE_COUNT or len(set(shots)) < min(SCENE_COUNT, len(allowed))
            or any(a == b for a, b in zip(shots, shots[1:]))):
        raise ValueError('Use six scenes, as many distinct source clips as possible, and no adjacent repeats')
    voices = []
    for scene in plan['scenes']:
        if scene['asset_id'] not in allowed or not 8 <= len(scene['caption']) <= 45:
            raise ValueError('The plan contains an unknown asset or a caption outside the screen budget')
        if not scene['voice'].isascii() or not 12 <= len(scene['voice'].split()) <= 32:
            raise ValueError('Narration must be English and fit its scene')
        if 'speech' in scene and (not reviewed or not 45 <= len(scene['speech']) <= 270 or not scene['speech'].isascii()):
            raise ValueError('A pronunciation guide must be reviewed English text')
        if 'in_point' in scene and (not reviewed or not isinstance(scene['in_point'], (int, float))
                                    or not 0 <= scene['in_point'] <= 600):
            raise ValueError('A shot start must be a reviewed timestamp in seconds')
        if 'focus_x' in scene and (not reviewed or not isinstance(scene['focus_x'], (int, float))
                                   or not 0 <= scene['focus_x'] <= 1):
            raise ValueError('A shot focus must be a reviewed fraction of the frame width')
        voices.append(scene['voice'])
    if not reviewed and sum(len(voice) for voice in voices) > 610:
        raise ValueError('Narration exceeds the daily TTS budget')


def ffmpeg(*args, cwd):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', *map(str, args)], check=True, cwd=cwd, timeout=145)


def probe(path):
    return json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries',
        'format=duration:stream=codec_type,width,height', '-of', 'json', str(path)], timeout=20))


def music_for(directory):
    # Keep original gameplay and in-game music out of the narration mix.
    path = directory / 'background.wav'
    ffmpeg('-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo', '-t', 60, path, cwd=directory)
    return path


def caption(line):
    return ' '.join(re.sub(r'[{}\\\r\n]', ' ', line).split())


def subtitles(path, heading, text, duration, source_label, opening):
    words = text.split()
    groups = []
    phrase = []
    for word in words:
        phrase.append(word)
        if len(phrase) == 6 or (len(phrase) >= 3 and word.endswith(('.', '?', '!'))):
            groups.append(phrase)
            phrase = []
    if phrase:
        groups.append(phrase)
    def timestamp(seconds):
        return f'0:{int(seconds // 60):02}:{seconds % 60:05.2f}'
    def event(start, end, style, line):
        return f'Dialogue: 0,{timestamp(start)},{timestamp(end)},{style},,0,0,0,,{caption(line)}\n'
    content = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Hook,DejaVu Sans,88,&H005CB9FF,&H00FFFFFF,&H00140C08,&H50000000,-1,0,0,0,100,100,-1,0,1,6,2,7,76,156,278,1
Style: Header,DejaVu Sans,56,&H005CB9FF,&H00FFFFFF,&H00140C08,&H50000000,-1,0,0,0,100,100,0,0,1,5,1,7,76,148,228,1
Style: Source,DejaVu Sans,31,&H00FFFFFF,&H00FFFFFF,&H9B130F0E,&H9B130F0E,-1,0,0,0,100,100,1,0,3,8,0,7,76,152,166,1
Style: Say,DejaVu Sans,58,&H00FFFFFF,&H00FFFFFF,&H00140C08,&H50000000,-1,0,0,0,100,100,0,0,1,5,1,2,108,176,403,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    content += event(0, min(duration, 3.6 if opening else 2.7), 'Hook' if opening else 'Header', heading)
    if source_label:
        content += event(0, duration, 'Source', source_label)
    offset = 0.0
    for phrases in groups:
        end = offset + duration * len(phrases) / len(words)
        content += event(offset, end, 'Say', ' '.join(phrases))
        offset = end
    path.write_text(content, encoding='utf-8')


def reviewed_narrator():
    from kokoro_onnx import Kokoro
    model = Path(os.environ['VELIC_VOICE_DIR'])
    return Kokoro(str(model / 'voice.onnx'), str(model / 'voices.bin'))


def reviewed_audio(narrator, scene):
    samples, rate = narrator.create(scene.get('speech', scene['voice']), voice='af_heart', speed=0.90, lang='en-us')
    if not samples.size or abs(samples).max() < 0.02:
        raise RuntimeError('The reviewed narration is silent')
    return samples, rate


def narration_timing(durations, reviewed=True):
    spoken = sum(durations)
    if reviewed:
        target = min(59.3, spoken / 0.94 + 0.9 * SCENE_COUNT)
        speed = max(0.94, spoken / (target - 0.4 * SCENE_COUNT))
        pause = (target - spoken / speed) / SCENE_COUNT
    else:
        target = min(59.3, max(54.0, spoken / 0.78))
        pause = min(0.35, max(0, (target - spoken) / len(durations)))
        speed = spoken / (target - pause * len(durations))
    if target < 42 or not 0.76 <= speed <= (1.12 if reviewed else 1.24) or min(durations) < 3:
        raise RuntimeError(f'Narration does not fit a one-minute Short at a natural speed: {spoken:.2f}s')
    return target, speed, pause


def assemble(directory, plan, assets, music):
    import soundfile

    durations = []
    narrator = reviewed_narrator()
    extension = 'wav'
    for index, scene in enumerate(plan['scenes']):
        voice = directory / f'voice{index}.{extension}'
        samples, sample_rate = reviewed_audio(narrator, scene)
        soundfile.write(voice, samples, sample_rate, subtype='PCM_16')
        durations.append(float(probe(voice)['format']['duration']))
    spoken_length = sum(durations)
    target_length, speed, pause = narration_timing(durations, reviewed=True)
    print(f'Narration duration: {spoken_length:.2f}s before tempo adjustment', flush=True)
    footage_lengths = {key: float(probe(asset['path'])['format']['duration']) for key, asset in assets.items()}
    remaining_shots = {key: sum(scene['asset_id'] == key for scene in plan['scenes']) for key in assets}
    offsets = {key: asset.get('in_point', 0.0) for key, asset in assets.items()}
    for index, (seconds, scene) in enumerate(zip(durations, plan['scenes'])):
        spoken_scene = seconds / speed
        length = spoken_scene + pause
        asset_id = scene['asset_id']
        asset = assets[asset_id]
        source_label = asset['source_label'] or ('NASA visualization' if asset['illustration'] else '')
        subtitles(directory / f'scene{index}.ass', scene['caption'], scene['voice'], spoken_scene, source_label, index == 0)
        start = scene.get('in_point', offsets[asset_id])
        reserved_shots = 1 if 'in_point' in scene else remaining_shots[asset_id]
        end = min(footage_lengths[asset_id], asset['end'])
        available = (end - start) / reserved_shots
        if available <= 0:
            raise ValueError(f'Footage starts after the last frame: {asset_id}')
        footage = min(available, length)
        offsets[asset_id] = start + footage
        remaining_shots[asset_id] -= 1
        expansion = min(2, length / footage)
        focus = scene.get('focus_x', asset.get('focus_x', 0.5))
        cover = ('scale=1080:1920:force_original_aspect_ratio=increase:force_divisible_by=2,'
                 f"crop=1080:1920:x='max(0,min(iw-ow,iw*{focus:.3f}-ow/2))':y=(ih-oh)/2")
        if asset.get('framing') == 'fit':
            frame = ('split[background][original];'
                     f'[background]{cover},gblur=sigma=26,eq=brightness=-0.12[canvas];'
                     '[original]scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2[foreground];'
                     '[canvas][foreground]overlay=(W-w)/2:(H-h)/2')
        else:
            frame = cover
        filters = (f'[0:v]trim=duration={footage:.4f},setpts={expansion:.6f}*(PTS-STARTPTS),'
                   f'{frame},setsar=1,fps=30,tpad=stop_mode=clone:stop_duration={length:.3f},ass=scene{index}.ass[v]')
        print(f'Shot {index + 1}: {asset_id}, {length:.2f}s on screen from {footage:.2f}s of source footage', flush=True)
        ffmpeg('-threads', 2, '-ss', f'{start:.4f}', '-i', asset['path'], '-i', f'voice{index}.{extension}',
               '-filter_complex_threads', 2, '-filter_complex', filters, '-map', '[v]', '-map', '1:a:0',
               '-af', f'atempo={speed:.5f},apad',
               '-t', f'{length:.3f}', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', 22, '-pix_fmt', 'yuv420p',
               '-c:a', 'aac', '-ar', 48000, '-ac', 2, f'part{index}.mp4', cwd=directory)
    with (directory / 'parts.txt').open('w', encoding='utf-8') as stream:
        stream.writelines(f"file 'part{i}.mp4'\n" for i in range(len(durations)))
    final = directory / 'final.mp4'
    ffmpeg('-f', 'concat', '-safe', 1, '-i', 'parts.txt', '-stream_loop', -1, '-i', music,
           '-filter_complex', f'[0:a]volume=1.0[v];[1:a]volume=-22dB,afade=t=in:d=0.6,afade=t=out:st={target_length - 2:.2f}:d=2[m];'
                              '[v][m]amix=inputs=2:duration=first:normalize=0,'
                              'loudnorm=I=-17:TP=-1.5:LRA=11,aresample=48000[a]',
           '-map', '0:v:0', '-map', '[a]', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '160k',
           '-movflags', '+faststart', final, cwd=directory)
    verify_video(final)
    return final


def verify_video(final):
    info = probe(final)
    width_height = [(s['width'], s['height']) for s in info['streams'] if s['codec_type'] == 'video']
    length = float(info['format']['duration'])
    if width_height != [(1080, 1920)] or not 41.8 <= length < 60 or not any(s['codec_type'] == 'audio' for s in info['streams']):
        raise RuntimeError('Final video failed media verification')
    print(f'Render verified: 1080x1920, {length:.2f}s, {final.stat().st_size:,} bytes with audio', flush=True)


def youtube(route, query, data=None, content_type=None, response_headers=None):
    headers = {'Authorization': 'Bearer ' + os.environ['MATON_API_KEY'],
               'Maton-Connection': os.environ['MATON_VELIC_CONNECTION']}
    if content_type:
        headers['Content-Type'] = content_type
    return json.loads(request(VIDEO_API + route + '?' + urlencode(query), data=data, headers=headers, timeout=180,
                              response_headers=response_headers))


def verified_uploads_playlist(response_headers=None):
    result = youtube('youtube/v3/channels', {'part': 'contentDetails', 'mine': 'true'}, response_headers=response_headers)
    if [item['id'] for item in result['items']] != [CHANNEL]:
        raise RuntimeError('Maton connection did not resolve to Velic Studio')
    return result['items'][0]['contentDetails']['relatedPlaylists']['uploads']


def upload(final, topic, title, assets):
    credits = dict.fromkeys(f"{asset['credit']} — {asset['source']}" for asset in assets.values())
    hashtags = topic.get('hashtags', '#Shorts #Roblox #Gaming')
    tags = topic.get('tags') or [topic['question'], *(word[1:] for word in hashtags.split() if word.startswith('#'))]
    description = '\n'.join([topic.get('summary', title), '', 'Sources and footage credits',
                             *topic['sources'], *credits, MUSIC, '', hashtags, TOPIC_MARKER + topic['id']])
    metadata = {'snippet': {'title': title, 'description': description, 'defaultLanguage': 'en',
                            'defaultAudioLanguage': 'en', 'categoryId': '20', 'tags': tags},
                'status': {'privacyStatus': 'public', 'selfDeclaredMadeForKids': False}}
    boundary = uuid.uuid4().hex
    message = (f'--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(metadata)}\r\n'
               f'--{boundary}\r\nContent-Type: video/mp4\r\n\r\n').encode()
    result = youtube('upload/youtube/v3/videos', {'part': 'snippet,status', 'uploadType': 'multipart'},
                     message + final.read_bytes() + f'\r\n--{boundary}--\r\n'.encode(),
                     'multipart/related; boundary=' + boundary)
    if result.get('snippet', {}).get('channelId') != CHANNEL or not re.fullmatch(r'[\w-]{11}', result.get('id', '')):
        raise RuntimeError('Upload result did not verify Velic Studio and video ID')
    print('Uploaded https://youtube.com/shorts/' + result['id'], flush=True)


def published_shorts(playlist, today):
    used, today_count = {}, 0
    token = None
    while True:
        query = {'part': 'snippet,contentDetails', 'playlistId': playlist, 'maxResults': 50}
        if token:
            query['pageToken'] = token
        page = youtube('youtube/v3/playlistItems', query)
        for record in page['items']:
            lines = record['snippet'].get('description', '').splitlines()
            if not lines or not lines[-1].startswith(TOPIC_MARKER):
                continue
            published = record['contentDetails'].get('videoPublishedAt')
            topic_id = lines[-1].removeprefix(TOPIC_MARKER).strip()
            date = dt.datetime.fromisoformat(published) if published else dt.datetime.min.replace(tzinfo=dt.timezone.utc)
            if topic_id not in used or date > used[topic_id]:
                used[topic_id] = date
            if published and date.astimezone(THAI_ZONE).date() == today:
                today_count += 1
        token = page.get('nextPageToken')
        if not token:
            return used, today_count


def next_reviewed_story(topics, used, today):
    catalog = {topic['id']: topic for topic in topics}
    plans = json.loads((ROOT / 'reviewed_queue.json').read_text(encoding='utf-8'))
    for plan in plans:
        if plan['topic_id'] not in used and dt.date.fromisoformat(plan['available_from']) <= today:
            topic = catalog[plan['topic_id']]
            validate_plan(plan, topic, reviewed=True)
            return topic, plan
    return None


def main():
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        raise SystemExit('Production renders run on GitHub Actions')
    mode = os.environ['VELIC_MODE']
    if mode == 'queue-audit':
        catalog = {topic['id']: topic for topic in json.loads((ROOT / 'catalog.json').read_text(encoding='utf-8'))}
        plans = json.loads((ROOT / 'reviewed_queue.json').read_text(encoding='utf-8'))
        narrator = reviewed_narrator()
        for plan in plans:
            validate_plan(plan, catalog[plan['topic_id']], reviewed=True)
            tracks = [reviewed_audio(narrator, scene) for scene in plan['scenes']]
            print(f"Checking {plan['topic_id']}", flush=True)
            target, _, _ = narration_timing([len(samples) / rate for samples, rate in tracks], reviewed=True)
            print(f"Verified {plan['topic_id']}: {target:.2f}s", flush=True)
        return
    if mode not in ('queue-preview', 'queue-publish', 'queue-check'):
        raise SystemExit('Unsupported workflow mode')
    directory = Path('velic-shorts-output').resolve()
    directory.mkdir(exist_ok=True)
    with Media(directory) as media:
        topics = media.tool('search_footage')
        headers = {}
        playlist = verified_uploads_playlist(headers)
        quota = next((value for name, value in headers.items() if name.lower() == 'ratelimit'), '')
        remaining = re.search(r'"maton-daily"[^,]*;r=(\d+)', quota)
        today = dt.datetime.now(THAI_ZONE).date()
        used, today_count = published_shorts(playlist, today)
        queued = next_reviewed_story(topics, used, dt.date.max if mode == 'queue-preview' else today)
        quota_available = bool(remaining and int(remaining[1]) >= MATON_UPLOAD_RESERVE)
        due = queued is not None and today_count < DAILY_LIMIT and quota_available
        if mode == 'queue-check':
            with Path(os.environ['GITHUB_OUTPUT']).open('a', encoding='utf-8') as stream:
                stream.write(f"ready={'true' if due else 'false'}\n")
            print('A story is due' if due else 'No eligible story or free upload allowance', flush=True)
            return
        if mode == 'queue-publish' and not due:
            print('No eligible story or free upload allowance', flush=True)
            return
        if queued is None:
            raise RuntimeError('No unpublished gameplay story is in the queue')
        topic, plan = queued
        print(f"Topic: {topic['id']}", flush=True)
        assets = {}
        for key in dict.fromkeys(scene['asset_id'] for scene in plan['scenes']):
            assets[key] = media.tool('download_footage', {'asset_id': key})
        final = assemble(directory, plan, assets, music_for(directory))
        if mode == 'queue-publish':
            verified_uploads_playlist()
            upload(final, topic, plan['title'], assets)


if __name__ == '__main__':
    main()
