import 'package:flutter/material.dart';
import 'auth_service.dart';
import 'login_screen.dart';
import 'chat_screen.dart';

void main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await AuthService.init();
  runApp(const MyApp());
}

class MyApp extends StatefulWidget {
  const MyApp({super.key});
  @override
  State<MyApp> createState() => _MyAppState();
}

class _MyAppState extends State<MyApp> {
  bool get _loggedIn => AuthService.token != null;

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'AI Assistant',
      theme: ThemeData(colorSchemeSeed: Colors.indigo, useMaterial3: true),
      home: _loggedIn
          ? ChatScreen(onLogout: () => setState(() {}))
          : LoginScreen(onLoggedIn: () => setState(() {})),
    );
  }
}
