import 'dart:convert';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

class AuthService {
  static const _base = 'https://drug.rs';
  static const _accessKey = 'access_token';
  static const _refreshKey = 'refresh_token';

  static String? _accessToken;

  static String? get token => _accessToken;

  static Future<void> init() async {
    final prefs = await SharedPreferences.getInstance();
    final stored = prefs.getString(_accessKey);
    if (stored != null) {
      _accessToken = stored;
      // try refresh on startup to get a fresh token
      final refresh = prefs.getString(_refreshKey);
      if (refresh != null) await _doRefresh(refresh);
    }
  }

  static Future<void> login(String email, String password) async {
    final r = await http.post(
      Uri.parse('$_base/auth/login'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'email': email, 'password': password}),
    );
    if (r.statusCode == 401) throw Exception('Invalid email or password');
    if (r.statusCode != 200) throw Exception('Login failed (${r.statusCode})');
    await _saveTokens(jsonDecode(r.body));
  }

  static Future<void> register(String email, String password) async {
    final r = await http.post(
      Uri.parse('$_base/auth/register'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'email': email, 'password': password}),
    );
    if (r.statusCode == 409) throw Exception('Email already registered');
    if (r.statusCode != 200) throw Exception('Registration failed (${r.statusCode})');
    await _saveTokens(jsonDecode(r.body));
  }

  static Future<void> logout() async {
    if (_accessToken != null) {
      await http.post(Uri.parse('$_base/auth/logout'),
          headers: {'Authorization': 'Bearer $_accessToken'});
    }
    _accessToken = null;
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(_accessKey);
    await prefs.remove(_refreshKey);
  }

  static Future<void> _doRefresh(String refreshToken) async {
    final r = await http.post(
      Uri.parse('$_base/auth/refresh'),
      headers: {'Content-Type': 'application/json'},
      body: jsonEncode({'refresh_token': refreshToken}),
    );
    if (r.statusCode == 200) await _saveTokens(jsonDecode(r.body));
  }

  static Future<void> _saveTokens(Map<String, dynamic> body) async {
    _accessToken = body['access_token'] as String;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_accessKey, _accessToken!);
    if (body['refresh_token'] != null) {
      await prefs.setString(_refreshKey, body['refresh_token'] as String);
    }
  }
}
