// Phase 12, step A1 (contract 8.5): the Android release configuration.
//
// These tests read the Gradle file, the manifests and the key file template
// as text, from the package root (where `flutter test` runs). Each file is
// read inside its test, so a missing file fails only that test. They never
// read a real key file and never print a value.
//
// The Gradle behaviour itself (a release build fails without a key, and is
// signed with the configured key) is checked by real builds in step A3.

import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

String _read(String path) {
  final file = File(path);
  expect(file.existsSync(), isTrue, reason: '$path must exist');
  return file.readAsStringSync();
}

/// The text between the braces of the first `<name> {` block found after
/// `start` (braces are counted; the Gradle file has no brace in strings
/// inside these blocks).
String _block(String text, String name, {int start = 0}) {
  final open = RegExp('\\b${RegExp.escape(name)}\\s*\\{')
      .firstMatch(text.substring(start));
  expect(open, isNotNull, reason: 'no "$name {" block');
  var index = start + open!.end;
  final begin = index;
  var depth = 1;
  while (index < text.length && depth > 0) {
    final char = text[index];
    if (char == '{') depth++;
    if (char == '}') depth--;
    index++;
  }
  expect(depth, 0, reason: 'the "$name" block is not closed');
  return text.substring(begin, index - 1);
}

const String _gradle = 'android/app/build.gradle.kts';
const String _releaseConfig =
    'android/app/src/release/res/xml/network_security_config.xml';
const String _releaseManifest = 'android/app/src/release/AndroidManifest.xml';
const String _mainManifest = 'android/app/src/main/AndroidManifest.xml';
const String _keyTemplate = 'android/key.properties.example';

void main() {
  test('AR-1 the release build type does not use the debug key', () {
    final text = _read(_gradle);
    final buildTypes = _block(text, 'buildTypes');
    final release = _block(buildTypes, 'release');
    expect(release, isNot(contains('signingConfigs.getByName("debug")')));
    expect(release, isNot(contains("getByName('debug')")));
  });

  test('AR-2 the Gradle file has the key file rule and the check task', () {
    final text = _read(_gradle);
    for (final needle in [
      'CAUSEWAY_KEY_PROPERTIES',
      'key.properties',
      'checkReleaseSigning',
      'preReleaseBuild',
      'The debug key is never used for a release build.',
    ]) {
      expect(text, contains(needle), reason: 'missing: $needle');
    }
  });

  test('AR-3 the release network config forbids cleartext', () {
    final text = _read(_releaseConfig);
    expect(
      RegExp(r'<base-config\s+cleartextTrafficPermitted="false"\s*/?>')
          .hasMatch(text),
      isTrue,
    );
    expect(text, isNot(contains('domain-config')));
    expect(text, isNot(contains('cleartextTrafficPermitted="true"')));
  });

  test('AR-4 the release manifest uses the release network config', () {
    final text = _read(_releaseManifest);
    expect(
      text,
      contains('android:networkSecurityConfig="@xml/network_security_config"'),
    );
  });

  test('AR-5 the main manifest does not allow cleartext '
      '(characterisation)', () {
    final text = _read(_mainManifest);
    expect(text, isNot(contains('usesCleartextTraffic="true"')));
  });

  test('AR-6 the key file template has the four keys, all empty', () {
    final text = _read(_keyTemplate);
    final keys = <String, String>{};
    var keyLines = 0;
    for (final raw in text.split('\n')) {
      final line = raw.trim();
      if (line.isEmpty || line.startsWith('#') || line.startsWith('!')) {
        continue;
      }
      final equals = line.indexOf('=');
      expect(equals, greaterThan(0), reason: 'not a key line: $line');
      keyLines++;
      keys[line.substring(0, equals).trim()] = line
          .substring(equals + 1)
          .trim();
    }
    expect(keys.keys.toSet(), {
      'storeFile',
      'storePassword',
      'keyAlias',
      'keyPassword',
    });
    expect(keyLines, 4);
    for (final entry in keys.entries) {
      expect(entry.value, isEmpty, reason: '${entry.key} must be empty');
    }
    expect(text, contains('forward slashes'));
  });
}
