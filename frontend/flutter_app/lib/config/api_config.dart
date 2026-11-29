import 'package:flutter/foundation.dart';

import 'package:causeway_traffic/config/app_info.dart';

/// Where the API is (contract CF9-2).
///
/// The app talks only to this origin. Plain HTTP is allowed only to the PC
/// and to private network addresses, and never in a release build (CF9-2a).
class ApiConfig {
  const ApiConfig._(this.origin);

  /// Parses an origin such as 'http://10.0.2.2:8011'. Accepts and removes one
  /// trailing '/' and one trailing '/api/v1'. Throws FormatException unless
  /// the scheme is http or https, a host is present, and no query or fragment
  /// is present, and unless the http rule of CF9-2a holds. allowLocalHttp is
  /// false in a release build; then the local hosts of releaseRefusedHosts
  /// and the ports of releaseRefusedPorts are refused too, with any scheme.
  factory ApiConfig.parse(String value, {bool allowLocalHttp = !kReleaseMode}) {
    var text = value.trim();
    if (text.endsWith('/')) {
      text = text.substring(0, text.length - 1);
    }
    if (text.endsWith('/api/v1')) {
      text = text.substring(0, text.length - '/api/v1'.length);
    }
    final uri = Uri.tryParse(text);
    if (uri == null) {
      throw const FormatException('API_BASE_URL: not a URL');
    }
    final scheme = uri.scheme.toLowerCase();
    if (scheme != 'http' && scheme != 'https') {
      throw const FormatException(
        'API_BASE_URL: the scheme must be http or https',
      );
    }
    if (uri.host.isEmpty) {
      throw const FormatException('API_BASE_URL: no host');
    }
    if (uri.hasQuery || uri.hasFragment) {
      throw const FormatException('API_BASE_URL: no query or fragment allowed');
    }
    if (uri.userInfo.isNotEmpty) {
      // A user name or password in the URL would be a secret in the build.
      throw const FormatException(
        'API_BASE_URL: no user name or password allowed',
      );
    }
    if (uri.path.isNotEmpty && uri.path != '/') {
      throw const FormatException('API_BASE_URL: only an origin, no path');
    }
    final host = uri.host.toLowerCase();
    if (scheme == 'http' && !(allowLocalHttp && isLocalHttpHost(host))) {
      throw const FormatException(
        'API_BASE_URL: plain http is allowed only to local hosts in debug builds',
      );
    }
    if (!allowLocalHttp) {
      // Release rules of Phase 12 (contract A2): a release build never talks
      // to the PC or the emulator's PC, and never to the demonstration or
      // test-mode API, whatever the scheme.
      if (releaseRefusedHosts.contains(host)) {
        throw const FormatException(
          'API_BASE_URL: a release build may not use a local host',
        );
      }
      if (uri.hasPort && releaseRefusedPorts.contains(uri.port)) {
        throw const FormatException(
          'API_BASE_URL: a release build may not use the demonstration or test port',
        );
      }
    }
    final origin = Uri(
      scheme: scheme,
      host: host,
      port: uri.hasPort ? uri.port : null,
    );
    return ApiConfig._(origin);
  }

  /// Hosts a release build never uses, with any scheme: the emulator's name
  /// for the PC and the loopback names.
  static const Set<String> releaseRefusedHosts = {
    'localhost',
    '127.0.0.1',
    '10.0.2.2',
    '::1',
  };

  /// Ports a release build never uses, on any host: 8001 is the
  /// demonstration API and 8011 the test-mode API of this project.
  static const Set<int> releaseRefusedPorts = {8001, 8011};

  /// The configuration chosen at build time (kApiBaseUrlDefine).
  factory ApiConfig.fromEnvironment() => ApiConfig.parse(kApiBaseUrlDefine);

  /// scheme://host:port, path empty.
  final Uri origin;

  /// `<origin>/api/v1` as text, no trailing slash.
  String get apiBase => '$originText/api/v1';

  /// The origin as text, for Settings and the cache keys.
  String get originText => origin.toString();

  /// Returns the full URL for an API file path that starts with '/api/v1/';
  /// returns null for anything else (the app never loads a URL outside its
  /// own API, hard rule 7).
  String? resolveFileUrl(String fileUrl) {
    if (!fileUrl.startsWith('/api/v1/')) {
      return null;
    }
    if (fileUrl.contains('..') ||
        fileUrl.contains('\\') ||
        fileUrl.contains('//')) {
      return null;
    }
    return '$originText$fileUrl';
  }

  /// True for the hosts that may be reached over plain HTTP in debug and
  /// profile builds: the emulator's name for the PC, the loopback names and
  /// private IPv4 addresses (10.x.x.x, 172.16.x.x to 172.31.x.x, 192.168.x.x).
  static bool isLocalHttpHost(String host) {
    if (host == '10.0.2.2' || host == '127.0.0.1' || host == 'localhost') {
      return true;
    }
    final parts = host.split('.');
    if (parts.length != 4) {
      return false;
    }
    final numbers = <int>[];
    for (final part in parts) {
      if (part.isEmpty || part.length > 3 || !RegExp(r'^\d+$').hasMatch(part)) {
        return false;
      }
      final number = int.parse(part);
      if (number > 255) {
        return false;
      }
      numbers.add(number);
    }
    if (numbers[0] == 10) {
      return true;
    }
    if (numbers[0] == 172 && numbers[1] >= 16 && numbers[1] <= 31) {
      return true;
    }
    return numbers[0] == 192 && numbers[1] == 168;
  }
}

/// How long the app waits for the API (contract CF9-3, values (P)).
abstract final class ApiTimeouts {
  static const Duration connect = Duration(seconds: 5);
  static const Duration send = Duration(seconds: 10);
  static const Duration receive = Duration(seconds: 15);
  static const Duration analyticsReceive = Duration(seconds: 30);
  static const Duration logout = Duration(seconds: 5);
}
