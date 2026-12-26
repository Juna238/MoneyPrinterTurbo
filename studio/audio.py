"""Background sound for a video: the user's own song or a music bed the app makes itself
(nothing downloaded, so no copyright claim), lowered while the voice speaks, plus a soft
sound at scene changes. The picture is copied, not encoded again."""
import os
import subprocess
import wave

import numpy as np

from . import common

USED = "state/used_music.json"
RATE = 44100
# (root note in Hz, chord steps in semitones) - four calm progressions
MOODS = (
    (220.00, ((0, 3, 7), (-4, 0, 3), (3, 7, 10), (-2, 2, 5))),
    (261.63, ((0, 4, 7), (-5, -1, 2), (-3, 0, 4), (-7, -3, 0))),
    (196.00, ((0, 4, 7), (5, 9, 12), (-3, 0, 4), (5, 9, 12))),
    (174.61, ((0, 4, 7, 11), (2, 5, 9), (-3, 0, 4, 7), (5, 9, 12))),
)


def own_songs():
    folder = common.path("storage", "bgm")
    if not os.path.isdir(folder):
        return []
    return sorted(n for n in os.listdir(folder) if n.lower().endswith((".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg")))


def _history():
    data = common.load_json(USED, [])
    return data if isinstance(data, list) else []


def next_name(choices):
    """The choice that was used longest ago (never used first), so videos do not sound the same."""
    last = {name: i for i, name in enumerate(_history())}
    return min(choices, key=lambda n: (last.get(n, -1), n))


def remember(name):
    os.makedirs(common.path("state"), exist_ok=True)
    common.save_json(USED, ([n for n in _history() if n != name] + [name])[-200:])


def _write_wav(path, samples):
    data = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(data.tobytes())


def make_bed(path, mood):
    """A soft 32 second loop: slow chords with a quiet plucked note on each beat."""
    root, chords = MOODS[mood % len(MOODS)]
    bar = int(RATE * 8)
    t = np.arange(bar) / RATE
    swell = np.minimum(1, np.minimum(t / 1.5, (8 - t) / 1.5))
    parts = []
    for chord in chords:
        pad = sum(np.sin(2 * np.pi * root * 2 ** (s / 12) * t) + 0.3 * np.sin(4 * np.pi * root * 2 ** (s / 12) * t)
                  for s in chord) / len(chord)
        pluck = np.zeros(bar)
        beat = int(RATE * (0.5 + 0.1 * (mood % 3)))
        for n, start in enumerate(range(0, bar - beat, beat)):
            tt = t[:beat]
            freq = root * 2 * 2 ** (chord[n % len(chord)] / 12)
            pluck[start:start + beat] += np.sin(2 * np.pi * freq * tt) * np.exp(-6 * tt) * np.minimum(1, tt / 0.01)
        parts.append((0.55 * pad + 0.25 * pluck) * swell)
    _write_wav(path, np.concatenate(parts) * 0.8)
    return path


def make_whooshes(path, times, seconds):
    """A short, quiet air sound just before each scene change."""
    track = np.zeros(int(RATE * seconds) + RATE)
    size = int(RATE * 0.35)
    noise = np.random.default_rng(7).standard_normal(size + 40)
    noise = np.convolve(noise, np.ones(41) / 41, mode="valid")  # softer, less hiss
    sound = noise[:size] * np.hanning(size)
    sound *= 0.12 / max(1e-6, np.abs(sound).max())
    for at in times:
        start = max(0, int((at - 0.2) * RATE))
        piece = track[start:start + size]
        piece += sound[:len(piece)]
    _write_wav(path, track)
    return path


def scene_changes(picks, clip_seconds):
    """Times where the picture moves to the next scene of the script."""
    return [i * clip_seconds for i in range(1, len(picks))
            if picks[i].get("shown", True) and picks[i].get("scene") != picks[i - 1].get("scene")]


def choose_music(folder, mode, name, variant):
    """(path, label) of the music for this video, or ("", "") when the user turned music off."""
    if mode == "none":
        return "", ""
    if mode == "file":
        for base in (common.path("storage", "bgm"), common.path("resource", "songs")):
            if os.path.isfile(os.path.join(base, name)):
                return os.path.join(base, name), name
    songs = own_songs()
    if songs:
        chosen = next_name(songs)
        return common.path("storage", "bgm", chosen), chosen
    moods = [f"app-music-{i + 1}" for i in range(len(MOODS))]
    start = variant % len(moods)
    chosen = next_name(moods[start:] + moods[:start])
    return make_bed(os.path.join(folder, chosen + ".wav"), int(chosen.rsplit("-", 1)[1]) - 1), chosen


def mix(ffmpeg, folder, video_name, out_name, seconds, music="", volume=0.15, effects=""):
    """Voice + ducked music + effects. Raises when ffmpeg fails."""
    inputs, chains, layers = ["-i", video_name], [], []
    chains.append("[0:a]aformat=sample_rates=44100:channel_layouts=stereo,apad,asplit=2[voice][key]")
    if music:
        inputs += ["-stream_loop", "-1", "-i", os.path.abspath(music)]
        chains.append(f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo,volume={volume:.3f},"
                      f"afade=t=in:d=1,afade=t=out:st={max(0, seconds - 1.5):.2f}:d=1.5[bed]")
        chains.append("[bed][key]sidechaincompress=threshold=0.02:ratio=4:attack=30:release=500[ducked]")
        layers.append("[ducked]")
    else:
        chains.append("[key]anullsink")
    if effects:
        index = 2 if music else 1
        inputs += ["-i", os.path.abspath(effects)]
        chains.append(f"[{index}:a]aformat=sample_rates=44100:channel_layouts=stereo,apad[fx]")
        layers.append("[fx]")
    chains.append(f"[voice]{''.join(layers)}amix=inputs={1 + len(layers)}:duration=first:normalize=0[out]")
    subprocess.run([ffmpeg, "-y", "-loglevel", "error"] + inputs +
                   ["-filter_complex", ";".join(chains), "-map", "0:v", "-map", "[out]", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "192k", "-t", f"{seconds:.3f}", out_name], cwd=folder, check=True)
