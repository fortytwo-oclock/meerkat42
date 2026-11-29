import 'package:material_ui/material_ui.dart';

import 'ui/circle_app_shell.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const MeerkatCircleApp());
}

class MeerkatCircleApp extends StatelessWidget {
  const MeerkatCircleApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Meerkat Circle',
      debugShowCheckedModeBanner: false,
      themeMode: ThemeMode.dark,
      darkTheme: ThemeData(
        useMaterial3: true,
        brightness: Brightness.dark,
        scaffoldBackgroundColor: const Color(0xFF070B14),
        colorScheme: ColorScheme.fromSeed(
          seedColor: const Color(0xFF10B981),
          brightness: Brightness.dark,
        ),
        cardTheme: CardThemeData(
          color: const Color(0xFF0D1321),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(16),
            side: const BorderSide(color: Color(0xFF1E293B)),
          ),
        ),
      ),
      home: const CircleAppShell(),
    );
  }
}
