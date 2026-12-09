#!/usr/bin/env python3
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import sys


MANIFEST = Path(__file__).with_name('runtime.sha256')


def manifest_entries():
  entries = {}
  for number, line in enumerate(MANIFEST.read_text().splitlines(), 1):
    entry = re.fullmatch(r'([0-9a-f]{64})  (/.+)', line)
    if entry is None:
      raise ValueError(f'Invalid manifest entry at line {number}')
    digest, target = entry.groups()
    parts = target[1:].split('/')
    if not all(re.fullmatch(r'[A-Za-z0-9_.-]+', part) and part not in ('.', '..') for part in parts):
      raise ValueError(f'Unsafe manifest path at line {number}')
    path = Path(*parts)
    if path in entries or any(path in other.parents or other in path.parents for other in entries):
      raise ValueError(f'Conflicting manifest path: {target}')
    entries[path] = digest
  if not entries:
    raise ValueError('Empty runtime manifest')
  return entries


def directory(path, missing_ok=False):
  if '..' in path.parts or path.anchor != '/':
    raise ValueError(f'Unsafe directory path: {path}')
  for part in (*reversed(path.parents), path):
    try:
      mode = part.lstat().st_mode
    except FileNotFoundError:
      if missing_ok:
        return False
      raise
    if not stat.S_ISDIR(mode):
      raise ValueError(f'Not a directory or is a symlink: {part}')
  return True


def find_asset(roots, path):
  matches = []
  for root in roots:
    candidate = root / path
    if not directory(candidate.parent, missing_ok=True):
      continue
    try:
      mode = candidate.lstat().st_mode
    except FileNotFoundError:
      continue
    if not stat.S_ISREG(mode):
      raise ValueError(f'Not a regular file or is a symlink: {candidate}')
    matches.append(candidate)
  if not matches:
    raise ValueError(f'Missing asset: /{path}')
  if len(matches) != 1:
    raise ValueError(f'Conflicting sources: /{path}')
  return matches[0]


def open_asset(path):
  directory(path.parent)
  flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
  stream = os.fdopen(os.open(path, flags), 'rb')
  if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
    stream.close()
    raise ValueError(f'Not a regular file or is a symlink: {path}')
  return stream


def verify(stream, digest, path):
  sha = hashlib.sha256()
  for chunk in iter(lambda: stream.read(1024 * 1024), b''):
    sha.update(chunk)
  if sha.hexdigest() != digest:
    raise ValueError(f'SHA256 mismatch: /{path}')


def stage_runtime(roots, output):
  directory(output.parent)
  if output.exists() or output.is_symlink():
    raise ValueError(f'Output already exists: {output}')
  for root in roots:
    directory(root)
  entries = manifest_entries()
  sources = {path: find_asset(roots, path) for path in entries}
  for path, source in sources.items():
    with open_asset(source) as stream:
      verify(stream, entries[path], path)

  # Reserve a new private destination; mkdir fails if it already exists.
  output.mkdir(mode=0o700)
  try:
    for path, source in sources.items():
      target = output / path
      target.parent.mkdir(parents=True, exist_ok=True)
      with open_asset(source) as stream, target.open('xb+') as staged:
        shutil.copyfileobj(stream, staged, length=1024 * 1024)
        staged.seek(0)
        verify(staged, entries[path], path)
        os.fchmod(staged.fileno(), 0o600 | (os.fstat(stream.fileno()).st_mode & 0o100))
  except BaseException:
    shutil.rmtree(output)
    raise
  return len(entries)


def main():
  parser = argparse.ArgumentParser(description='Verify and stage BYD 990CP runtime assets offline; do not install or run them.')
  parser.add_argument('local_root', type=Path, help='authorized local input tree mirroring runtime.sha256 paths')
  parser.add_argument('output', type=Path, help='new staging directory under an existing parent')
  parser.add_argument('--public-root', type=Path, help='optional input tree of separately verified public assets')
  args = parser.parse_args()
  roots = [args.local_root.absolute()]
  if args.public_root is not None:
    roots.append(args.public_root.absolute())
  output = args.output.absolute()
  try:
    count = stage_runtime(roots, output)
  except (OSError, ValueError) as error:
    print(f'990CP runtime import: {error}', file=sys.stderr)
    return 1
  print(f'Verified and staged {count} BYD 990CP runtime assets: {output}')
  return 0


if __name__ == '__main__':
  sys.exit(main())
