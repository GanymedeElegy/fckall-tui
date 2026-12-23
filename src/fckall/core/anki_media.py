"""Local, content-addressed images and sound from Anki packages."""

import hashlib
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import unquote

import zstandard
from anki.import_export_pb2 import MediaEntries
from google.protobuf.message import DecodeError

TYPES = {
    '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
    '.webp': 'image/webp', '.gif': 'image/gif', '.avif': 'image/avif',
    '.mp3': 'audio/mpeg', '.wav': 'audio/wav', '.ogg': 'audio/ogg',
    '.opus': 'audio/ogg', '.m4a': 'audio/mp4', '.aac': 'audio/aac',
    '.flac': 'audio/flac', '.webm': 'audio/webm',
}
KEY = re.compile(r'[0-9a-f]{64}\.[a-z0-9]+')
TOKEN = re.compile(r'\[media:(' + KEY.pattern + r')\]')
LIMIT = 32 * 1024 * 1024


def directory(db_path):
    return Path(str(db_path) + '.media')


def placeholder(key):
    mime = TYPES.get(Path(key).suffix, '')
    return '[звук]' if mime.startswith('audio/') else '[изображение]'


def plain_text(value):
    return TOKEN.sub(lambda m: placeholder(m[1]), value)


def _read(archive, member):
    with archive.open(member) as stream:
        if stream.peek(4)[:4] == b'\x28\xb5\x2f\xfd':
            with zstandard.ZstdDecompressor().stream_reader(stream) as reader:
                data = reader.read(LIMIT + 1)
        else:
            data = stream.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError('Media file too large')
    return data


class PackageMedia:
    def __init__(self, archive, folder):
        self.archive = archive
        self.folder = folder
        self.cache = {}
        self.remaining = 1024 ** 3
        self.members = {}
        try:
            raw = _read(archive, 'media')
            if raw.lstrip().startswith(b'{'):
                entries = json.loads(raw).items()
            else:
                entries = ((str(i), item.name) for i, item in
                           enumerate(MediaEntries.FromString(raw).entries))
            self.members = {name: index for index, name in entries
                            if index.isdecimal() and isinstance(name, str)}
        except (KeyError, ValueError, DecodeError, zipfile.BadZipFile, zstandard.ZstdError):
            pass  # Cards remain readable even without the manifest.

    def resolve(self, name, kind):
        if name not in self.members:
            name = unquote(name)
        suffix = Path(name).suffix.lower()
        if name not in self.members or not TYPES.get(suffix, '').startswith(kind + '/'):
            return None
        if name in self.cache:
            return self.cache[name]
        self.cache[name] = None
        if self.remaining <= 0:
            return None
        try:
            data = _read(self.archive, self.members[name])
        except (KeyError, ValueError, zipfile.BadZipFile, zstandard.ZstdError):
            return None
        self.remaining -= len(data)
        if not data or self.remaining < 0:
            return None
        key = hashlib.sha256(data).hexdigest() + suffix
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        target = self.folder / key
        if not target.exists():
            with tempfile.NamedTemporaryFile(dir=self.folder, delete=False) as out:
                out.write(data)
            os.replace(out.name, target)
        self.cache[name] = f'[media:{key}]'
        return self.cache[name]
