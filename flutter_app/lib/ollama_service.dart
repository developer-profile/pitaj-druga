import 'dart:async';
import 'dart:convert';
import 'package:http/http.dart' as http;
import 'auth_service.dart';

class OllamaService {
  static const String _base = 'https://drug.rs';

  static Stream<String> chat(List<Map<String, String>> messages) async* {
    final request = http.Request('POST', Uri.parse('$_base/chat'));
    request.headers['Content-Type'] = 'application/json';
    request.headers['Authorization'] = 'Bearer ${AuthService.token}';
    request.body = jsonEncode({
      'model': 'mistral:7b-instruct-q4_K_M',
      'messages': messages,
      'stream': true,
    });

    final response = await request.send();
    if (response.statusCode == 401) throw Exception('401');
    if (response.statusCode != 200) {
      throw Exception('API error: \${response.statusCode}');
    }

    await for (final chunk in response.stream.transform(utf8.decoder)) {
      for (final line in chunk.split('\n')) {
        if (line.trim().isEmpty) continue;
        try {
          final data = jsonDecode(line);
          final content = data['message']?['content'];
          if (content != null && content.isNotEmpty) yield content;
        } catch (_) {}
      }
    }
  }
}
