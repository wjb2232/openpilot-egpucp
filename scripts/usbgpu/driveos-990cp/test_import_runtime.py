import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class TestImportRuntime(unittest.TestCase):
  def setUp(self):
    root = tempfile.TemporaryDirectory()
    self.addCleanup(root.cleanup)
    self.root = Path(root.name).resolve()
    self.source = self.root / 'local'
    self.public = self.root / 'public'
    self.output = self.root / 'offline runtime'
    self.source.mkdir()
    self.public.mkdir()
    self.script = self.root / 'import-runtime.py'
    original = Path(__file__).with_name(self.script.name)
    if original.exists():
      shutil.copyfile(original, self.script)
    self.program = self.source / 'userdata/bin/camera'
    self.program.parent.mkdir(parents=True)
    self.program.write_bytes(b'camera')
    self.program.chmod(0o755)
    self.engine = self.public / 'applog/n16.plan'
    self.engine.parent.mkdir()
    self.engine.write_bytes(b'engine')
    self.manifest = self.root / 'runtime.sha256'
    self.manifest.write_text(self.entry(b'camera', '/userdata/bin/camera') + self.entry(b'engine', '/applog/n16.plan'))

  @staticmethod
  def entry(data, path):
    return f'{hashlib.sha256(data).hexdigest()}  {path}\n'

  def run_import(self, *args):
    return subprocess.run([sys.executable, str(self.script), str(self.source), str(self.output), *args],
                          text=True, capture_output=True, check=False)

  def assert_rejected(self, error, *args):
    result = self.run_import(*args)
    self.assertNotEqual(result.returncode, 0, result.stdout)
    self.assertIn(error, result.stderr)
    self.assertFalse(self.output.exists())

  def test_merges_only_allowlisted_files_and_preserves_executable(self):
    (self.source / 'private.key').write_bytes(b'not an asset')
    result = self.run_import('--public-root', str(self.public))
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual((self.output / 'userdata/bin/camera').read_bytes(), b'camera')
    self.assertTrue((self.output / 'userdata/bin/camera').stat().st_mode & 0o100)
    self.assertEqual((self.output / 'applog/n16.plan').read_bytes(), b'engine')
    self.assertFalse((self.output / 'private.key').exists())

  def test_local_only(self):
    local_engine = self.source / 'applog/n16.plan'
    local_engine.parent.mkdir()
    self.engine.rename(local_engine)
    result = self.run_import()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual((self.output / 'applog/n16.plan').read_bytes(), b'engine')

  def test_missing(self):
    self.assert_rejected('Missing asset: /applog/n16.plan')

  def test_wrong_checksum(self):
    self.engine.write_bytes(b'corrupt')
    self.assert_rejected('SHA256 mismatch: /applog/n16.plan', '--public-root', str(self.public))

  def test_rejects_manifest_traversal(self):
    self.manifest.write_text(self.entry(b'escape', '/userdata/../../escape'))
    self.assert_rejected('Unsafe manifest path')

  def test_rejects_input_path_traversal(self):
    self.source = self.source / '..' / 'local'
    self.assert_rejected('Unsafe directory path', '--public-root', str(self.public))

  def test_rejects_file_symlink(self):
    outside = self.program.rename(self.root / 'outside')
    self.program.symlink_to(outside)
    self.assert_rejected('Not a regular file or is a symlink', '--public-root', str(self.public))

  def test_rejects_directory_symlink(self):
    outside = self.program.parent.rename(self.root / 'outside')
    self.program.parent.symlink_to(outside, target_is_directory=True)
    self.assert_rejected('Not a directory or is a symlink', '--public-root', str(self.public))

  def test_rejects_output_parent_symlink(self):
    alias = self.root / 'alias'
    alias.symlink_to(self.public, target_is_directory=True)
    self.output = alias / 'new'
    self.assert_rejected('Not a directory or is a symlink', '--public-root', str(self.public))
    self.assertFalse((self.public / 'new').exists())

  def test_rejects_duplicate_asset_across_roots(self):
    extra = self.source / 'applog/n16.plan'
    extra.parent.mkdir()
    shutil.copyfile(self.engine, extra)
    self.assert_rejected('Conflicting sources: /applog/n16.plan', '--public-root', str(self.public))

  def test_rejects_existing_destination(self):
    self.output.mkdir()
    untouched = self.output / 'sentinel'
    untouched.write_bytes(b'original')
    result = self.run_import('--public-root', str(self.public))
    self.assertNotEqual(result.returncode, 0, result.stdout)
    self.assertIn('Output already exists', result.stderr)
    self.assertEqual(list(self.output.iterdir()), [untouched])
    self.assertEqual(untouched.read_bytes(), b'original')


if __name__ == '__main__':
  unittest.main()
